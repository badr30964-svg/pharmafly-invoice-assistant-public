# pfcap-rownum.ps1 - read-only: does the first column crop land on the row numbers?
#
# The template match was built from his screenshots. What is unproven is whether a
# live screen capture gives the same pixels and whether the crop still lands on the
# first column once the grid is scrolled. So this captures two pictures and saves
# them: the whole grid, and the 26 pixel strip of the first column. Nothing is
# matched here; the pictures are the evidence.
#
# It types nothing and saves nothing except its own two files on the Desktop.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File "%USERPROFILE%\Desktop\pfcap-rownum.ps1"

$ErrorActionPreference = 'Continue'
$outPath = Join-Path $env:USERPROFILE 'Desktop\pfcap-rownum-output.txt'
$log = New-Object System.Text.StringBuilder
function Add-Line([string]$s) { [void]$log.AppendLine($s) }

Add-Line '=== pfcap row number: does the first column crop land on the digits ==='
Add-Line ('time       = ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
Add-Line ('computer   = ' + $env:COMPUTERNAME + '   user = ' + $env:USERNAME)
Add-Line ('powershell = ' + $PSVersionTable.PSVersion.ToString())
Add-Line ''

Add-Type -AssemblyName System.Drawing
Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Collections.Generic;
using System.Runtime.InteropServices;

public class PfRow {
    public delegate bool EnumProc(IntPtr h, IntPtr p);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr p);
    [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr parent, EnumProc cb, IntPtr p);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);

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
}
'@

$grids = [PfRow]::Grids()
if ($grids.Count -eq 0) {
  Add-Line 'no Pharma Fly grid found.'
  $log.ToString() | Out-File -FilePath $outPath -Encoding UTF8
  Write-Host 'No Pharma Fly grid found. Open the purchase invoice and run it again.'
  Write-Host ('Saved: ' + $outPath)
  return
}

$n = 0
foreach ($g in $grids) {
  $n = $n + 1
  $r = New-Object PfRow+RECT
  [void][PfRow]::GetWindowRect($g, [ref]$r)
  $w = $r.Right - $r.Left
  $h = $r.Bottom - $r.Top
  Add-Line ('grid ' + $n + ': rect=' + $r.Left + ',' + $r.Top + ',' + $w + 'x' + $h)

  if ($w -lt 40 -or $h -lt 40) { Add-Line '  too small to crop'; continue }

  $whole = New-Object System.Drawing.Bitmap $w, $h
  $g1 = [System.Drawing.Graphics]::FromImage($whole)
  $g1.CopyFromScreen($r.Left, $r.Top, 0, 0, (New-Object System.Drawing.Size $w, $h))
  $path1 = Join-Path $env:USERPROFILE ('Desktop\pfcap-grid-' + $n + '.png')
  $whole.Save($path1, [System.Drawing.Imaging.ImageFormat]::Png)
  $g1.Dispose(); $whole.Dispose()

  # the first column is 26 pixels wide and the header is 40 tall, measured
  $stripH = $h - 40
  $strip = New-Object System.Drawing.Bitmap 26, $stripH
  $g2 = [System.Drawing.Graphics]::FromImage($strip)
  $g2.CopyFromScreen($r.Left, $r.Top + 40, 0, 0, (New-Object System.Drawing.Size 26, $stripH))
  $path2 = Join-Path $env:USERPROFILE ('Desktop\pfcap-firstcol-' + $n + '.png')
  $strip.Save($path2, [System.Drawing.Imaging.ImageFormat]::Png)
  $g2.Dispose(); $strip.Dispose()

  Add-Line ('  saved ' + $path1)
  Add-Line ('  saved ' + $path2 + '  (26x' + $stripH + ')')
  Add-Line ''
}

$log.ToString() | Out-File -FilePath $outPath -Encoding UTF8
Write-Host ''
Write-Host ('Saved: ' + $outPath)
Write-Host 'Send that file and the pictures it names, as they are.'
Write-Host ''
