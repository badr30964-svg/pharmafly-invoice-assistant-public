"""How Ahmed enters a line in Pharma Fly, as he described it.

His words, in summary (confirmed with him on 7 December 2026, narrowed on
19 December 2026):
  * the invoice line is typed by the item's CODE: he types the code into the
    code cell, the item name appears immediately, then the quantity and the
    expiry. A name in that cell is an entry path he never asked for, so a line
    with no catalogue code stops instead of falling back to the name;
  * when the item is new to Pharma Fly he types the name, the price and the
    rest, plus the barcode, and the item is created;
  * an item can carry more than one barcode: a second one joins the same item
    instead of creating a duplicate.

His invoices print product names, not barcodes: he confirmed on 8 December
2026 that no supplier prints a per-line barcode, only one code and one barcode
for the invoice itself. So the catalog match is what turns a printed name into
the code the entry needs, and it is the critical component, not the price
extraction. A barcode is still used for a NEW item (he scans the box) and is
kept on the item record, but it is not what an existing line is typed with: the
code is, whether or not the item carries a barcode.

This is his description of his own workflow. It was confirmed in conversation
but cannot be tested here: there is no Pharma Fly on this machine. The check
that settles it is section 7 of docs/windows_checklist.md, run on the work PC.
"""
from __future__ import annotations

ENTRY_EXISTING = "existing_item"
ENTRY_NEW = "new_item"
# Nothing is typed and nothing is saved. A row lands here whenever the match is
# not explicit, an attribute conflicts, or the quantity is not trustworthy.
# "Enter it as a new item" is a separate deliberate act by a human, never the
# fallback for a row we are unsure about.
ENTRY_BLOCKED = "blocked"

# why a row is blocked, machine readable
BLOCK_MATCH_MISSING = "match_missing"          # no catalog, no candidates
BLOCK_MATCH_NOT_EXPLICIT = "match_not_explicit"  # medium/low/none band
BLOCK_CONFLICT = "attribute_conflict"          # route / strength / form
BLOCK_QUANTITY = "quantity_uncertain"
# the catalogue code is the only thing that may be typed in the code cell
BLOCK_CODE_MISSING = "code_missing"
# medicines and anything unclassified need an expiry; a supply a person
# confirmed is entered with the cell left blank (his rule, 8 December 2026)
BLOCK_EXPIRY_MISSING = "expiry_missing"

# An existing item is entered by its catalogue CODE in the code cell, then the
# quantity, then the expiry: his order, confirmed twice. The name is never typed
# by the automation - a name in the code cell is a different entry path he never
# asked for - so a row with no code stops instead.
MODE_CODE = "code"
# kept for the review screen: a person may search by name and pick an item, and
# that pick still has to arrive with a code
MODE_BARCODE = MODE_CODE
MODE_NAME = MODE_CODE

# He types the discount and the tax on every line himself: Pharma Fly does not
# compute them for him (confirmed 8 December 2026). So they are typed fields on
# both entry paths, not fields the program fills.
EXISTING_CODE_FIELDS = ("code", "quantity", "expiry")
# kept as names for callers that still ask; both point at the one live path
EXISTING_BARCODE_FIELDS = EXISTING_CODE_FIELDS
EXISTING_NAME_FIELDS = EXISTING_CODE_FIELDS

NEW_ITEM_FIELDS = (
    "name",
    "unit_price",
    "expiry",
    "batch_no",
    "bonus",
    "barcode",
)

# A new item cannot be entered without these.
NEW_ITEM_REQUIRED = ("name", "unit_price", "barcode")

# For an existing item Pharma Fly computes these itself from the quantity and
# the price already set on the item. The driver must not type them.
PHARMAFLY_COMPUTES = (
    "unit_price",
    "sell_price",
    "line_total",
)

LABELS_AR = {
    ENTRY_EXISTING: "صنف موجود - كود الصنف ثم الكمية والصلاحية",
    ENTRY_NEW: "صنف جديد - بيانات كاملة وباركود",
    ENTRY_BLOCKED: "محجوب - لا يُكتب ولا يُحفظ حتى يحسمه إنسان",
}

BLOCK_LABELS_AR = {
    BLOCK_MATCH_MISSING: "لا يوجد صنف مطابق",
    BLOCK_MATCH_NOT_EXPLICIT: "المطابقة غير مؤكدة",
    BLOCK_CONFLICT: "تعارض في التركيز أو الشكل أو طريق الإعطاء",
    BLOCK_QUANTITY: "الكمية غير مؤكدة",
    BLOCK_CODE_MISSING: "كود الصنف مش معروف - مش هكتب اسم بدل الكود",
    BLOCK_EXPIRY_MISSING: "الصلاحية مطلوبة للسطر ده - مش هكتب تاريخ من عندي",
}

# One short sentence per blocked row: what he does about it, in the words he
# uses. The full reasons, what was read and the candidates stay behind the row.
BLOCK_REASONS_AR = {
    BLOCK_MATCH_MISSING: "الصنف مش في الكتالوج - اختاره",
    BLOCK_MATCH_NOT_EXPLICIT: "الصنف محتاج تأكيدك - Enter",
    BLOCK_CONFLICT: "الصنف متعارض - اختاره",
    BLOCK_CODE_MISSING: "كود الصنف مش معروف - اختاره",
    BLOCK_QUANTITY: "الكمية عليها قلم - أكّدها",
    BLOCK_EXPIRY_MISSING: "الصلاحية مطلوبة - اكتبها",
}

# the order they are shown in: the item first, then what the pen touched
BLOCK_ORDER = (BLOCK_MATCH_MISSING, BLOCK_MATCH_NOT_EXPLICIT, BLOCK_CONFLICT,
               BLOCK_CODE_MISSING, BLOCK_QUANTITY, BLOCK_EXPIRY_MISSING)


def one_reason(blockers) -> str:
    """The single sentence a blocked row shows."""
    for key in BLOCK_ORDER:
        if key in blockers:
            return BLOCK_REASONS_AR[key]
    first = next(iter(blockers), "")
    return BLOCK_LABELS_AR.get(first, "محتاج مراجعة")


MODE_LABELS_AR = {
    MODE_CODE: "كود الصنف + الكمية + الصلاحية",
}


def fields_for(path: str, mode: str = MODE_CODE) -> tuple:
    """The fields the program types for this path.

    An existing item is always code, quantity, expiry: there is no second live
    path, whatever mode a caller passes.
    """
    if path == ENTRY_EXISTING:
        return EXISTING_CODE_FIELDS
    return NEW_ITEM_FIELDS


def is_computed(path: str, field: str) -> bool:
    """True when Pharma Fly fills this field itself, so nothing is typed."""
    return path == ENTRY_EXISTING and field in PHARMAFLY_COMPUTES


# --- the two money cells ---------------------------------------------------
# Settled by him on 14 December: both the discount (خصم اساسى) and the tax are
# set on the item card with F3, so they arrive on the line from the item record.
# That overrides the 8 December note that said he types them per line.
# So the discount and the tax are READ-ONLY:
#   agrees  -> leave it alone
#   differs -> the batch stops; the row is his to fix, not ours to correct
#   empty   -> also stops: nothing is typed into those two cells, ever
# The bonus is the one row value that is ours to type. It follows the same cell
# rule as the others, so it can never overwrite a value that is already there.
MONEY_TYPE = "type"
MONEY_KEEP = "keep"
MONEY_BLOCK = "block"

# the cells in question, per line
MONEY_CELL_FIELDS = ("discount_primary", "tax")

# the two that come from the item card and are never typed, and the one that is
READ_ONLY_CELLS = ("discount_primary", "tax")
TYPED_CELLS = ("bonus",)
LINE_CELLS = READ_ONLY_CELLS + TYPED_CELLS

# money is printed to two decimals: a cent of rounding is not a disagreement
MONEY_TOLERANCE = 0.011

MONEY_LABELS_AR = {
    "discount_primary": "الخصم",
    "tax": "الضريبة",
    "bonus": "البونص",
}


def _as_number(value):
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None


def money_cell_action(printed, shown, *, allow_type: bool = False,
                      tolerance: float = MONEY_TOLERANCE) -> str:
    """What to do with one money cell: keep it, type it, or stop.

    `allow_type` is off everywhere today: the discount comes from the item card
    and the tax is still unconfirmed, so an empty cell stops the row instead of
    being filled from the paper.
    """
    printed_n = _as_number(printed)
    shown_n = _as_number(shown)
    if printed_n is None:
        return MONEY_KEEP             # the paper does not print it: nothing to do
    if shown_n is None:
        return MONEY_TYPE if allow_type else MONEY_BLOCK
    if abs(printed_n - shown_n) <= tolerance:
        return MONEY_KEEP
    return MONEY_BLOCK


def plan_cells(printed: dict, shown: dict):
    """Decide every per-line cell: the two from the item card, and the bonus.

    Returns (values_to_type, problems). Only the bonus is ever typed; the other
    two are compared and left alone.
    """
    to_type = {}
    problems = []
    for field in LINE_CELLS:
        value = (printed or {}).get(field)
        current = (shown or {}).get(field)
        if field in TYPED_CELLS and _as_number(value) is None:
            # no bonus on this line: nothing to type and nothing to compare
            continue
        action = money_cell_action(value, current,
                                   allow_type=field in TYPED_CELLS)
        if action == MONEY_TYPE:
            to_type[field] = value
        elif action == MONEY_BLOCK:
            label = MONEY_LABELS_AR.get(field, field)
            if _as_number(value) is None:
                message = f"{label}: القيمة غير مقروءة من الورقة - لا تُكتب"
            elif _as_number(current) is None:
                message = (f"{label}: الخانة فارغة - لن تُكتب قيمة من الورقة "
                           "بدون تأكيد أنها خانة تُكتب")
            else:
                message = (f"{label}: الشاشة تعرض {current} والورقة {value} - "
                           "لن يُكتب فوق قيمة موجودة")
            problems.append({"field": field, "action": action,
                             "printed": value, "shown": current,
                             "message_ar": message})
    return to_type, problems


def plan_money_cells(printed: dict, shown: dict, *, allow_type: bool = False):
    """Decide both money cells for one line.

    `printed` is what the paper says, `shown` is what the row shows now (None
    where the cell is empty or could not be read).

    Returns (values_to_type, problems). A problem means the batch must stop at
    this line: it carries the field, both numbers and an Arabic message.
    """
    to_type = {}
    problems = []
    for field in MONEY_CELL_FIELDS:
        value = (printed or {}).get(field)
        current = (shown or {}).get(field)
        action = money_cell_action(value, current, allow_type=allow_type)
        if action == MONEY_TYPE:
            to_type[field] = value
        elif action == MONEY_BLOCK:
            label = MONEY_LABELS_AR.get(field, field)
            if _as_number(value) is None:
                message = f"{label}: القيمة غير مقروءة من الورقة - لا تُكتب"
            elif _as_number(current) is None:
                message = (f"{label}: الخانة فارغة - لن تُكتب قيمة من الورقة "
                           "بدون تأكيد أنها خانة تُكتب")
            else:
                message = (f"{label}: الشاشة تعرض {current} والورقة {value} - "
                           "لن يُكتب فوق قيمة موجودة")
            problems.append({"field": field, "action": action,
                             "printed": value, "shown": current,
                             "message_ar": message})
    return to_type, problems
