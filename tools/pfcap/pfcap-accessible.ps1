# pfcap-accessible.ps1 - read-only accessibility probe for one Pharma Fly window.
#
# The question it answers: can the invoice grid be READ from outside the program,
# or does it only tell us where the caret is? The grid is an MSFlexGrid (VB6
# ActiveX). Its documented automation surface belongs to the VB6 program hosting
# it, so the only routes from a second process are accessibility: UI Automation,
# which bridges MSAA, and MSAA directly through oleacc.
#
# Read-only, and it does not message the program: it asks Windows for the
# accessibility object of a window handle, then reads properties through
# late-bound IDispatch. No keystrokes, no writes, no SendMessage.
#
# Cell names are NOT copied into the report. A name that a grid cell reports is
# the invoice's own data, so the report carries its length and what kind of
# characters it holds, which is enough to know whether reading values is
# possible at all.
#
# Run it as a normal user, with a purchase invoice open:
#   powershell -NoProfile -ExecutionPolicy Bypass -File "%USERPROFILE%\Desktop\pfcap-accessible.ps1"

$ErrorActionPreference = 'Continue'
$outPath = Join-Path $env:USERPROFILE 'Desktop\pfcap-accessible-output.txt'
$log = New-Object System.Text.StringBuilder
function Add-Line([string]$s) { [void]$log.AppendLine($s) }

Add-Line '=== pfcap accessibility probe ==='
Add-Line ('time       = ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
Add-Line ('computer   = ' + $env:COMPUTERNAME + '   user = ' + $env:USERNAME)
Add-Line ('powershell = ' + $PSVersionTable.PSVersion.ToString())
Add-Line ''

# ---------------------------------------------------------------- Win32 + MSAA
if (-not ('PfAcc' -as [type])) {
  $code = @'
using System;
using System.Text;
using System.Collections.Generic;
using System.Diagnostics;
using System.Reflection;
using System.Runtime.InteropServices;

public class PfAcc
{
    public delegate bool EnumProc(IntPtr hWnd, IntPtr lParam);

    [DllImport("user32.dll")]
    static extern bool EnumWindows(EnumProc cb, IntPtr p);
    [DllImport("user32.dll")]
    static extern bool EnumChildWindows(IntPtr parent, EnumProc cb, IntPtr p);
    [DllImport("user32.dll", CharSet = CharSet.Auto)]
    static extern int GetClassName(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll", CharSet = CharSet.Auto)]
    static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")]
    static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")]
    static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")]
    static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")]
    static extern IntPtr GetAncestor(IntPtr h, uint flags);
    [DllImport("oleacc.dll")]
    static extern int AccessibleObjectFromWindow(IntPtr hwnd, uint id, ref Guid iid,
        [MarshalAs(UnmanagedType.Interface)] out object obj);

    [StructLayout(LayoutKind.Sequential)]
    public struct RECT { public int Left; public int Top; public int Right; public int Bottom; }

    public static string ClassNameOf(IntPtr h)
    {
        StringBuilder sb = new StringBuilder(256);
        GetClassName(h, sb, 256);
        return sb.ToString();
    }

    public static string Title(IntPtr h)
    {
        StringBuilder sb = new StringBuilder(512);
        GetWindowText(h, sb, 512);
        return sb.ToString();
    }

    public static string Proc(IntPtr h)
    {
        uint pid;
        GetWindowThreadProcessId(h, out pid);
        try { return Process.GetProcessById((int)pid).ProcessName; } catch { return "?"; }
    }

    public static IntPtr Root(IntPtr h) { return GetAncestor(h, 2); }
    public static IntPtr Foreground() { return GetForegroundWindow(); }

    // every child of this window whose class is one of the wanted ones
    public static IntPtr[] ChildrenOfClass(IntPtr parent, string wanted)
    {
        List<IntPtr> res = new List<IntPtr>();
        EnumProc cb = delegate(IntPtr h, IntPtr p) {
            if (ClassNameOf(h) == wanted) res.Add(h);
            return true;
        };
        EnumChildWindows(parent, cb, IntPtr.Zero);
        return res.ToArray();
    }

    // every top-level window of the given process
    public static IntPtr[] WindowsOfProcess(string procName)
    {
        List<IntPtr> res = new List<IntPtr>();
        EnumProc cb = delegate(IntPtr h, IntPtr p) {
            if (Proc(h) == procName) res.Add(h);
            return true;
        };
        EnumWindows(cb, IntPtr.Zero);
        return res.ToArray();
    }

    public static string RectOf(IntPtr h)
    {
        RECT r;
        GetWindowRect(h, out r);
        return r.Left + "," + r.Top + "," + (r.Right - r.Left) + "x" + (r.Bottom - r.Top);
    }

    // the MSAA object for a window, late-bound: no vtable is declared here, so a
    // wrong interface layout cannot crash the process
    public static object Accessible(IntPtr hwnd)
    {
        Guid iid = new Guid("00020400-0000-0000-C000-000000000046");   // IDispatch
        object obj = null;
        int hr = AccessibleObjectFromWindow(hwnd, 0xFFFFFFFC, ref iid, out obj);  // OBJID_CLIENT
        if (hr != 0) return null;
        return obj;
    }

    public static string Prop(object obj, string name)
    {
        if (obj == null) return "(no object)";
        try {
            object v = obj.GetType().InvokeMember(name, BindingFlags.GetProperty,
                                                  null, obj, null);
            return v == null ? "(null)" : v.ToString();
        } catch (Exception e) { return "(unreadable: " + e.GetType().Name + ")"; }
    }

    public static string ChildProp(object obj, string name, int child)
    {
        if (obj == null) return "(no object)";
        try {
            object v = obj.GetType().InvokeMember(name, BindingFlags.GetProperty,
                                                  null, obj, new object[] { child });
            return v == null ? "(null)" : v.ToString();
        } catch (Exception e) { return "(unreadable: " + e.GetType().Name + ")"; }
    }
}
'@
  try {
    Add-Type -TypeDefinition $code -ReferencedAssemblies 'System.dll'
  } catch {
    $why = 'this PowerShell could not compile the probe helper: ' + $_.Exception.Message
    Add-Line $why
    $log.ToString() | Out-File -FilePath $outPath -Encoding UTF8
    Write-Host $why
    Write-Host ('Saved: ' + $outPath)
    return
  }
}

$uiaOk = $false
try {
  [void][System.Reflection.Assembly]::LoadWithPartialName('UIAutomationClient')
  [void][System.Reflection.Assembly]::LoadWithPartialName('UIAutomationTypes')
  $null = [System.Windows.Automation.AutomationElement]::RootElement
  $uiaOk = $true
} catch { $uiaOk = $false }

# a name is described, never copied: length plus what kinds of characters it holds
function Describe([string]$s) {
  if ($s -eq $null) { return '(null)' }
  if ($s -eq '') { return '(empty)' }
  $digits = 0; $latin = 0; $arabic = 0; $other = 0
  foreach ($ch in $s.ToCharArray()) {
    $c = [int]$ch
    if ($c -ge 48 -and $c -le 57) { $digits = $digits + 1 }
    elseif (($c -ge 65 -and $c -le 90) -or ($c -ge 97 -and $c -le 122)) { $latin = $latin + 1 }
    elseif ($c -ge 0x0600 -and $c -le 0x06FF) { $arabic = $arabic + 1 }
    else { $other = $other + 1 }
  }
  $out = 'len=' + $s.Length + ' digits=' + $digits + ' latin=' + $latin
  $out = $out + ' arabic=' + $arabic + ' other=' + $other
  return $out
}

# ---------------------------------------------------------------- identity
Write-Host ''
Write-Host 'Read-only accessibility probe. It types nothing and saves nothing.'
Write-Host ''
Write-Host 'Within the next 10 seconds: click ONCE inside the Pharma Fly invoice'
Write-Host 'window, with the purchase invoice open and its grid showing lines.'
Write-Host ''
for ($i = 10; $i -gt 0; $i--) {
  Write-Host ('  starting in ' + $i + ' ...')
  Start-Sleep -Milliseconds 1000
}

$fg = [PfAcc]::Foreground()
$target = [PfAcc]::Root($fg)
$proc = [PfAcc]::Proc($target)
$cls = [PfAcc]::ClassNameOf($target)

Add-Line '--- identity check ---'
Add-Line ('process  = ' + $proc)
Add-Line ('class    = ' + $cls)
Add-Line ('title    = ' + [PfAcc]::Title($target))
$procOk = $proc.ToLower().Contains('pharma')
Add-Line ('process name matches Pharma Fly = ' + $procOk)
Add-Line ''

if (-not $procOk) {
  Add-Line 'RESULT: nothing probed, the window is not Pharma Fly.'
  $log.ToString() | Out-File -FilePath $outPath -Encoding UTF8
  Write-Host ('That window is not Pharma Fly (' + $proc + '), so nothing was probed.')
  Write-Host ('Saved: ' + $outPath)
  return
}

# ---------------------------------------------------------------- the grid
Add-Line '--- grids found in this program ---'
$grids = @()
foreach ($w in [PfAcc]::WindowsOfProcess($proc)) {
  foreach ($g in [PfAcc]::ChildrenOfClass($w, 'MSFlexGridWndClass')) { $grids = $grids + $g }
}
if ($grids.Count -eq 0) { Add-Line '  (no MSFlexGridWndClass window found)' }
$n = 0
foreach ($g in $grids) {
  $n = $n + 1
  Add-Line ('  grid ' + $n + ': hwnd=0x' + $g.ToInt64().ToString('X') + ' rect=' + [PfAcc]::RectOf($g))
}
Add-Line ''

Add-Line '--- accessibility of each grid (names described, never copied) ---'
$n = 0
foreach ($g in $grids) {
  $n = $n + 1
  Add-Line ('grid ' + $n + ' hwnd=0x' + $g.ToInt64().ToString('X'))
  $obj = [PfAcc]::Accessible($g)
  if ($obj -eq $null) {
    Add-Line '  msaa: no accessible object (AccessibleObjectFromWindow failed)'
  } else {
    $count = [PfAcc]::Prop($obj, 'accChildCount')
    Add-Line ('  msaa: accChildCount = ' + $count)
    Add-Line ('  msaa: accName (the grid itself) = ' + (Describe ([PfAcc]::Prop($obj, 'accName'))))
    Add-Line ('  msaa: accRole = ' + [PfAcc]::Prop($obj, 'accRole'))
    Add-Line ('  msaa: accValue = ' + (Describe ([PfAcc]::Prop($obj, 'accValue'))))
    # a child we cannot read ends the walk, whatever kind of error it was:
    # asking past accChildCount comes back as COMException on a COM control and
    # as a wrapped exception on anything else, and both mean the same thing here
    $declared = -1
    if ($count -match '^[0-9]+$') { $declared = [int]$count }
    if ($declared -eq 0) { Add-Line '  msaa: the grid reports no child objects at all' }
    $limit = 40
    if ($declared -gt 0 -and $declared -lt $limit) { $limit = $declared }
    $i = 1
    while ($i -le $limit) {
      $name = [PfAcc]::ChildProp($obj, 'accName', $i)
      if ($name.StartsWith('(unreadable')) { break }
      Add-Line ('    child ' + $i + ': role=' + [PfAcc]::ChildProp($obj, 'accRole', $i) + ' name=' + (Describe $name))
      $i = $i + 1
    }
    if ($i -gt $limit) { Add-Line ('    (stopped at ' + $limit + ' children)') }
  }

  if ($uiaOk) {
    try {
      $el = $null
      $tops = [System.Windows.Automation.AutomationElement]::RootElement.FindAll(
        [System.Windows.Automation.TreeScope]::Children,
        [System.Windows.Automation.Condition]::TrueCondition)
      $k = 0
      while ($k -lt $tops.Count) {
        $e = $tops.Item($k)
        try { if ([int64]$e.Current.NativeWindowHandle -eq [int64]$g.ToInt64()) { $el = $e } } catch { }
        $k = $k + 1
      }
      if ($null -eq $el) {
        Add-Line '  uia: this grid is not a top-level window, so uia is asked through its parent'
        $parent = [PfAcc]::Root($g)
        $pEl = $null
        $k = 0
        while ($k -lt $tops.Count) {
          $e = $tops.Item($k)
          try { if ([int64]$e.Current.NativeWindowHandle -eq [int64]$parent.ToInt64()) { $pEl = $e } } catch { }
          $k = $k + 1
        }
        if ($null -ne $pEl) {
          $kids = $pEl.FindAll([System.Windows.Automation.TreeScope]::Descendants,
                               [System.Windows.Automation.Condition]::TrueCondition)
          Add-Line ('  uia: descendants of the parent window = ' + $kids.Count)
          $k = 0
          while ($k -lt $kids.Count -and $k -lt 60) {
            $c = $kids.Item($k).Current
            $t = $c.ControlType.ProgrammaticName
            $nm = '(name not recorded)'
            if ($t -eq 'ControlType.HeaderItem' -or $t -eq 'ControlType.Button' -or $t -eq 'ControlType.Pane') {
              $nm = Describe $c.Name
            }
            # the rectangle is what lets a field be named by where it sits on the
            # form, since the name is described rather than copied
            $rt = 'offscreen'
            $r = $c.BoundingRectangle
            if ($r -ne $null -and -not [double]::IsInfinity($r.X) -and -not [double]::IsInfinity($r.Width)) {
              $rt = '' + [int]$r.X + ',' + [int]$r.Y + ',' + [int]$r.Width + 'x' + [int]$r.Height
            }
            Add-Line ('    uia ' + $k + ': type=' + $t + ' class=' + $c.ClassName + ' id=' + $c.AutomationId + ' rect=' + $rt + ' name=' + $nm)
            $k = $k + 1
          }
        }
      }
    } catch { Add-Line ('  uia: unavailable (' + $_.Exception.Message + ')') }
  }
  Add-Line ''
}

$log.ToString() | Out-File -FilePath $outPath -Encoding UTF8
Write-Host ''
Write-Host ('Saved: ' + $outPath)
Write-Host 'Send that file back as it is.'
Write-Host ''
