# pfcap-scroll.ps1 - read-only: where Pharma Fly's invoice grid is scrolled to.
#
# The question it answers: when the invoice runs past the screen, how many rows
# have scrolled off the top? The grid keeps that in its own vertical scrollbar,
# in row units, and the answer is what turns "the caret is on the fourth visible
# row" into "the caret is on line 14".
#
# It types nothing, saves nothing, and writes nothing into Pharma Fly. The only
# file it creates is its own report, on the Desktop.
#
# Run it as a normal user:
#   powershell -NoProfile -ExecutionPolicy Bypass -File "%USERPROFILE%\Desktop\pfcap-scroll.ps1"

$ErrorActionPreference = 'Continue'
$outPath = Join-Path $env:USERPROFILE 'Desktop\pfcap-scroll-output.txt'
$log = New-Object System.Text.StringBuilder
function Add-Line([string]$s) { [void]$log.AppendLine($s) }

Add-Line '=== pfcap scroll: where the invoice grid is scrolled to ==='
Add-Line ('time       = ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
Add-Line ('computer   = ' + $env:COMPUTERNAME + '   user = ' + $env:USERNAME)
Add-Line ('powershell = ' + $PSVersionTable.PSVersion.ToString())
Add-Line ''

try {
  Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Collections.Generic;
using System.Runtime.InteropServices;

public class PfScroll {
    public delegate bool EnumProc(IntPtr h, IntPtr p);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr p);
    [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr parent, EnumProc cb, IntPtr p);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")] public static extern IntPtr GetParent(IntPtr h);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")] public static extern bool GetScrollInfo(IntPtr h, int bar, ref SCROLLINFO si);
    [DllImport("user32.dll")] public static extern int GetScrollPos(IntPtr h, int bar);

    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)] public struct SCROLLINFO {
        public uint cbSize; public uint fMask; public int nMin; public int nMax;
        public uint nPage; public int nPos; public int nTrackPos;
    }

    public static string ClassOf(IntPtr h) {
        StringBuilder sb = new StringBuilder(256);
        GetClassName(h, sb, 256);
        return sb.ToString();
    }

    public static string RectOf(IntPtr h) {
        RECT r;
        GetWindowRect(h, out r);
        return r.Left + "," + r.Top + "," + (r.Right - r.Left) + "x" + (r.Bottom - r.Top);
    }

    public static string ProcOf(IntPtr h) {
        uint pid;
        GetWindowThreadProcessId(h, out pid);
        try { return System.Diagnostics.Process.GetProcessById((int)pid).ProcessName; }
        catch { return "?"; }
    }

    // every MSFlexGrid window of every process whose name mentions pharma
    public static IntPtr[] Grids() {
        List<IntPtr> found = new List<IntPtr>();
        EnumProc top = delegate(IntPtr h, IntPtr p) {
            string proc = ProcOf(h);
            if (proc.ToLower().Contains("pharma")) {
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

    public static string ScrollOf(IntPtr h) {
        SCROLLINFO si = new SCROLLINFO();
        si.cbSize = (uint)Marshal.SizeOf(typeof(SCROLLINFO));
        si.fMask = 0x17;                                  // SIF_ALL
        bool ok = GetScrollInfo(h, 1, ref si);            // SB_VERT
        int pos = GetScrollPos(h, 1);
        return "ok=" + ok + " nPos=" + si.nPos + " nPage=" + si.nPage
             + " nMin=" + si.nMin + " nMax=" + si.nMax + " getscrollpos=" + pos;
    }
}
'@
} catch {
  Add-Line ('this PowerShell could not compile the helper: ' + $_.Exception.Message)
  $log.ToString() | Out-File -FilePath $outPath -Encoding UTF8
  Write-Host 'This machine could not compile the helper. Nothing read.'
  Write-Host ('Saved: ' + $outPath + '  - send it and I will work around it.')
  return
}

$grids = [PfScroll]::Grids()
if ($grids.Count -eq 0) {
  Add-Line 'no MSFlexGrid window was found in a program named like Pharma Fly.'
  Add-Line 'Open the purchase invoice and run this again.'
  $log.ToString() | Out-File -FilePath $outPath -Encoding UTF8
  Write-Host 'No Pharma Fly grid found. Open the purchase invoice and run it again.'
  Write-Host ('Saved: ' + $outPath)
  return
}

$n = 0
foreach ($g in $grids) {
  $n = $n + 1
  $parent = [PfScroll]::GetParent($g)
  Add-Line ('grid ' + $n + ': hwnd=0x' + $g.ToInt64().ToString('X') + ' rect=' + [PfScroll]::RectOf($g))
  Add-Line ('  parent = class=' + [PfScroll]::ClassOf($parent) + ' rect=' + [PfScroll]::RectOf($parent))
  Add-Line ('  scroll = ' + [PfScroll]::ScrollOf($g))
  Add-Line ''
}

$log.ToString() | Out-File -FilePath $outPath -Encoding UTF8
Write-Host ''
Write-Host ('Saved: ' + $outPath)
Write-Host 'Send that file back as it is.'
Write-Host ''
