# pfcap-editor.ps1 - read-only: does the cell editor's text update while he types?
#
# The probe proved the editor's text is visible once. This asks the next question:
# does it update after every keystroke, and which of the two routes answers, the
# window message or the automation interface. It prints lengths and character
# classes, never the value itself: the point is whether the read works, not what
# the invoice says.
#
# It types nothing. He types; this only reads, five times, two seconds apart.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File "%USERPROFILE%\Desktop\pfcap-editor.ps1"

$ErrorActionPreference = 'Continue'
$outPath = Join-Path $env:USERPROFILE 'Desktop\pfcap-editor-output.txt'
$log = New-Object System.Text.StringBuilder
function Add-Line([string]$s) { [void]$log.AppendLine($s) }

function Describe([string]$s) {
  if ($null -eq $s) { return '(null)' }
  if ($s -eq '') { return '(empty)' }
  $digits = 0; $latin = 0; $other = 0
  foreach ($ch in $s.ToCharArray()) {
    $c = [int]$ch
    if ($c -ge 48 -and $c -le 57) { $digits = $digits + 1 }
    elseif (($c -ge 65 -and $c -le 90) -or ($c -ge 97 -and $c -le 122)) { $latin = $latin + 1 }
    else { $other = $other + 1 }
  }
  return 'len=' + $s.Length + ' digits=' + $digits + ' latin=' + $latin + ' other=' + $other
}

Add-Line '=== pfcap editor: does the open cell read back while he types ==='
Add-Line ('time       = ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
Add-Line ('computer   = ' + $env:COMPUTERNAME + '   user = ' + $env:USERNAME)
Add-Line ('powershell = ' + $PSVersionTable.PSVersion.ToString())
Add-Line ''

Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Collections.Generic;
using System.Runtime.InteropServices;

public class PfEditor {
    public delegate bool EnumProc(IntPtr h, IntPtr p);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr p);
    [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr parent, EnumProc cb, IntPtr p);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr SendMessage(IntPtr h, uint msg, IntPtr w, StringBuilder l);

    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }

    public static string ClassOf(IntPtr h) {
        StringBuilder sb = new StringBuilder(256);
        GetClassName(h, sb, 256);
        return sb.ToString();
    }
    public static string ProcOf(IntPtr h) {
        uint pid;
        GetWindowThreadProcessId(h, out pid);
        try { return System.Diagnostics.Process.GetProcessById((int)pid).ProcessName; }
        catch { return "?"; }
    }
    public static string RectOf(IntPtr h) {
        RECT r;
        GetWindowRect(h, out r);
        return r.Left + "," + r.Top + "," + (r.Right - r.Left) + "x" + (r.Bottom - r.Top);
    }
    public static IntPtr[] Grids() {
        List<IntPtr> found = new List<IntPtr>();
        EnumProc top = delegate(IntPtr h, IntPtr p) {
            if (ProcOf(h).ToLower().Contains("pharma")) {
                EnumProc child = delegate(IntPtr c, IntPtr q) {
                    if (ClassOf(c) == "MSFlexGridWndClass") found.Add(c);
                    return true;
                };
                EnumChildWindows(h, child, IntPtr.Zero);
            }
            return true;
        };
        EnumWindows(top, IntPtr.Zero);
        return found.ToArray();
    }
    // the text boxes of the same program, which is where the cell editor lives
    public static IntPtr[] TextBoxes() {
        List<IntPtr> found = new List<IntPtr>();
        EnumProc top = delegate(IntPtr h, IntPtr p) {
            if (ProcOf(h).ToLower().Contains("pharma")) {
                EnumProc child = delegate(IntPtr c, IntPtr q) {
                    if (ClassOf(c) == "ThunderRT6TextBox") found.Add(c);
                    return true;
                };
                EnumChildWindows(h, child, IntPtr.Zero);
            }
            return true;
        };
        EnumWindows(top, IntPtr.Zero);
        return found.ToArray();
    }
    public static string GetText(IntPtr h) {
        StringBuilder sb = new StringBuilder(512);
        SendMessage(h, 0x000D, (IntPtr)512, sb);      // WM_GETTEXT
        return sb.ToString();
    }
}
'@

$grids = [PfEditor]::Grids()
if ($grids.Count -eq 0) {
  Add-Line 'no Pharma Fly grid found.'
  $log.ToString() | Out-File -FilePath $outPath -Encoding UTF8
  Write-Host 'No Pharma Fly grid found. Open the purchase invoice and run it again.'
  Write-Host ('Saved: ' + $outPath)
  return
}
foreach ($g in $grids) {
  Add-Line ('grid: hwnd=0x' + $g.ToInt64().ToString('X') + ' rect=' + [PfEditor]::RectOf($g))
}
Add-Line ''

Write-Host ''
Write-Host 'Read-only. It types nothing and saves nothing.'
Write-Host ''
Write-Host 'Now: click into a line'"'"'s quantity cell and type a number, slowly.'
Write-Host 'Five readings, two seconds apart. Keep the caret in that cell.'
Write-Host ''

for ($i = 1; $i -le 5; $i++) {
  $boxes = [PfEditor]::TextBoxes()
  Add-Line ('sample ' + $i + ' at ' + (Get-Date -Format 'HH:mm:ss'))
  if ($boxes.Count -eq 0) {
    Add-Line '  no text box in the program: the editor is not open'
  }
  foreach ($b in $boxes) {
    $text = [PfEditor]::GetText($b)
    Add-Line ('  box 0x' + $b.ToInt64().ToString('X') + ' rect=' + [PfEditor]::RectOf($b) +
              ' wm_gettext=' + (Describe $text))
  }
  Add-Line ''
  Start-Sleep -Milliseconds 2000
}

$log.ToString() | Out-File -FilePath $outPath -Encoding UTF8
Write-Host ''
Write-Host ('Saved: ' + $outPath)
Write-Host 'Send that file back as it is.'
Write-Host ''
