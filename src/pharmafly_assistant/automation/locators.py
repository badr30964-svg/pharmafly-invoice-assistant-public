"""Where each control is, as class plus offset inside its parent.

Nothing here is an absolute screen position: the window moves, the offsets do
not. The window classes below come from the read-only control-tree capture of
15 December 2026 on the pharmacy PC, so they are the program's own structure,
not a guess. Coordinates are not here: they belong in the config file, because a
different layout of the same form would make them wrong while the class names
stay right.

The rule from `probe.py` still holds: an empty value means unknown, and the live
driver refuses to run while anything it needs is empty. Two things are
deliberately still empty after that capture, because the capture could not tell
them apart:

  * which of the form's text boxes is the invoice number, the date and the
    supplier. Three boxes were seen and their positions recorded under
    `unassigned_textboxes`; assigning them needs one screenshot with the caret
    in each.
  * the column bands of the grid. The capture proved the cell editor moves from
    cell to cell and gave three x positions, but not which column is which.

The grid itself is an MSFlexGrid (VB6 ActiveX). Its documented automation
surface belongs to the VB6 program that hosts it, not to a second process, so
what it gives us is placement certainty: the editor's rectangle says which cell
the caret is in. It is not a way to read the invoice back. Whether values can be
read at all is the open question the accessibility probe answers.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

# the program's own window classes, from the capture of 2026-12-15
MAIN_WINDOW_CLASS = "ThunderRT6MDIForm"
MDI_CLIENT_CLASS = "MDIClient"
FORM_CLASS = "ThunderRT6FormDC"
USER_CONTROL_CLASS = "ThunderRT6UserControlDC"
TEXT_BOX_CLASS = "ThunderRT6TextBox"
GRID_CLASS = "MSFlexGridWndClass"
FRAME_CLASS = "ThunderRT6Frame"

# the process name the program runs under, checked before anything is read
PROCESS_NAME = "PharmaFly"

# what the live driver needs before it may type anything
REQUIRED_KEYS = [
    "main_window",
    "purchase_invoice_window",
    "supplier_field",
    "invoice_no_field",
    "invoice_date_field",
    "items_grid",
    "grid_columns",
]

# His instruction, 17 December 2026: nothing is saved until he has reviewed it
# himself. The automation types the lines and stops at the review screen, so a
# save control is not something the driver needs, and naming one at all is a
# failure: a locator that exists is a locator some later code path can reach.
# This gate makes it unreachable rather than merely unused.
FORBIDDEN_KEYS = ("save", "finish", "accept", "commit", "post", "print")

TEMPLATE: Dict[str, Any] = {
    "_comment": (
        "Filled from the read-only capture of 2026-12-15. Every value is a class "
        "plus an offset inside its parent, never an absolute screen position. "
        "Empty means unknown, and the driver refuses while anything it needs is empty."
    ),
    "main_window": {"class_name": MAIN_WINDOW_CLASS, "process": PROCESS_NAME},
    "purchase_invoice_window": {"class_name": FORM_CLASS, "parent_class": MDI_CLIENT_CLASS},
    # measured on his screen on 2026-12-17, exact pixels: the invoice form at
    # 237,262,713x556, and each box's offset inside it
    "supplier_field": {"class_name": TEXT_BOX_CLASS, "offset": [26, 122],
                       "size": [53, 28]},
    "invoice_no_field": {"class_name": TEXT_BOX_CLASS, "offset": [24, 67],
                         "size": [177, 28]},
    "invoice_date_field": {"class_name": TEXT_BOX_CLASS, "offset": [210, 68],
                           "size": [81, 28]},
    "items_grid": {"class_name": GRID_CLASS},
    # the cell editor: one text box that moves to the focused cell. Its rectangle
    # is how a row and a column are recognised before anything is typed.
    "cell_editor": {"class_name": TEXT_BOX_CLASS},
    # grid geometry, measured from the capture: header height and row pitch are
    # the program's own rhythm, and they are checked again at run time
    "grid_geometry": {"header_height": 40, "row_height": 16},
    # column bands: key -> [x_from, x_to] relative to the grid's left edge.
    # Only what the capture proved is filled; anything else stays out.
    # the three typed stops, from the editor rectangles of two captures and the
    # exact screenshots: x_from..x_to relative to the grid's left edge
    "grid_columns": {"item_cell": [28, 63],
                     "quantity_cell": [268, 296],
                     "expiry_cell": [527, 569]},
    # boxes whose identity the capture could not settle: recorded, not assigned
    "unassigned_textboxes": [],
    "keyboard": {
        "_comment": "Record the real key sequence on the work PC, do not guess.",
        "open_purchase_invoice": "",
        "next_field": "",
        "next_row": "",
    },
}


def _template_copy() -> Dict[str, Any]:
    return json.loads(json.dumps(TEMPLATE))


def _forbidden(data: Dict[str, Any]) -> List[str]:
    """Keys in a locator file that would let something save the invoice."""
    hits = []
    for key in data:
        low = str(key).lower()
        if any(word in low for word in FORBIDDEN_KEYS):
            hits.append(key)
    return hits


class SaveControlNamed(RuntimeError):
    """A locator file names a control that could save the invoice."""

    def __init__(self, keys: List[str]):
        super().__init__(
            "a locator file may not name a control that saves the invoice: "
            + ", ".join(keys))
        self.keys = keys


@dataclass
class Locators:
    data: Dict[str, Any] = field(default_factory=_template_copy)

    def __post_init__(self) -> None:
        hits = _forbidden(self.data)
        if hits:
            raise SaveControlNamed(hits)

    @classmethod
    def load(cls, path: str | Path) -> "Locators":
        p = Path(path)
        if not p.exists():
            return cls()
        return cls(data=json.loads(p.read_text(encoding="utf-8")))

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.data, ensure_ascii=False, indent=2),
                              encoding="utf-8")

    def missing(self) -> List[str]:
        out = []
        for key in REQUIRED_KEYS:
            v = self.data.get(key)
            if not v or (isinstance(v, dict) and not any(
                    k for k in v if not k.startswith("_"))):
                out.append(key)
        return out

    @property
    def complete(self) -> bool:
        return not self.missing()

    def grid_geometry(self) -> Dict[str, int]:
        geo = self.data.get("grid_geometry") or {}
        return {"header_height": int(geo.get("header_height") or 0),
                "row_height": int(geo.get("row_height") or 0)}

    def column_bands(self) -> Dict[str, List[int]]:
        """key -> [x_from, x_to] relative to the grid, as the capture proved it."""
        out = {}
        for key, band in (self.data.get("grid_columns") or {}).items():
            if isinstance(band, (list, tuple)) and len(band) == 2:
                out[key] = [int(band[0]), int(band[1])]
        return out
