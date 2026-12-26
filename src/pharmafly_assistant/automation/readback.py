"""Reading back what was just typed, which is the only check that catches a mistype.

The grid itself cannot be read: the 16 December probe showed both grids reporting
no child objects at all. But the thing the caret types into is a
`ThunderRT6TextBox`, and the same probe showed that VB6 text boxes do hand their
text to UI Automation. So every cell write can be read back from the editor that
is still open on that cell, and compared with what was sent.

That is the difference between hoping a keystroke landed and knowing it did. The
comparison is deliberately loose about shape and strict about digits:

* the program may reformat what it was given, so `072028` read back as `07/2028`
  is the same value and passes;
* a leading zero may be added or dropped by the mask, so `63511` and `063511` are
  the same code;
* anything else that differs is a mismatch, and the batch stops on that line.

An empty read is not a pass. If the editor reports nothing after typing, the write
is unverified, and an unverified write is treated exactly like a failed one.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol

from ..messages_ar import READBACK_EMPTY_AR, READBACK_MISMATCH_AR
from ..parsing.normalize import to_ascii_digits


class ReadBackFailed(RuntimeError):
    """What was typed cannot be confirmed in the cell."""

    def __init__(self, field: str, sent: str, read: Optional[str], reason: str,
                 message_ar: str):
        super().__init__(f"{field}: {reason} (sent {sent!r}, read {read!r})")
        self.field = field
        self.sent = sent
        self.read = read
        self.reason = reason
        self.message_ar = message_ar


class EditorText(Protocol):
    """The editor open on the current cell, as the driver sees it."""

    def read_text(self) -> Optional[str]:
        ...


def canonical(text: Optional[str]) -> str:
    """Digits only, leading zeros dropped: the shape a mask may change."""
    if not text:
        return ""
    digits = "".join(c for c in to_ascii_digits(str(text)) if c.isdigit())
    stripped = digits.lstrip("0")
    return stripped if stripped else ("0" if digits else "")


@dataclass(frozen=True)
class Confirmed:
    field: str
    sent: str
    read: str


def confirm(field: str, sent: str, read: Optional[str]) -> Confirmed:
    """Hold the read-back to what was sent, and refuse to accept a blank."""
    if read is None or not str(read).strip():
        raise ReadBackFailed(field, sent, read, "nothing was read back",
                             READBACK_EMPTY_AR)
    if canonical(sent) != canonical(read):
        raise ReadBackFailed(field, sent, read, "the cell holds something else",
                             READBACK_MISMATCH_AR)
    return Confirmed(field, sent, str(read))


def confirm_from(field: str, sent: str, editor: EditorText) -> Confirmed:
    """The same check, reading the editor that is still open on the cell."""
    return confirm(field, sent, editor.read_text())
