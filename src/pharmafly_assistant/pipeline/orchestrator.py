"""The pipeline that ties the modules together (module 17 of the brief).

One call = one invoice: preprocess -> OCR -> table -> fields -> match ->
validate -> a JSON job file in Review/ that the UI opens.
Nothing is written to Pharma Fly here; entry is a separate, explicit step.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from ..config import Settings
from ..imaging import preprocess as prep_mod
from ..imaging import regions
from ..matching.matcher import ProductMatcher
from ..models import Invoice, ValidationReport
from ..parsing import (band_ocr, column_reread, field_extract, generic_table, grid_read,
                       line_parser, profile_read, receipt_spans, ruled_receipt,
                       supplier_templates, table_detect)
from ..ports.ocr import OcrEngine, recognize_words
from ..ports.storage import AuditSink, CatalogOpener
from ..validation.rules import validate_invoice
from .timing import Stopwatch

log = logging.getLogger(__name__)

# a layout with fewer mapped columns than this is not worth parsing: the item
# table needs at least name + quantity + price
_MIN_MAPPED_COLUMNS = 3


@dataclass
class JobResult:
    job_id: str
    source: str
    invoice: Invoice
    validation: ValidationReport
    timings_ms: Dict[str, int] = field(default_factory=dict)
    warnings: list = field(default_factory=list)
    review_json: Optional[str] = None

    def summary(self) -> Dict[str, Any]:
        return {
            "job_id": self.job_id,
            "source": Path(self.source).name,
            "header": self.invoice.header_dict(),
            "items": len(self.invoice.items),
            "matched_high": sum(1 for i in self.invoice.items
                                if i.match and i.match.band == "high"),
            "matched_medium": sum(1 for i in self.invoice.items
                                  if i.match and i.match.band == "medium"),
            "unmatched": sum(1 for i in self.invoice.items
                             if not i.match or i.match.band in ("low", "none")),
            "existing_items": sum(1 for i in self.invoice.items
                                  if i.entry_path == "existing_item"),
            "new_items": sum(1 for i in self.invoice.items
                             if i.entry_path == "new_item"),
            "blocking": len(self.validation.blocking),
            "warnings": len(self.validation.warnings),
            "timings_ms": self.timings_ms,
        }


def _job_id(path: Path) -> str:
    return f"{datetime.now():%Y%m%d-%H%M%S}-{path.stem[:24]}"


def _mapped_columns(layout) -> int:
    return sum(1 for c in layout.columns if not c.key.startswith("unknown"))


def _layout_score(layout) -> int:
    """How usable a layout is: mapped columns first, then body rows."""
    return _mapped_columns(layout) * 10 + min(len(layout.rows), 20)


def _looks_like_a_name(text: str) -> bool:
    """Whether a printed line is worth showing as a row at all.

    The fallback reads whatever lines a poor photo gives, and some of them are
    the crumbs of a failed read: "eee ee ee ee ae oe oe", "aspen]", "fe] soap
    prior". A row made of those is work he has to delete, which is worse than a
    line he never saw. A name has at least two whole words, or one whole word on
    its own, and a whole word carries no bracket or symbol the printer never
    put inside a word.
    """
    from ..parsing.profile_read import _ARABIC_WORD, _LATIN_WORD
    words = [w for w in (text or "").split() if any(ch.isalpha() for ch in w)]
    if not words:
        return False
    solid = [w for w in words
             if len(w) >= 3 and len(set(w.lower())) >= 2
             and (_LATIN_WORD.fullmatch(w) or _ARABIC_WORD.fullmatch(w))]
    if not solid:
        return False
    if len(words) == 1:
        return True
    return len(solid) >= 2


def _best_effort(gray, tokens, engine, page_width: float, page_height: float):
    """The page's printed lines as rows, when no layout could be cut from it.

    His rule is that a real photo of an invoice always comes back with the rows
    that can be found, flagged, and he corrects them in review - a poor layout
    gives poor rows, which is a page he can work on, not a page turned away.

    What it will not do is carry a number across. Every older reader that was
    tried here put a printed value in the wrong field somewhere (a discount read
    as a quantity, a line total read as a quantity), so this reader takes the
    names and nothing else: the quantity and the expiry stay empty and flagged,
    which is the one thing that cannot be silently wrong.
    """
    from ..models import InvoiceItem

    # a page printed with rules around its rows is the best case there is: the
    # rules say where each row starts, so this reader gives names and quantities
    # rather than the names-only fallback below
    try:
        traced = ruled_receipt.read(gray, tokens, engine, numeric=False)
        if traced is not None and traced[1]:
            return list(traced[1]), traced[0]
    except Exception as exc:                 # the fallback must never be the failure
        log.warning("ruled read in fallback failed: %s: %s", type(exc).__name__, exc)

    try:
        layout = table_detect.detect(tokens, page_width=page_width,
                                     page_height=page_height)
        if layout is None or not layout.rows:
            return None, None
        name_col = next((c for c in layout.columns if c.key == "name"), None)
        items = []
        dropped = 0
        for i, row in enumerate(layout.rows, 1):
            words = [t.text.strip() for t in sorted(row.tokens, key=lambda t: -t.cx)
                     if (t.text or "").strip()
                     and sum(ch.isalpha() for ch in t.text) >= 2]
            if name_col is not None:
                in_col = [t for t in row.tokens if name_col.x0 <= t.cx < name_col.x1
                          and sum(ch.isalpha() for ch in (t.text or "")) >= 2]
                if in_col:
                    words = [t.text.strip() for t in sorted(in_col, key=lambda t: -t.cx)]
            name = " ".join(words).strip()
            if sum(ch.isalpha() for ch in name) < 3 or not _looks_like_a_name(name):
                dropped += 1
                continue
            item = InvoiceItem(line_no=len(items) + 1, raw_name=name)
            item.notes.append("السطر ده من قراءة تقريبية - الكمية والصلاحية فاضيين")
            items.append(item)
        if not items:
            return None, None
        if dropped:
            # he sees what the reader could not turn into a name, instead of the
            # junk lines it left behind
            items[0].notes.append(f"سطور في الصورة مش مقروءة كأسماء: {dropped}")
        return items, layout
    except Exception as exc:                 # a fallback must never be the failure
        log.warning("best-effort read failed: %s: %s", type(exc).__name__, exc)
        return None, None


def process_file(path: str | Path, settings: Settings, *,
                 engine_factory: Callable[[], OcrEngine],
                 open_catalog: CatalogOpener,
                 audit: AuditSink,
                 catalog_path: Optional[str | Path] = None,
                 orientation: Optional[int] = None,
                 move_to_review: bool = True) -> JobResult:
    """Read one invoice. The adapters come in as arguments; `bootstrap` wires them."""
    path = Path(path)
    settings.ensure_dirs()
    job_id = _job_id(path)
    t = Stopwatch()
    timings: Dict[str, int] = {}
    warnings: list = []

    audit.write("job_start", job_id=job_id, file=str(path))

    # 1. image preparation
    def _prepare(strict: bool):
        return prep_mod.prepare(
            path, strict_orientation=strict,
            auto_orient=settings.ocr.auto_orient, deskew=settings.ocr.deskew,
            denoise=settings.ocr.denoise,
            upscale_target_px=settings.ocr.upscale_target_px,
            orientation_override=orientation)

    try:
        prep = _prepare(settings.ocr.auto_orient)
    except prep_mod.OrientationUncertain as exc:
        if "no rotation carries readable text" in str(exc):
            # nothing readable at any rotation: that is a bad photo, not an
            # ambiguous one, and guessing here would invent a page
            raise
        # The four rotations scored too close together to call. Refusing the page
        # here cost him a readable photo: one supplier's invoice is a landscape
        # shot of a ruled table whose margin flips between runs, and the sentence
        # he got said the photo could not be read. Read it at the rotation the
        # score preferred and let the table gates decide - they are what stops a
        # wrong table, and a genuinely sideways page still ends as "no table
        # found" with the sentence that says so, never as invented lines.
        warnings.append("orientation_undecided")
        audit.write("orientation", job_id=job_id, undecided=str(exc)[:120], retry=True)
        prep = _prepare(False)
    timings["preprocess"] = t.ms
    if prep.orientation_scores:
        audit.write("orientation", job_id=job_id, scores=prep.orientation_scores,
                    chosen=prep.rotation)
    if prep.quality:
        warnings.extend(prep.quality.warnings)
    audit.write("preprocess", job_id=job_id, steps=prep.steps,
                quality=prep.quality.to_dict() if prep.quality else {})

    # 2. OCR
    t = Stopwatch()
    engine = engine_factory()
    ocr = recognize_words(engine, prep.gray)
    timings["ocr"] = t.ms
    if timings["ocr"] > settings.ocr.slow_page_seconds * 1000:
        warnings.append(f"slow_page:{round(timings['ocr'] / 1000, 1)}s")
    audit.write("ocr", job_id=job_id, engine=engine.name,
                tokens=len(ocr.tokens), mean_confidence=round(ocr.mean_confidence, 3))

    # 3. table + fields
    t = Stopwatch()
    # a price list carries its own name at the top of the page. Reading it as an
    # invoice would enter lines that were never bought, so the page is refused
    # before any row is parsed. The title is the only signal used: structure is
    # weaker and would refuse real invoices that omit a column.
    # The title is a hint, not a verdict. His sheet headed "بيان أسعار" prints
    # item names and quantities and is a purchase invoice in his words, so the
    # title is only recorded here; the refusal is decided after the rows are read,
    # and only for a page that carries no quantity at all.
    price_list_title = supplier_templates.document_title(ocr.tokens, float(prep.shape[0]))
    if price_list_title:
        audit.write("price_list_title", job_id=job_id, title=price_list_title)
    # a supplier whose printed layout we hold: the columns come from the
    # profile, which is the only thing that has worked on his paper so far.
    # Tried before the letterhead templates because it needs no letterhead and
    # no heading row - both of which his photos lose.
    profile_layout = None
    profile_items = None
    profile_supplier = ""
    try:
        profiles = profile_read.load_profiles()
        matched = profile_read.match(ocr.tokens, profiles) if profiles else None
        if matched is not None:
            profile_supplier = matched.get("title") or str(matched.get("id"))
            profile_layout, profile_info = profile_read.read(
                ocr.tokens, matched, page_width=float(prep.shape[1]),
                page_height=float(prep.shape[0]))
            audit.write("profile", job_id=job_id, profile_id=matched.get("id"),
                        **{k: v for k, v in profile_info.items()
                           if k not in ("line_cells", "profile")})
            if profile_layout is None or len(profile_layout.rows) < 2:
                # one supplier's photo comes back from the page pass as a handful of
                # giant lines: the table is small, blurred and curled, and one
                # pass over the whole page cannot separate its rows. The band
                # re-read is the stream that works on that page, so the profile
                # gets a second attempt on it before the page is given up.
                band = regions.find_table_band(prep.gray)
                band_result = (band_ocr.reread_band(prep.gray, engine, band)
                               if band else None)
                if band_result is not None and band_result.tokens:
                    merged = band_ocr.merge_band_tokens(ocr, band_result, band)
                    retry_layout, retry_info = profile_read.read(
                        merged.tokens, matched, page_width=float(prep.shape[1]),
                        page_height=float(prep.shape[0]))
                    if retry_layout is not None and len(retry_layout.rows) >= 2:
                        profile_layout, profile_info = retry_layout, retry_info
                        ocr = merged
                        warnings.append("profile_band_reread")
                        audit.write("profile_band", job_id=job_id,
                                    rows=len(retry_layout.rows))
            if profile_layout is not None and len(profile_layout.rows) >= 2:
                warnings.append("profile:" + str(matched.get("id")))
                if len(profile_layout.rows) >= 2:
                    profile_items = profile_read.items(profile_layout,
                                                       gray=prep.gray, engine=engine)
    except Exception as exc:                  # a profile must never lose a page
        log.warning("profile read failed: %s: %s", type(exc).__name__, exc)
        audit.write("profile_failed", job_id=job_id, error=f"{type(exc).__name__}: {exc}")
    generic_items = None
    generic_layout = None
    generic_number = ""
    generic_number_unsettled = []
    generic_supplier = ""
    generic_supplier_seen = []
    if not profile_items:
        # no profile for this page: read it from the page itself. The columns come
        # from the printed rules, the headings and the words' own positions, the
        # roles from what the values look like, and the item boundaries from the
        # printed date. A page this cannot read falls through to the older
        # readers rather than being refused here.
        try:
            generic = generic_table.read(prep.gray, ocr.tokens, engine,
                                         page_width=float(prep.shape[1]),
                                         page_height=float(prep.shape[0]))
            audit.write("generic_table", job_id=job_id,
                        **{k: v for k, v in generic.info.items()
                           if k not in ("bands", "invoice_no_unsettled",
                                        "supplier_unsettled")})
            if generic.layout is not None and generic.layout.rows:
                candidate = profile_read.items(generic.layout, gray=prep.gray,
                                               engine=engine)
                if candidate:
                    generic_items = candidate
                    generic_layout = generic.layout
                    generic_number = str(generic.info.get("invoice_no") or "")
                    generic_number_unsettled = list(
                        generic.info.get("invoice_no_unsettled") or [])
                    generic_supplier = str(generic.info.get("supplier_name") or "")
                    generic_supplier_seen = list(
                        generic.info.get("supplier_unsettled") or [])
                    warnings.append("generic_table")
        except Exception as exc:              # never lose a page to this reader
            log.warning("generic table read failed: %s: %s", type(exc).__name__, exc)
    if profile_items:
        # one printed item per row already: the profile reader grouped the lines
        items = profile_items
        layout = profile_layout
    elif generic_items:
        items = generic_items
        layout = generic_layout
    elif profile_supplier:
        # we know this supplier's layout and still could not cut a table out of
        # this photo: read the page's own lines instead of turning him away
        fallback_items, fallback_layout = _best_effort(
            prep.gray, ocr.tokens, engine, float(prep.shape[1]), float(prep.shape[0]))
        if fallback_items:
            items, layout = fallback_items, fallback_layout
            warnings.append("best_effort_rows")
            audit.write("best_effort", job_id=job_id, reason="profile_no_table",
                        supplier=profile_supplier, rows=len(items))
        else:
            audit.write("refused", job_id=job_id, reason="photo_unclear",
                        supplier=profile_supplier, tokens=len(ocr.tokens))
            raise profile_read.PhotoUnclear()
    else:
        # which supplier printed this page, from its letterhead. An unknown one is
        # refused in Arabic: a page read with the wrong column order is worse than a
        # page not read at all
        # a template is an enhancement, never a gate: an unknown letterhead falls
        # through to the generic reader exactly as before, and the page is refused
        # only if that also comes back with nothing
        supplier = supplier_templates.identify(ocr.tokens, page_height=float(prep.shape[0]))
        healthy_head = None
        if supplier in (None, "layout_c") and any(
                "للصناعات" in token.text and token.cy < prep.shape[0]*.18 for token in ocr.tokens):
            # Some curved photos read the Arabic manufacturer line but miss its
            # logo. Re-read the letterhead and table labels on a bounded top crop.
            healthy_head = recognize_words(engine, prep.gray[:int(prep.shape[0]*.207)])
            if supplier_templates.identify(healthy_head.tokens, float(prep.shape[0])) == "layout_c":
                supplier = "layout_c"
        audit.write("supplier", job_id=job_id, supplier=supplier or "")
        template_layout = None
        if supplier in supplier_templates.TEMPLATES:
            template_layout = supplier_templates.layout_from_template(
                ocr.tokens, supplier, page_width=float(prep.shape[1]),
                page_height=float(prep.shape[0]))
            if template_layout is None:
                warnings.append("template_columns_mismatch:" + supplier)
            else:
                warnings.append("supplier_template:" + supplier)

        span_layout = None
        if supplier in ("layout_a", "layout_b"):
            rules, _ = grid_read.find_rules(prep.gray)
            span_layout, reason = receipt_spans.locate(
                ocr.tokens, prep.shape[1], prep.shape[0], supplier, rules)
            if span_layout is None:
                # the printed spans did not resolve: read the page's own lines
                # rather than refusing it, and let the review screen show what
                # came out. A real photo comes back with rows, flagged.
                fallback_items, fallback_layout = _best_effort(
                    prep.gray, ocr.tokens, engine,
                    float(prep.shape[1]), float(prep.shape[0]))
                if fallback_items:
                    layout = fallback_layout
                    traced = (fallback_layout, fallback_items)
                    warnings.append("best_effort_rows")
                    audit.write("best_effort", job_id=job_id, reason="receipt_spans",
                                detail=reason, rows=len(fallback_items))
                else:
                    audit.write("refused", job_id=job_id, reason="receipt_spans",
                                detail=reason)
                    raise supplier_templates.TableNotFound()
            warnings.append("receipt_spans:" + supplier)
            audit.write("receipt_spans", job_id=job_id, rows=len(span_layout.rows))
        traced = None
        if supplier == "layout_c":
            try:
                traced = ruled_receipt.read(prep.gray, ocr.tokens, engine,
                                            numeric=settings.ocr.cell_level_numeric_ocr)
                if traced is None and healthy_head is not None:
                    cut = prep.shape[0]*.207
                    alt_words = healthy_head.tokens + [t for t in ocr.tokens if t.cy >= cut]
                    traced = ruled_receipt.read(prep.gray, alt_words, engine,
                                                numeric=settings.ocr.cell_level_numeric_ocr,
                                                alternate=True)
            except Exception as exc:
                log.warning("printed rules read failed: %s", type(exc).__name__)
            if traced is None:
                # The printed-rules reader is strict on purpose: it only reports a
                # table whose rules it could trace across the whole width and whose
                # quantity column it could verify twice. On a photo of a curled
                # receipt it can miss that geometry while the table itself is
                # perfectly readable - his Healthy invoice is exactly that case.
                # Falling through is not a loosening: every generic reader below
                # has its own gate (rows anchored on the code column, or three
                # mapped columns), and a page that fails all of them still stops
                # here with the same sentence it did before.
                warnings.append("healthy_rules_missed")
                audit.write("fallback", job_id=job_id, reason="printed_rules_missed",
                            supplier=supplier)
        grid_layout = None
        try:
            if span_layout is None and traced is None:
                grid_layout = grid_read.read_grid(prep.gray, engine)
        except Exception as exc:                      # a grid miss must not lose the page
            log.warning("grid read failed: %s", type(exc).__name__)
        if span_layout is not None:
            layout = span_layout
        elif traced is not None:
            layout, _ = traced
            warnings.append('printed_rules:layout_c')
            audit.write('printed_rules', job_id=job_id, rows=len(layout.rows))
        elif template_layout is not None:
            # the template knows which column means what; the page knows where a row
            # begins. Keep the template's columns and take the rows from the code
            # column when the page shows one.
            code_layout, code_info = table_detect.rows_from_code_column(
                ocr.tokens, page_width=float(prep.shape[1]))
            if code_layout is not None and len(code_layout.rows) >= 3:
                # the template identifies the supplier and nothing else. Its column
                # model slices the wide printed name into fragments; the row's own
                # words give the name whole.
                layout = code_layout
                warnings.append("template_identifies_rows_from_page")
                audit.write("row_anchor", job_id=job_id, **code_info)
            else:
                layout = template_layout
        elif grid_layout is not None and _mapped_columns(grid_layout) >= _MIN_MAPPED_COLUMNS:
            # a ruled table is read cell by cell: on a clean 300 dpi page the page
            # pass read the letterhead and returned nothing from the table at all
            layout = grid_layout
            warnings.append("grid_read")
            audit.write("grid", job_id=job_id, columns=layout.column_keys(),
                        rows=len(layout.rows))
        else:
            # rows come from the page, not from a tolerance: every page he sent
            # prints an item code in its own column, and each printed line inside
            # that column starts a row. Where no such column can be found the rows
            # fall back to y-clustering with a tolerance taken from the page's own
            # line pitch, and the warning says so.
            code_layout, code_info = table_detect.rows_from_code_column(
                ocr.tokens, page_width=float(prep.shape[1]))
            if code_layout is not None:
                layout = code_layout
                warnings.append("rows_from_code_column")
            elif code_info.get("anchor_rejected"):
                # every candidate column implied an implausible name region, so the
                # table's structure could not be established. Falling through to the
                # older reader here turned a seven-line receipt into twenty-four
                # lines with a discount value in the quantity field, which is the
                # silent wrong work this program must never hand him - so the
                # fallback carries the printed names and no numbers at all.
                fallback_items, fallback_layout = _best_effort(
                    prep.gray, ocr.tokens, engine,
                    float(prep.shape[1]), float(prep.shape[0]))
                if fallback_items:
                    layout = fallback_layout
                    traced = (fallback_layout, fallback_items)
                    warnings.append("best_effort_rows")
                    audit.write("best_effort", job_id=job_id, reason="no_table",
                                candidates=len(code_info.get("rejected") or []),
                                rows=len(fallback_items))
                else:
                    audit.write("refused", job_id=job_id, reason="no_table",
                                candidates=len(code_info.get("rejected") or []))
                    raise supplier_templates.TableNotFound()
            else:
                # the page carries no numeric column at all, so the anchor never
                # applied: this is the clean-scan case the older reader still serves
                layout = table_detect.detect(ocr.tokens,
                                            page_width=float(prep.shape[1]),
                                            page_height=float(prep.shape[0]))
                warnings.append("rows_from_line_pitch")
                audit.write("row_anchor", job_id=job_id, fallback=code_info)
        if _mapped_columns(layout) < _MIN_MAPPED_COLUMNS:
            # the item table is a small part of a phone photo: at page scale the
            # short numbers and the Arabic headings never reach the token list.
            # Read the table band on its own and keep the better layout, but only
            # when the band pass finds enough columns to parse: a band that turns
            # zero columns into two and five junk rows is not an improvement.
            band = regions.find_table_band(prep.gray)
            band_result = (band_ocr.reread_band(prep.gray, engine, band)
                           if band else None)
            if band_result is not None and band_result.tokens:
                merged = band_ocr.merge_band_tokens(ocr, band_result, band)
                band_layout = table_detect.detect(
                    merged.tokens, page_width=float(prep.shape[1]),
                    page_height=float(prep.shape[0]))
                better = (_mapped_columns(band_layout) >= _MIN_MAPPED_COLUMNS
                          and _layout_score(band_layout) > _layout_score(layout))
                if better:
                    ocr, layout = merged, band_layout
                    warnings.append("table_band_reread")
                audit.write("ocr_band", job_id=job_id, band=list(band or ()),
                            tokens=len(band_result.tokens), accepted=bool(better),
                            mapped=_mapped_columns(band_layout))
        if not layout.columns or not any(c.keys for c in layout.columns):
            # a sideways or soft-focus capture can lose the whole table on the
            # first pass; try once more, larger and sharper, before giving up
            heavy = prep_mod.prepare(
                path, auto_orient=settings.ocr.auto_orient, deskew=settings.ocr.deskew,
                upscale_target_px=max(3600, settings.ocr.upscale_target_px),
                sharpen=True, orientation_override=orientation)
            heavy_ocr = recognize_words(engine, heavy.gray)
            heavy_layout = table_detect.detect(heavy_ocr.tokens,
                                              page_width=float(heavy.shape[1]),
                                              page_height=float(heavy.shape[0]))
            if heavy_layout.columns:
                prep, ocr, layout = heavy, heavy_ocr, heavy_layout
                warnings.append("second_pass_heavy")
                audit.write("ocr_retry", job_id=job_id, steps=heavy.steps,
                            tokens=len(ocr.tokens))
        try:
            if span_layout is None and traced is None:
                column_reread.reread_numeric_columns(layout, prep.gray, engine)
        except Exception as exc:            # a failed re-read must not lose the page
            log.warning("numeric column re-read failed: %s", type(exc).__name__)
        if traced is not None:
            _, items = traced
        elif layout is grid_layout:
            items = grid_read.items_from_grid(
                layout, image=prep.gray, engine=engine,
                numeric_refine=settings.ocr.cell_level_numeric_ocr)
        else:
            items = line_parser.parse_items(
                layout, image=prep.gray, engine=engine,
                numeric_refine=settings.ocr.cell_level_numeric_ocr)
        # a name printed over two lines is one item, not two: fold the fragment back.
        # Not on a page whose rows came from the code column: there one row is one
        # printed item line already, so folding would merge every quantity-less row
        # into its neighbour and the page would come out as a single item.
        if span_layout is not None:
            if len(items) != len(layout.rows):
                raise supplier_templates.TableNotFound()
            qty_col = next(col for col in layout.columns if col.key == "qty")
            name_col = next(col for col in layout.columns if col.key == "name")
            for i, (item, row) in enumerate(zip(items, layout.rows)):
                name = receipt_spans.name_from_crop(prep.gray, engine, row, name_col,
                                                   first=supplier == "layout_b" and i == 0,
                                                   threshold=supplier == "layout_a")
                if (sum(c.isalpha() for c in name) >= 3
                        and receipt_spans.corroborates_strength(item.raw_name, name)):
                    item.raw_name = name
                    item.field_confidence.pop("raw_name", None)
                if item.quantity is not None:
                    check = receipt_spans.quantity_from_crop(prep.gray, engine, row, qty_col)
                    if check != item.quantity:
                        item.quantity = None
                        item.field_confidence.pop("quantity", None)
                        item.notes.append("كمية غير مؤكدة في عمود الكمية - لم تُسجَّل")
                if supplier == "layout_a" and item.quantity is None:
                    item.quantity = receipt_spans.quantity_from_supplier_line(
                        prep.gray, engine, row, qty_col)
                    if item.quantity is not None and item.notes and item.notes[-1] == (
                            "كمية غير مؤكدة في عمود الكمية - لم تُسجَّل"):
                        item.notes.pop()
        elif traced is None:
            items = line_parser.join_wrapped_names(items)
        if not items:
            # the older readers found nothing: read the page's own lines before
            # saying so, because a real photo comes back with rows
            fallback_items, fallback_layout = _best_effort(
                prep.gray, ocr.tokens, engine, float(prep.shape[1]), float(prep.shape[0]))
            if fallback_items:
                items, layout = fallback_items, fallback_layout
                warnings.append("best_effort_rows")
                audit.write("best_effort", job_id=job_id, reason="no_table",
                            supplier=supplier or "", rows=len(items))
            else:
                # Two different failures, two different sentences for him. If the
                # page named a supplier we know and that supplier's columns did not
                # fit, the supplier sentence is right. Otherwise the table itself
                # could not be found, and telling him we do not know the supplier
                # would be false.
                if supplier in supplier_templates.TEMPLATES and template_layout is None:
                    raise supplier_templates.SupplierUnknown()
                raise supplier_templates.TableNotFound()

    # A page headed as a price list that prints no quantity anywhere is the only
    # one refused for its title: with quantities it is a statement he enters.
    if price_list_title and not any(it.quantity is not None for it in items):
        # his word: any invoice is attempted and he corrects it. A sheet headed as
        # a price list with no quantity read is flagged, not refused.
        warnings.append("price_list_title")
        audit.write("price_list_title_rows", job_id=job_id, title=price_list_title,
                    rows=len(items))

    # A page that prints no expiry column asks for none: the cell is not required
    # and the row is not blocked for a value the paper never carried. A page that
    # does print the column keeps the block when its value cannot be read.
    _cols = getattr(layout, "columns", None) or []
    if _cols and not any(getattr(c, "key", "") == "expiry" for c in _cols):
        for it in items:
            it.no_expiry_column = True
            it.notes.append("الورقة مش مطبوعة فيها صلاحية - السطر بيتسجّل من غيرها")
        warnings.append("no_expiry_column")
        audit.write("no_expiry_column", job_id=job_id, rows=len(items))
    header = field_extract.extract_header(ocr.tokens, layout)
    if generic_number and not profile_supplier:
        from ..models import ExtractedField
        header["invoice_no"] = ExtractedField(
            value=generic_number, confidence=0.8,
            note="found by shape and by the label it sits beside")
    elif generic_number_unsettled and not profile_supplier:
        # the number was found and read several ways that disagree. A wrong
        # invoice number is worse than an empty one, so the field stays empty and
        # the readings go with it for him to type the number himself.
        from ..models import ExtractedField
        header["invoice_no"] = ExtractedField(
            value="", confidence=0.0,
            note="read as " + " / ".join(generic_number_unsettled[:3]))
    if generic_layout is not None and not profile_supplier:
        # the supplier, from the page itself: the letterhead where it reads, else
        # the word by the label for it. A name the reader is not sure of is left
        # empty with what it saw, never filled with a guess.
        from ..models import ExtractedField
        if generic_supplier:
            header["supplier_name"] = ExtractedField(
                value=generic_supplier, confidence=0.6,
                note="read from the page's own letterhead or supplier label")
        elif generic_supplier_seen:
            header["supplier_name"] = ExtractedField(
                value="", confidence=0.0,
                note="read as " + " / ".join(generic_supplier_seen[:2]))
    if profile_supplier and matched is not None:
        number = profile_read.invoice_number(prep.gray, matched, engine,
                                             float(prep.shape[1]), float(prep.shape[0]))
        note = "read from the box the layout profile declares"
        # The words for the invoice number decide, profile or no profile. His
        # sheet prints a form number in a box the profile declares and the real
        # document number beside رقم الفاتورة, so a profile that points at the box
        # put the form number in the field on the shipped build.
        labelled, _seen = generic_table.invoice_number(
            ocr.tokens, float(prep.shape[1]), float(prep.shape[0]),
            gray=prep.gray, engine=engine)
        if labelled:
            number, note = labelled, "read from beside the invoice-number words"
        if number:
            from ..models import ExtractedField
            header["invoice_no"] = ExtractedField(
                value=number, confidence=0.9, note=note)
        # the supplier is the one whose layout matched, not whatever the OCR
        # made of a logo it could not read. The page's own letterhead is not
        # needed to name a supplier we have already identified by its layout.
        from ..models import ExtractedField
        header["supplier_name"] = ExtractedField(
            value=profile_supplier, confidence=0.9,
            note="named by the layout profile, not by the letterhead")
    timings["parse"] = t.ms

    inv = Invoice(source_path=str(path), layout=layout.to_dict(),
                  extraction_meta={
                      "engine": engine.name,
                      "mean_confidence": round(ocr.mean_confidence, 3),
                      "preprocess_steps": prep.steps,
                      "rotation": prep.rotation, "skew": round(prep.skew, 2),
                      "quality": prep.quality.to_dict() if prep.quality else {},
                  })
    for key, field in header.items():
        if hasattr(inv, key):
            setattr(inv, key, field)
    inv.items = items
    audit.write("parse", job_id=job_id, items=len(items),
                columns=[c.key for c in layout.columns])

    # 4. matching
    t = Stopwatch()
    cat_path = Path(catalog_path) if catalog_path else settings.catalog_db
    if cat_path.exists():
        with open_catalog(cat_path) as store:
            # twenty rows against 36,772 items is a scan where an index belongs:
            # each row is scored against the catalog's own full-text candidates
            # instead of the whole table
            if hasattr(store, "ensure_name_index"):
                store.ensure_name_index()
            supplier = inv.supplier_name.value or ""
            fallback = None
            for item in inv.items:
                cands = (store.candidates(item.raw_name)
                         if hasattr(store, "candidates") else store.all_items())
                if len(cands) < 5:
                    if fallback is None:
                        fallback = store.all_items()
                    cands = fallback
                matcher = ProductMatcher(cands, settings.matching)
                item.match = matcher.match(item.raw_name, item.barcode, supplier)
    else:
        warnings.append("catalog_missing")
    timings["match"] = t.ms

    # 5. validation
    t = Stopwatch()
    report = validate_invoice(inv, settings.validation)
    timings["validate"] = t.ms

    result = JobResult(job_id=job_id, source=str(path), invoice=inv,
                       validation=report, timings_ms=timings, warnings=warnings)

    # 6. persist the review state
    review_dir = settings.review
    review_dir.mkdir(parents=True, exist_ok=True)
    out = review_dir / f"{job_id}.json"
    payload = {
        "job_id": job_id,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "source_path": str(path),
        "invoice": inv.to_dict(),
        "validation": report.to_dict(),
        "timings_ms": timings,
        "warnings": warnings,
        "status": "pending_review",
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    result.review_json = str(out)
    audit.write("job_ready_for_review", job_id=job_id, json=str(out),
                blocking=len(report.blocking), warnings=len(report.warnings))
    return result
