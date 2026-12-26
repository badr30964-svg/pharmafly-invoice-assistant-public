"""Shared data model. Everything the pipeline produces is one of these."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

from .entry_paths import (BLOCK_CODE_MISSING, BLOCK_CONFLICT, BLOCK_EXPIRY_MISSING,
                          BLOCK_MATCH_MISSING, BLOCK_MATCH_NOT_EXPLICIT,
                          BLOCK_QUANTITY, ENTRY_BLOCKED, ENTRY_EXISTING,
                          ENTRY_NEW, MODE_CODE, fields_for, is_computed)


@dataclass
class SourceRef:
    """Where a value came from, so a human can check it."""
    page: int = 1
    bbox: Optional[List[float]] = None      # [x0, y0, x1, y1] in image pixels
    engine: str = ""
    confidence: Optional[float] = None
    raw_text: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ExtractedField:
    """A single invoice-level value plus how sure we are."""
    value: Any = None
    confidence: float = 0.0
    source: SourceRef = field(default_factory=SourceRef)
    note: str = ""

    @property
    def missing(self) -> bool:
        return self.value in (None, "", [])


@dataclass
class MatchCandidate:
    item_id: Optional[int] = None
    code: str = ""
    name: str = ""
    score: float = 0.0
    reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class MatchResult:
    item_id: Optional[int] = None
    code: str = ""
    name: str = ""
    score: float = 0.0
    band: str = "low"                       # high | medium | low | none
    method: str = ""                        # barcode | attributes | name | none
    matched_name_field: str = ""            # name_ar | name_en; blank for barcode/no candidate
    reasons: List[str] = field(default_factory=list)
    alternatives: List[MatchCandidate] = field(default_factory=list)
    # a barcode printed on the invoice that is not yet on the matched item:
    # it is attached to that item, it does not create a second item
    barcodes_to_attach: List[str] = field(default_factory=list)
    barcode_conflict: str = ""              # barcode already belongs to another item
    # the barcode typed into the Pharma Fly line: the item's own barcode,
    # which is how Pharma Fly resolves the name by itself
    barcode_to_type: str = ""
    # what to offer when the line has to be entered as a new item
    suggested_item_id: Optional[int] = None
    suggested_code: str = ""
    suggested_name: str = ""
    # a same-brand row that disagrees with the invoice on route, strength or
    # form. Any entry here blocks the line: a different route is a different
    # product on the shelf, whatever the name similarity says.
    conflicts: List[str] = field(default_factory=list)

    @property
    def is_confident(self) -> bool:
        return self.band == "high"

    @property
    def entry_path(self) -> str:
        """The matcher's decision: a confirmed item, or blocked.

        A match never routes a line to "new item". Creating an item in Pharma
        Fly is a deliberate act by a human, not the fallback for a line the
        matcher could not settle.
        """
        if self.band == "high" and not self.conflicts:
            return ENTRY_EXISTING
        return ENTRY_BLOCKED

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        return d


@dataclass
class InvoiceItem:
    line_no: int = 0
    raw_name: str = ""                      # exactly as printed on the invoice
    name_en: Optional[str] = None
    name_ar: Optional[str] = None
    quantity: Optional[float] = None
    units: Optional[float] = None
    unit_price: Optional[float] = None      # purchase / cost price
    sell_price: Optional[float] = None      # public price if the invoice prints it
    discount_primary: Optional[float] = None
    discount_extra: Optional[float] = None
    tax: Optional[float] = None
    bonus: Optional[float] = None
    batch_no: Optional[str] = None
    expiry: Optional[str] = None            # ISO date string, never guessed
    # set when the page itself prints no expiry column: the cell is then not
    # required, and nothing is blocked for a value the paper never carried
    no_expiry_column: bool = False
    barcode: Optional[str] = None
    line_total: Optional[float] = None
    field_confidence: Dict[str, float] = field(default_factory=dict)
    match: Optional[MatchResult] = None
    # existing_item | new_item; empty means "follow the match". A human can
    # override it in the review window, and the override is recorded there.
    entry_path_override: str = ""
    # a human confirmed this line is a supply, which Pharma Fly enters with no
    # expiry. Only a person sets it: a name alone cannot tell a medicine cream
    # from a cosmetic one.
    supply_override: bool = False
    user_edited: bool = False
    notes: List[str] = field(default_factory=list)

    QUANTITY_NOTE_MARKS = ("كمية غير معقولة", "كمية مقروءة من نص مختلط")

    @property
    def quantity_uncertain(self) -> bool:
        """True unless the quantity is a plain, plausible count.

        The photo pipeline still reads wrong quantities (7 for a real 2), so an
        unsure count blocks the line instead of being typed.
        """
        if any(n.startswith(self.QUANTITY_NOTE_MARKS) for n in self.notes):
            return True
        if self.quantity is None:
            return True
        try:
            q = float(self.quantity)
        except (TypeError, ValueError):
            return True
        return not (0 < q < 1000)

    # the two money cells he types himself on every line
    TYPED_MONEY_FIELDS = ("discount_primary", "tax")

    @property
    def money_uncertain(self) -> bool:
        """True when a discount or tax value was not read off the paper.

        He types both into Pharma Fly on every line, so an unread cell must
        block the row. Defaulting it to zero would type a number nobody read.
        """
        for name in self.TYPED_MONEY_FIELDS:
            value = getattr(self, name, None)
            if value is None:
                return True
            try:
                if float(value) < 0:
                    return True
            except (TypeError, ValueError):
                return True
        return False

    @property
    def expiry_required(self) -> bool:
        """True unless a person confirmed this line as a supply.

        A sheet that prints no expiry column at all asks for none: his supplier
        sheets of supplies carry no expiry and are entered without one, and
        blocking every line on a column the paper does not have would stop a
        page he has to enter tonight.
        """
        return not (self.supply_override or self.no_expiry_column)

    @property
    def supply_candidate(self) -> bool:
        """The name reads like a supply, so the review offers the confirmation."""
        from .product_class import supply_candidate
        return supply_candidate(self, self.match)

    @property
    def blockers(self) -> List[str]:
        """Everything that forbids typing or saving this line."""
        out: List[str] = []
        if self.match is None:
            out.append(BLOCK_MATCH_MISSING)
        else:
            if self.match.band != "high":
                out.append(BLOCK_MATCH_NOT_EXPLICIT)
            if self.match.conflicts:
                out.append(BLOCK_CONFLICT)
            if not (self.match.code or "").strip():
                # the code cell takes the catalogue code and nothing else: a name
                # typed there would be an entry path he never asked for
                out.append(BLOCK_CODE_MISSING)
        if self.quantity_uncertain:
            out.append(BLOCK_QUANTITY)
        if not (self.expiry or "").strip() and self.expiry_required:
            # medicines and anything unclassified: the cell is required, and a
            # blank one stops the row instead of being filled with a date we
            # made up
            out.append(BLOCK_EXPIRY_MISSING)
        return out

    @property
    def entry_path(self) -> str:
        """Where this line goes: an existing item, or blocked.

        A new item is never chosen here. Creating an item in Pharma Fly is a
        separate, deliberate act: a human sets `entry_path_override` after
        looking at the line.
        """
        if self.entry_path_override:
            # a human choice settles the match, not the numbers: an unsure
            # quantity or an unread discount/tax still blocks
            if self.quantity_uncertain:
                return ENTRY_BLOCKED
            return self.entry_path_override
        return ENTRY_BLOCKED if self.blockers else ENTRY_EXISTING

    @property
    def is_new_item(self) -> bool:
        return self.entry_path == ENTRY_NEW

    @property
    def entry_mode(self) -> str:
        """For an existing item: type the barcode, or the name as fallback."""
        if self.entry_path != ENTRY_EXISTING:
            return ""
        return MODE_CODE

    @property
    def fields_to_type(self) -> List[str]:
        """Only what a human types; Pharma Fly fills the rest."""
        return list(fields_for(self.entry_path, self.entry_mode))

    @property
    def typed_values(self) -> Dict[str, Any]:
        """The values that will actually be typed for this line."""
        out: Dict[str, Any] = {}
        if self.entry_path == ENTRY_BLOCKED:
            return out
        for name in self.fields_to_type:
            if is_computed(self.entry_path, name):
                continue
            if name == "code":
                # the catalogue code of the item that was matched or picked
                value = (self.match.code if self.match else "") or ""
            elif name == "name":
                value = self.display_name
            else:
                value = getattr(self, name, None)
            if value not in (None, ""):
                out[name] = value
        return out

    @property
    def display_name(self) -> str:
        """The name typed into Pharma Fly: the catalog name when the item is
        known, otherwise what the invoice printed."""
        if self.match is not None and self.match.band == "high" and self.match.name:
            return self.match.name
        return self.raw_name or self.name_en or self.name_ar or ""

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["entry_path"] = self.entry_path
        return d


@dataclass
class Invoice:
    source_path: str = ""
    source_sha256: str = ""
    supplier_name: ExtractedField = field(default_factory=ExtractedField)
    supplier_code: ExtractedField = field(default_factory=ExtractedField)
    invoice_no: ExtractedField = field(default_factory=ExtractedField)
    invoice_date: ExtractedField = field(default_factory=ExtractedField)
    subtotal: ExtractedField = field(default_factory=ExtractedField)
    discount_total: ExtractedField = field(default_factory=ExtractedField)
    tax_total: ExtractedField = field(default_factory=ExtractedField)
    extra_costs: ExtractedField = field(default_factory=ExtractedField)
    grand_total: ExtractedField = field(default_factory=ExtractedField)
    items: List[InvoiceItem] = field(default_factory=list)
    layout: Dict[str, Any] = field(default_factory=dict)   # detected columns etc.
    extraction_meta: Dict[str, Any] = field(default_factory=dict)

    def header_dict(self) -> Dict[str, Any]:
        return {
            "supplier_name": self.supplier_name.value,
            "supplier_code": self.supplier_code.value,
            "invoice_no": self.invoice_no.value,
            "invoice_date": self.invoice_date.value,
            "subtotal": self.subtotal.value,
            "discount_total": self.discount_total.value,
            "tax_total": self.tax_total.value,
            "extra_costs": self.extra_costs.value,
            "grand_total": self.grand_total.value,
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_path": self.source_path,
            "source_sha256": self.source_sha256,
            "supplier_name": asdict(self.supplier_name),
            "supplier_code": asdict(self.supplier_code),
            "invoice_no": asdict(self.invoice_no),
            "invoice_date": asdict(self.invoice_date),
            "subtotal": asdict(self.subtotal),
            "discount_total": asdict(self.discount_total),
            "tax_total": asdict(self.tax_total),
            "extra_costs": asdict(self.extra_costs),
            "grand_total": asdict(self.grand_total),
            "items": [i.to_dict() for i in self.items],
            "layout": self.layout,
            "extraction_meta": self.extraction_meta,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Invoice":
        inv = cls(
            source_path=d.get("source_path", ""),
            source_sha256=d.get("source_sha256", ""),
            layout=d.get("layout", {}),
            extraction_meta=d.get("extraction_meta", {}),
        )
        for f in ("supplier_name", "supplier_code", "invoice_no", "invoice_date",
                  "subtotal", "discount_total", "tax_total", "extra_costs",
                  "grand_total"):
            raw = d.get(f) or {}
            setattr(inv, f, ExtractedField(
                value=raw.get("value"), confidence=raw.get("confidence", 0.0),
                source=SourceRef(**(raw.get("source") or {})),
                note=raw.get("note", "")))
        items = []
        for it in d.get("items", []):
            it = dict(it)
            m = it.pop("match", None)
            obj = InvoiceItem(**{k: v for k, v in it.items()
                                 if k in InvoiceItem.__dataclass_fields__})
            if m:
                alts = [MatchCandidate(**a) for a in m.pop("alternatives", [])]
                obj.match = MatchResult(alternatives=alts, **m)
            items.append(obj)
        inv.items = items
        return inv


@dataclass
class ValidationIssue:
    code: str
    severity: str                 # blocking | warning | info
    message_ar: str
    message_en: str = ""
    scope: str = "invoice"        # invoice | item
    item_line: Optional[int] = None
    field: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ValidationReport:
    issues: List[ValidationIssue] = field(default_factory=list)
    computed_total: Optional[float] = None
    printed_total: Optional[float] = None
    total_difference: Optional[float] = None

    @property
    def blocking(self) -> List[ValidationIssue]:
        return [i for i in self.issues if i.severity == "blocking"]

    @property
    def warnings(self) -> List[ValidationIssue]:
        return [i for i in self.issues if i.severity == "warning"]

    @property
    def can_enter(self) -> bool:
        return not self.blocking

    def to_dict(self) -> Dict[str, Any]:
        return {
            "issues": [i.to_dict() for i in self.issues],
            "computed_total": self.computed_total,
            "printed_total": self.printed_total,
            "total_difference": self.total_difference,
            "blocking": len(self.blocking),
            "warnings": len(self.warnings),
        }


@dataclass
class CatalogItem:
    id: Optional[int] = None
    code: str = ""
    name_en: str = ""
    name_ar: str = ""
    strength: str = ""
    form: str = ""
    pack_size: Optional[int] = None
    units_per_pack: Optional[int] = None
    supplier: str = ""
    sell_price: Optional[float] = None
    cost_price: Optional[float] = None
    qty_on_hand: Optional[float] = None
    tracks_expiry: bool = True
    tax_rate: Optional[float] = None
    active: bool = True
    barcodes: List[str] = field(default_factory=list)

    @property
    def display_name(self) -> str:
        return self.name_en or self.name_ar or self.code
