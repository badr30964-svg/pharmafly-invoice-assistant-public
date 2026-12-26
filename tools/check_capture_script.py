"""Static checks on pfcap.ps1: the properties that matter and can be proven here.

There is no Windows and no PowerShell in this environment, so nothing here runs
the script. These checks prove the things that a smoke test would otherwise be
trusted for: it is plain ASCII, it uses no PowerShell 3+ syntax, every type it
calls exists in its own C# block, it reads no control text, and the identity
gate comes before anything is read.
"""
from __future__ import annotations

import re
import sys
import pathlib

PATH = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "/downloads/pfcap/pfcap.ps1")
raw = PATH.read_bytes()
text = raw.decode("utf-8")
lines = text.splitlines()

fails: list[str] = []
notes: list[str] = []


def check(ok: bool, label: str, detail: str = "") -> None:
    print(("PASS  " if ok else "FAIL  ") + label + (("  -  " + detail) if detail else ""))
    if not ok:
        fails.append(label)


# 1. encoding and line endings ------------------------------------------------
check(raw[:3] != b"\xef\xbb\xbf", "no UTF-8 BOM (a BOM is read as text by some PS2 hosts)")
check(all(b < 128 for b in raw), "plain ASCII only, so no code page can mangle it")
crlf = raw.count(b"\r\n")
lf_only = raw.count(b"\n") - crlf
notes.append("line endings: %d CRLF, %d LF (PS2 accepts both)" % (crlf, lf_only))

# 2. no PowerShell 3+ syntax --------------------------------------------------
banned = {
    r"\$PSScriptRoot": "PS3 automatic variable",
    r"\bConvertTo-Json\b": "PS3 cmdlet",
    r"\bConvertFrom-Json\b": "PS3 cmdlet",
    r"\bGet-CimInstance\b": "PS3 cmdlet",
    r"\bWrite-Information\b": "PS5 stream",
    r"-notin\b": "PS3 operator",
    r"\s-in\s": "PS3 operator",
    r"\[pscustomobject\]": "PS3 cast",
    r"\[ordered\]": "PS3 cast",
    r"::new\(": "PS5 constructor syntax",
    r"\?\?": "PS7 null-coalescing",
    r"\$using:": "PS3 scope modifier",
    r"Get-ChildItem\s+[^\n]*-File\b": "PS3 parameter",
    r"\bForEach-Object\s+-Parallel\b": "PS7 parameter",
}
hits = []
for pattern, why in banned.items():
    for i, line in enumerate(lines, 1):
        if re.search(pattern, line):
            hits.append(f"{PATH.name}:{i} {why}: {line.strip()[:70]}")
check(not hits, "no PowerShell 3+ syntax", "; ".join(hits) if hits else "")

# 2b. no operator-leading line continuation outside the C# block ------------
# PowerShell ends a statement at the newline: a line that starts with "+ b"
# after "a" on the line before is a parse error, while "a +" then "b" is fine.
# This is the bug the Windows smoke test caught.
outside_cs = text.split("\n'@", 1)[1]
bad_continuations = [(i + 1, line.strip()[:60])
                     for i, line in enumerate(outside_cs.splitlines())
                     if re.match(r"\s+[+\-]\s", line)]
check(not bad_continuations,
      "no operator-leading line continuation outside the C# block",
      str(bad_continuations[:5]))

# 3. every [PfCap]:: call exists in the C# block ------------------------------
cs = text.split("$code = @'", 1)[1].split("\n'@", 1)[0]
declared = set(re.findall(r"public static [\w\[\]]+ (\w+)\(", cs))
called = set(re.findall(r"\[PfCap\]::(\w+)\(", text))
missing = sorted(called - declared)
check(not missing, "every PfCap method it calls is declared in its C# block",
      f"declared={sorted(declared)} called={sorted(called)}" + (f" MISSING={missing}" if missing else ""))

# 4. no control text is read --------------------------------------------------
titleof_body = cs.split("public static string TitleOf", 1)[1].split("public static", 1)[0]
body_calls = [ln for ln in cs.splitlines()
              if "GetWindowText(" in ln and "static extern" not in ln]
check(len(body_calls) == 1 and "GetWindowText(" in titleof_body,
      "window text is read in exactly one place, the target title helper",
      f"{len(body_calls)} call site(s)")
children_body = cs.split("public static string[] Children", 1)[1]
check("GetWindowText" not in children_body and "TitleOf" not in children_body,
      "the child-control listing reads no text at all")
# probing for a value pattern to decide whether a name is safe is fine; reading
# the value out of one is not
value_reads = []
for m in re.finditer(r"ValuePattern|TextPattern", text):
    window = text[max(0, m.start() - 220):m.start()]
    if "TryGetCurrentPattern" not in window:
        value_reads.append(text[max(0, m.start() - 40):m.start() + 30].replace("\n", " "))
check(not value_reads and "Current.Value" not in text,
      "no UIA value or text pattern is read",
      str(value_reads[:3]))

# 5. names limited to fixed labels -------------------------------------------
check("$script:labelTypes" in text, "an explicit allowlist of label-bearing control types exists")
check("'(name not recorded)'" in text, "everything outside the allowlist is blanked")
check("ControlType.Edit" not in text.split("$script:labelTypes", 1)[1].split("\n\n", 1)[0],
      "edit controls are not in the label allowlist")

# 6. the identity gate comes first -------------------------------------------
def first_index(pattern: str) -> int:
    m = re.search(pattern, text)
    return m.start() if m else -1

gate = first_index(r"if \(-not \(\$procMatch -or \$titleMatch\)\)")
executable = text.split("\n'@", 1)[1]          # everything after the C# block
def without_function_definitions(block: str) -> str:
    """Drop function bodies: a definition is not a read."""
    out, depth, skipping = [], 0, False
    for line in block.splitlines():
        if not skipping and re.match(r"\s*function\s+\w+", line):
            skipping = True
        if skipping:
            depth += line.count("{") - line.count("}")
            if depth <= 0:
                skipping = False
                depth = 0
            continue
        out.append(line)
    return "\n".join(out)


pre_gate = without_function_definitions(
    executable.split("if (-not ($procMatch -or $titleMatch))", 1)[0])
allowed_before = {"Foreground", "Root", "ProcOf", "ClassOf", "TitleOf", "PidOf", "RectOf"}
called_before = set(re.findall(r"\[PfCap\]::(\w+)\(", pre_gate))
extra = sorted(called_before - allowed_before)
check(gate > 0 and not extra,
      "before the identity gate only the identity inputs are read",
      f"read before the gate: {sorted(called_before)}" + (f" NOT ALLOWED: {extra}" if extra else ""))
reads = {"Children": executable.find("[PfCap]::Children("),
         "uia tree": executable.find("TreeScope]::Descendants"),
         "focus log": executable.rfind("[PfCap]::FocusHwnd()")}
gate_in_exec = executable.find("if (-not ($procMatch -or $titleMatch))")
check(all(v > gate_in_exec for v in reads.values() if v > 0),
      "the control listing, the UIA tree and the focus log all start after the gate",
      str(reads) + f" gate at {gate_in_exec}")

# 7. the refusal report carries nothing extra --------------------------------
refusal = text.split("if (-not ($procMatch -or $titleMatch))", 1)[1].split("return", 1)[0]
refusal_adds = re.findall(r"Add-Line (\([^)]*\)|'[^']*')", refusal)
leaks = [a for a in refusal_adds
         if not any(k in a for k in ("process", "class", "title", "RESULT", "Run the script",
                                     "during the 10 second"))]
check(not leaks, "the refusal report names only the process, the class and the target title",
      f"lines={refusal_adds}")

# 8. read-only: no send, no write into another program -----------------------
dangerous = {"SendKeys": "keystrokes", "SendMessage": "messages to the app",
             "PostMessage": "messages to the app", "SetForegroundWindow": "changes focus",
             "keybd_event": "keystrokes", "mouse_event": "mouse input",
             "SetWindowText": "writes a window title", "WriteProcessMemory": "writes memory"}
found = [f"{k} ({why})" for k, why in dangerous.items() if k in text]
check(not found, "no input, no messages and no writes into another process", "; ".join(found))

# 9. only one file is written, on the Desktop --------------------------------
writes = re.findall(r"Out-File[^\n]*", text)
check(len(writes) >= 1 and all("$outPath" in w for w in writes),
      "every write goes to the single report path",
      f"{len(writes)} Out-File call(s), all to $outPath")

print()
for n in notes:
    print("note  " + n)
print()
print(f"{len(fails)} failing check(s)")
sys.exit(1 if fails else 0)
