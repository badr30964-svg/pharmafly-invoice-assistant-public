#!/usr/bin/env python3
"""Print this machine's fingerprint. Its own artefact, outside the program.

Run it once on a new pharmacy PC, send the owner the one line it prints, then
delete it from that machine. It prints 64 hex characters and nothing else:

  * never the raw identifiers, so the serial numbers never travel;
  * no state file, so it starts no trial clock;
  * it reads no licence file and cannot activate anything;
  * the shipped program has no flag, argument or hidden mode that does this.

Standard library only, Python 3.8.10, no network. Built on its own by
packaging/fingerprint_reader.spec; it is never part of the application package.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from pharmafly_assistant.licensing import fingerprint as fp     # noqa: E402
from pharmafly_assistant.licensing import windows_ids           # noqa: E402


def main(argv=None) -> int:
    mark = fp.fingerprint(windows_ids.read_identifiers())
    if mark.weak:
        # nothing usable to send: say why, in one line, without the identifiers
        print("weak fingerprint: fewer than two of the three firmware "
              "identifiers could be read on this machine, so no licence can be "
              "bound to it.", file=sys.stderr)
        return 2
    print(mark.value)
    return 0


if __name__ == "__main__":
    sys.exit(main())
