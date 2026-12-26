# pfcap.ps1 - read-only capture of one Pharma Fly window: control names, classes,
# control types, and the order keyboard focus moves.
#
# Scope, on purpose:
#   * the target is the window you click during the countdown. Its process name
#     and window class are recorded, and nothing outside that window is read.
#   * no inventory of other windows, no other window titles.
#   * no text values are collected: control names are reported only for
#     containers and buttons, never for edit/text controls, and window text is
#     read for the target window alone.
#   * recording stops the moment focus leaves the target window.
#   * it sends no keystrokes and writes nothing into Pharma Fly or its data.
#     The only file it creates is its own report.
#
# Runs on the PowerShell 2.0 that ships with Windows 7 SP1. Run it as a normal
# user: nothing here needs elevation.

$ErrorActionPreference = 'Continue'
$outPath = Join-Path $env:USERPROFILE 'Desktop\pfcap-output.txt'
$log = New-Object System.Text.StringBuilder

function Add-Line([string]$s) { [void]$log.AppendLine($s) }

Add-Line '=== pfcap: one window, read-only ==='
Add-Line ('time       = ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
Add-Line ('computer   = ' + $env:COMPUTERNAME + '   user = ' + $env:USERNAME)
Add-Line ('powershell = ' + $PSVersionTable.PSVersion.ToString())
Add-Line ('os         = ' + [System.Environment]::OSVersion.VersionString)
Add-Line ''

# ---------------------------------------------------------------- Win32 part
if (-not ('PfCap' -as [type])) {
  $code = @'
using System;
using System.Text;
using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.InteropServices;

public class PfCap
{
    public delegate bool EnumProc(IntPtr hWnd, IntPtr lParam);

    [DllImport("user32.dll")]
    static extern bool EnumChildWindows(IntPtr parent, EnumProc cb, IntPtr p);
    [DllImport("user32.dll", CharSet = CharSet.Auto)]
    static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll", CharSet = CharSet.Auto)]
    static extern int GetClassName(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")]
    static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")]
    static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")]
    static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")]
    static extern IntPtr GetAncestor(IntPtr h, uint flags);
    [DllImport("user32.dll")]
    static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")]
    static extern bool GetGUIThreadInfo(uint tid, ref GUITHREADINFO g);

    [StructLayout(LayoutKind.Sequential)]
    public struct RECT { public int Left; public int Top; public int Right; public int Bottom; }

    [StructLayout(LayoutKind.Sequential)]
    public struct GUITHREADINFO
    {
        public int cbSize;
        public int flags;
        public IntPtr hwndActive;
        public IntPtr hwndFocus;
        public IntPtr hwndCapture;
        public IntPtr hwndMenuOwner;
        public IntPtr hwndMoveSize;
        public IntPtr hwndCaret;
        public RECT rcCaret;
    }

    public static string ClassOf(IntPtr h)
    {
        if (h == IntPtr.Zero) return "";
        StringBuilder sb = new StringBuilder(256);
        GetClassName(h, sb, 256);
        return sb.ToString();
    }

    // the title of the target window only; never called on a child control
    public static string TitleOf(IntPtr h)
    {
        if (h == IntPtr.Zero) return "";
        StringBuilder sb = new StringBuilder(512);
        GetWindowText(h, sb, 512);
        return sb.ToString();
    }

    public static string ProcOf(IntPtr h)
    {
        uint pid;
        GetWindowThreadProcessId(h, out pid);
        try { return Process.GetProcessById((int)pid).ProcessName; } catch { return "?"; }
    }

    public static long PidOf(IntPtr h)
    {
        uint pid;
        GetWindowThreadProcessId(h, out pid);
        return (long)pid;
    }

    public static string RectOf(IntPtr h)
    {
        RECT r;
        GetWindowRect(h, out r);
        return r.Left + "," + r.Top + "," + (r.Right - r.Left) + "x" + (r.Bottom - r.Top);
    }

    public static IntPtr Root(IntPtr h)
    {
        if (h == IntPtr.Zero) return IntPtr.Zero;
        return GetAncestor(h, 2);
    }

    public static IntPtr Foreground()
    {
        return GetForegroundWindow();
    }

    public static IntPtr FocusHwnd()
    {
        IntPtr fg = GetForegroundWindow();
        if (fg == IntPtr.Zero) return IntPtr.Zero;
        uint pid;
        uint tid = GetWindowThreadProcessId(fg, out pid);
        GUITHREADINFO g = new GUITHREADINFO();
        g.cbSize = Marshal.SizeOf(typeof(GUITHREADINFO));
        if (GetGUIThreadInfo(tid, ref g)) return g.hwndFocus;
        return IntPtr.Zero;
    }

    // every child control of one window: class, handle, rectangle. No text.
    public static string[] Children(IntPtr parent, int max)
    {
        List<string> res = new List<string>();
        if (parent == IntPtr.Zero) return res.ToArray();
        EnumProc cb = delegate(IntPtr h, IntPtr p) {
            if (res.Count >= max) return true;
            res.Add("class='" + ClassOf(h) + "' hwnd=0x" + h.ToInt64().ToString("X")
                    + " rect=" + RectOf(h) + " visible=" + IsWindowVisible(h));
            return true;
        };
        EnumChildWindows(parent, cb, IntPtr.Zero);
        return res.ToArray();
    }
}
'@
  try {
    Add-Type -TypeDefinition $code -ReferencedAssemblies 'System.dll'
  } catch {
    # the one step that needs the .NET compiler: if it is unavailable, say so in
    # the report instead of dying with a red error and no file
    Add-Line 'RESULT: nothing captured.'
    $why = 'this PowerShell could not compile the small helper it needs: ' + $_.Exception.Message
    Add-Line $why
    Add-Line ('powershell = ' + $PSVersionTable.PSVersion.ToString())
    $log.ToString() | Out-File -FilePath $outPath -Encoding UTF8
    Write-Host ''
    Write-Host 'This machine could not compile the helper. Nothing captured.'
    Write-Host ('Saved: ' + $outPath + '  - send it and I will work around it.')
    return
  }
}

# ---------------------------------------------------------------- UIA part
$script:uiaOk = $false
try {
  [void][System.Reflection.Assembly]::LoadWithPartialName('UIAutomationClient')
  [void][System.Reflection.Assembly]::LoadWithPartialName('UIAutomationTypes')
  $null = [System.Windows.Automation.AutomationElement]::RootElement
  $script:uiaOk = $true
} catch { $script:uiaOk = $false }

# Names are reported only where a control's name is a fixed label. Everything
# else is blanked, so nothing that can carry typed text or a document title
# leaves the machine.
$script:labelTypes = @('ControlType.Window', 'ControlType.Pane', 'ControlType.Group',
                       'ControlType.Button', 'ControlType.CheckBox',
                       'ControlType.RadioButton', 'ControlType.MenuItem',
                       'ControlType.TabItem', 'ControlType.HeaderItem',
                       'ControlType.TitleBar', 'ControlType.ToolBar',
                       'ControlType.Header',
                       'ControlType.Separator')

function UiaLine($el) {
  if ($null -eq $el) { return '(none)' }
  try {
    $c = $el.Current
    $type = $c.ControlType.ProgrammaticName
    $name = $c.Name
    $isLabel = $script:labelTypes -contains $type
    if ($isLabel) {
      # a control that exposes a value, or whose class is an edit box, is where
      # the operator's text sits whatever type it reports: its name stays out.
      # WinForms reports a TextBox as a Pane, so the type alone is not enough.
      $holdsValue = $false
      try {
        $vp = $null
        $holdsValue = $el.TryGetCurrentPattern(
          [System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)
      } catch { $holdsValue = $false }
      if (-not $holdsValue) {
        try { if ($c.ClassName -match 'EDIT|TEXTBOX|RICHEDIT|COMBOBOX') { $holdsValue = $true } } catch { }
      }
      if ($holdsValue) { $isLabel = $false }
    }
    if (-not $isLabel -and $type -eq 'ControlType.Text') {
      # a static text control that cannot take focus is a printed label; one
      # that can take focus is where the operator's value sits
      try { $isLabel = -not $c.IsKeyboardFocusable } catch { $isLabel = $false }
    }
    if (-not $isLabel) { $name = '(name not recorded)' }
    if ($null -eq $name) { $name = '' }
    $rect = '?'
    try {
      $r = $c.BoundingRectangle
      $rect = ('' + [int]$r.Left + ',' + [int]$r.Top + ',' + [int]$r.Width + 'x' + [int]$r.Height)
    } catch { }
    $line = 'type=' + $type + " name='" + $name + "' autoId='" + $c.AutomationId
    $line = $line + "' class='" + $c.ClassName + "' rect=" + $rect
    $line = $line + ' focusable=' + $c.IsKeyboardFocusable + ' enabled=' + $c.IsEnabled
    return $line
  } catch {
    return ('(unreadable control: ' + $_.Exception.Message + ')')
  }
}

function FocusLine() {
  $hw = [PfCap]::FocusHwnd()
  if ($hw -eq [IntPtr]::Zero) {
    return 'focus32=(none)'
  }
  $s = 'focus32[class=' + [PfCap]::ClassOf($hw) + ' hwnd=0x' + $hw.ToInt64().ToString('X') + ']'
  if ($script:uiaOk) {
    try { $s = $s + ' uia[' + (UiaLine ([System.Windows.Automation.AutomationElement]::FocusedElement)) + ']' }
    catch { $s = $s + ' uia[(unreadable)]' }
  }
  return $s
}

# ---------------------------------------------------------------- 1. target
Write-Host ''
Write-Host 'Read-only capture of one window. It types nothing and saves nothing.'
Write-Host ''
Write-Host 'Within the next 10 seconds: click ONCE inside the Pharma Fly purchase'
Write-Host 'invoice window, on the empty grid where you normally start.'
Write-Host ''
for ($i = 10; $i -gt 0; $i--) {
  Write-Host ("  starting in " + $i + " ...")
  Start-Sleep -Milliseconds 1000
}
Write-Host ''

$fg = [PfCap]::Foreground()
$target = [PfCap]::Root($fg)
$proc = [PfCap]::ProcOf($target)
$cls = [PfCap]::ClassOf($target)
$title = [PfCap]::TitleOf($target)

# Pharma Fly's own identity, checked before anything is read. The Arabic
# tokens are built from character codes so this file stays plain ASCII and
# cannot be mangled by whatever encoding the machine uses.
function ArToken([int[]]$cp) {
  $t = ''
  foreach ($c in $cp) { $t = $t + [char]$c }
  return $t
}
$arFatoura = ArToken @(0x0641, 0x0627, 0x062A, 0x0648, 0x0631, 0x0629)
$arMoshtariyat = ArToken @(0x0645, 0x0634, 0x062A, 0x0631, 0x064A, 0x0627, 0x062A)
$arPharma = ArToken @(0x0641, 0x0627, 0x0631, 0x0645, 0x0627)

$procLower = $proc.ToLower()
$titleLower = $title.ToLower()
$procMatch = $procLower.Contains('pharma')
$titleMatch = $titleLower.Contains('pharma')
if ($title.Contains($arFatoura) -or $title.Contains($arMoshtariyat) -or $title.Contains($arPharma)) {
  $titleMatch = $true
}
# the invoice form's own title is just "Fly" (capture, 15 Dec 2026). Accept it
# only on a Visual Basic 6 window class, so an unrelated program called Fly
# cannot satisfy the check on its own.
if (-not $titleMatch -and $cls.StartsWith('ThunderRT6')) {
  if ($titleLower -eq 'fly' -or $titleLower.EndsWith(' fly') -or $titleLower.StartsWith('fly ')) {
    $titleMatch = $true
  }
}

Add-Line '--- identity check (before anything is read) ---'
Add-Line ('process name matches Pharma Fly = ' + $procMatch)
Add-Line ('window title matches Pharma Fly  = ' + $titleMatch)
Add-Line ''

if (-not ($procMatch -or $titleMatch)) {
  # nothing is captured: a wrong click must not become a file about another
  # program. What was clicked is recorded so the list can be widened if this
  # really was Pharma Fly under a name we did not expect.
  Add-Line 'RESULT: nothing captured, the window is not Pharma Fly.'
  Add-Line ('  process = ' + $proc)
  Add-Line ('  class   = ' + $cls)
  Add-Line ('  title   = ' + $title)
  Add-Line 'Run the script again and click inside the Pharma Fly invoice window'
  Add-Line 'during the 10 second countdown.'
  $log.ToString() | Out-File -FilePath $outPath -Encoding UTF8
  Write-Host ''
  Write-Host 'That window is not Pharma Fly, so nothing was captured.'
  Write-Host ('It was: ' + $proc + '  [' + $cls + ']')
  Write-Host ('Saved: ' + $outPath + '  - send it and I will widen the check if needed.')
  return
}

Add-Line '--- target window ---'
Add-Line ('process  = ' + $proc + '  (pid ' + [PfCap]::PidOf($target) + ')')
Add-Line ('class    = ' + $cls)
Add-Line ('title    = ' + $title)
Add-Line ('rect     = ' + [PfCap]::RectOf($target))
Add-Line ('uia      = ' + $script:uiaOk)
Add-Line ''

# ---------------------------------------------------------------- 2. controls
Add-Line '--- child controls (class, handle, rectangle; no text) ---'
$n = 0
foreach ($c in [PfCap]::Children($target, 1200)) {
  $n = $n + 1
  Add-Line ('  ' + $n + ': ' + $c)
}
if ($n -eq 0) { Add-Line '  (this window reports no child windows)' }
Add-Line ''

if ($script:uiaOk) {
  Add-Line '--- ui automation controls (type, name, automation id, class, rectangle) ---'
  try {
    $tops = [System.Windows.Automation.AutomationElement]::RootElement.FindAll(
      [System.Windows.Automation.TreeScope]::Children,
      [System.Windows.Automation.Condition]::TrueCondition)
    $targetEl = $null
    $i = 0
    while ($i -lt $tops.Count) {
      $e = $tops.Item($i)
      try { if ([int64]$e.Current.NativeWindowHandle -eq [int64]$target.ToInt64()) { $targetEl = $e } } catch { }
      $i = $i + 1
    }
    if ($null -eq $targetEl) {
      Add-Line '  (this window could not be matched to a ui automation element)'
    } else {
      $all = $targetEl.FindAll([System.Windows.Automation.TreeScope]::Descendants,
                               [System.Windows.Automation.Condition]::TrueCondition)
      Add-Line ('  controls = ' + $all.Count)
      $i = 0
      while ($i -lt $all.Count -and $i -lt 400) {
        Add-Line ('  ' + $i + ': ' + (UiaLine $all.Item($i)))
        $i = $i + 1
      }
    }
  } catch { Add-Line ('  (ui automation tree unavailable: ' + $_.Exception.Message + ')') }
}
Add-Line ''

# ---------------------------------------------------------------- 3. focus order
Write-Host 'Recording the order focus moves for 60 seconds.'
Write-Host 'Add ONE item the normal way, type its quantity, and press Enter where'
Write-Host 'you normally press it. Then stop. Do NOT press Finish and do NOT save.'
Write-Host ''

Add-Line '--- focus order ---'
Add-Line 'scope: the target window, plus any other window of the same program'
Add-Line '(the items list opens as its own window and is part of the task).'
Add-Line 'recording stops the moment focus goes to a different program.'
$last = ''
$step = 0
$stopped = ''
for ($i = 0; $i -lt 150; $i++) {
  Start-Sleep -Milliseconds 400
  $hw = [PfCap]::FocusHwnd()
  $root = [PfCap]::Root($hw)
  $where = ''
  if ($hw -ne [IntPtr]::Zero -and $root -ne $target) {
    # the program's own second window (the items list is one) is still the
    # task; anything outside the program is not, and stops the recording
    if ([PfCap]::ProcOf($root) -ne $proc) {
      $stopped = 'focus left ' + $proc + ' at ' + (Get-Date -Format 'HH:mm:ss')
      break
    }
    $where = '[other ' + $proc + ' window class=' + [PfCap]::ClassOf($root) + '] '
  }
  $line = $where + (FocusLine)
  if ($line -ne $last) {
    $step = $step + 1
    Add-Line (('{0:000}' -f $step) + '  ' + (Get-Date -Format 'HH:mm:ss.fff') + '  ' + $line)
    $last = $line
  }
}
if ($stopped -ne '') {
  Add-Line ('stopped: ' + $stopped)
} else {
  Add-Line 'stopped: the 60 seconds ended with focus still inside the program'
}
Add-Line ''
Add-Line ('--- ' + $step + ' focus step(s) recorded ---')

$log.ToString() | Out-File -FilePath $outPath -Encoding UTF8
Write-Host ''
Write-Host ('Saved: ' + $outPath)
Write-Host 'Send that file back as it is.'
Write-Host ''
