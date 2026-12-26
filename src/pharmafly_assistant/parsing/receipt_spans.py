"""Read receipt layouts with explicit printed headings and a counted body.

The headings, footer and recurring cells locate spans. The footer count checks
segmentation; it never supplies missing item rows or quantities.
"""
from __future__ import annotations

import re
from statistics import median

import cv2

from ..matching.attributes import extract
from .normalize import clean_text, normalize_arabic, parse_date
from .table_detect import Column, Row, TableLayout


def _word(token):
    return re.sub(r'[^\w]', '', normalize_arabic(token.text))


def _integer(value):
    return int(value) if re.fullmatch(r'\d{1,3}', value) else None


def locate(tokens, width, height, supplier, rules=()):
    """Return a layout only when headings, row markers and count agree."""
    if supplier not in ('layout_a', 'layout_b'):
        return None, 'not applicable'
    chars = [(t, _word(t)) for t in tokens]
    y_slop = height * .027
    footer_slop = height * .009
    heading_candidates = []
    for name, word in chars:
        if word != 'اسم':
            continue
        nearby = [(t, w) for t, w in chars if abs(t.cy - name.cy) < y_slop]
        product = [t for t, w in nearby if w in ('الصنف', 'الصنفا', 'الصقف')
                   and 0 < name.cx - t.cx < width * .085]
        qty = [t for t, w in nearby if w in ('الكميه', 'الكمبه') and t.cx < name.cx]
        batch = [t for t, w in nearby if w == 'التشغيله' and t.cx < name.cx]
        if len(product) == len(batch) == 1 and qty:
            heading_candidates.append((name, product[0], max(qty, key=lambda t: t.cx), batch[0], nearby))
    if len(heading_candidates) != 1:
        return None, 'item, quantity and batch headings not found uniquely'
    name, name2, qty, batch, near = heading_candidates[0]
    heading_y = max(t.cy for t in (name, name2, qty, batch))
    body_top = heading_y + height * .014
    # A rule can delimit the heading or a summary; distant page rules cannot.
    top_rule = max((y for y in rules if 0 < heading_y - y < height * .06), default=None)
    if top_rule is not None:
        body_top = max(body_top, top_rule)
    counts = []
    for t, w in chars:
        if w not in ('اصناف', 'الاصناف') or t.cy < body_top:
            continue
        on_line = [(u, uword) for u, uword in chars if abs(u.cy - t.cy) < footer_slop]
        if not any(uword == 'عدد' and abs(u.cx-t.cx) < .06 * width for u,uword in on_line):
            continue
        distance = .14 if supplier == 'layout_b' else .30
        numbers = [(u, int(m[1])) for u, _ in on_line
                   if 0 < t.cx-u.cx < distance * width
                   and (m := re.fullmatch(r'\s*[:：]?\s*(\d{1,2})\s*', normalize_arabic(u.text)))]
        if len(numbers) == 1 and numbers[0][1]:
            counts.append((t.cy, numbers[0][1]))
    if len(counts) != 1:
        return None, 'item count footer not found uniquely'
    body_bottom, count = counts[0]
    body_bottom -= height * .014
    lower_rule = max((y for y in rules if body_bottom-height*.028 < y < body_bottom), default=None)
    if lower_rule is not None:
        body_bottom = lower_rule
    body = [t for t in tokens if body_top <= t.cy < body_bottom]
    if not body:
        return None, 'empty table body'
    batch_x = batch.cx
    if supplier == 'layout_a':
        suppliers = [t for t, w in near if w == 'المورد' and qty.cx < t.cx < name2.cx]
        if len(suppliers) != 1 or batch_x >= qty.cx:
            return None, 'supplier span ambiguous'
        supplier_x = suppliers[0].cx
        # Paragraphs in the supplier column have one printed line per item,
        # unlike the batch and product-name columns on this receipt.
        letters = [t for t in body if supplier_x-width*.027 < t.cx < supplier_x+width*.056
                   and sum(c.isalpha() for c in t.text) >= 3]
        groups = []
        for t in sorted(letters, key=lambda t:t.cy):
            if groups and abs(t.cy-median(k.cy for k in groups[-1])) < height*.009:
                groups[-1].append(t)
            else:
                groups.append([t])
        centres = [median(t.cy for t in group) for group in groups]
        qty_band = (qty.cx-width*.031, qty.cx+width*.049)
        specs = [('name', supplier_x+width*.067, width*.965), ('qty', *qty_band),
                 ('batch', batch_x-width*.021, batch_x+width*.021),
                 ('expiry', batch_x-width*.072, batch_x-width*.024)]
    else:
        if batch_x >= qty.cx:
            return None, 'expiry/batch and quantity spans ambiguous'
        expiry_markers = [t for t in body if abs(t.cx-batch_x)<width*.038
                          and re.fullmatch(r'20\d{6}', _word(t)) and parse_date(_word(t))[0]]
        centres = sorted(t.cy for t in expiry_markers)
        # The quantity and its lower bonus use the same x. Only the numeral
        # level with the printed expiry is used as quantity.
        qty_band = (qty.cx-width*.023, qty.cx+width*.023)
        right_name = [t for t,w in near if t.cx>name.cx and t.cx>width*.90]
        if not right_name:
            return None, 'right-hand boundary of name span missing'
        right = (name.cx+min(t.cx for t in right_name))/2
        specs = [('name', qty_band[1]+width*.003, right), ('qty', *qty_band),
                 ('expiry', batch_x-width*.031, batch_x+width*.031)]
        # The lower batch and upper expiry share a physical column. The
        # parser splits this combined column using the printed value format.

    if len(centres) != count or any(b-a < height*.018 for a,b in zip(centres,centres[1:])):
        return None, f'row markers {len(centres)} vs printed count {count}'
    # Build row starts from the leading neutral space or local name line above
    # each marker, not from the marker itself (some names start earlier).
    if supplier == 'layout_a':
        cuts = [max(body_top, y-min(height*.030, (y-centres[i-1])*.54))
                if i else max(body_top,y-height*.024) for i,y in enumerate(centres)]
    else:
        cuts = [max(body_top, y-height*.016) for y in centres]
    ends = cuts[1:] + [body_bottom]
    columns = [Column(key=k,label=k,x0=a,x1=b,order=i,keys=[k])
               for i,(k,a,b) in enumerate(specs)]
    if supplier == 'layout_b':
        columns[-1].keys = ['expiry', 'batch']
    rows = []
    for i, (start,end) in enumerate(zip(cuts,ends)):
        if end <= start:
            return None, 'row spans overlap or are empty'
        owned = [t for t in body if start <= t.cy < end]
        name_words = [t for t in owned if columns[0].x0 <= t.cx < columns[0].x1 and
                      (any(c.isalpha() for c in t.text) or any(c.isdecimal() for c in t.text))
                      and t.height >= height*.003]
        if not any(any(c.isalpha() for c in t.text) for t in name_words):
            return None, 'item span lacks name text'
        readings = [t for t in owned if qty_band[0]<=t.cx<qty_band[1]
                    and abs(t.cy-centres[i])<height*.009 and
                    _integer(normalize_arabic(t.text).strip()) not in (None,0)]
        # Deliberately don't include the bonus or other numeric side columns.
        cell = name_words + (readings if len(readings)==1 else [])
        for col in columns[2:]:
            stack = [t for t in owned if col.x0 <= t.cx < col.x1]
            if supplier == 'layout_b' and col.key == 'expiry':
                # Use the expiry marker and the single lower batch token only.
                expiry = [t for t in stack if t.cy == centres[i] and parse_date(_word(t))[0]]
                batches = [t for t in stack if t.cy > centres[i] + height*.005
                           and re.fullmatch(r'[A-Za-z0-9]{4,12}', clean_text(t.text).rstrip('.'))]
                stack = expiry + (batches if len(batches) == 1 else [])
            elif col.key == 'expiry':
                stack = [t for t in stack if parse_date(normalize_arabic(t.text))[0]]
            elif col.key == 'batch':
                # A partial wrapped batch looks valid on its own. Until the
                # fragments can be verified, don't emit it as a batch value.
                stack = []
            cell.extend(stack)
        anchor = ((centres[i], median(t.height for t in groups[i]))
                  if supplier == 'layout_a' else None)
        rows.append(Row(cell, start, end, line_anchor=anchor))
    return TableLayout(columns=columns,rows=rows,row_source='receipt_spans'), 'ok'


def quantity_from_crop(image, engine, row, col):
    """Read the quantity span independently; keep zero bonus out of the count."""
    x0, x1 = max(0, int(col.x0)), min(image.shape[1], int(col.x1))
    if x1-x0 < 8:
        return None
    page_tokens = [t for t in row.tokens if col.x0 <= t.cx < col.x1]
    if len(page_tokens) != 1:
        return None
    token = page_tokens[0]
    # A single printed line on the stacked receipt, not the bonus beneath
    # it or the underline/marks elsewhere in the item row.
    pad = max(3, .35 * token.height)
    y0 = max(int(row.y0), int(token.bbox[1]-pad))
    y1 = min(image.shape[0], int(row.y1), int(token.bbox[3]+pad))
    if y1-y0 < 8:
        return None
    result = engine.recognize_region(image, (x0,y0,x1,y1), numeric=True)
    values = [_integer(normalize_arabic(t.text)) for t in result.tokens]
    values = [v for v in values if v not in (None,0)]
    return values[0] if len(values)==1 else None


def quantity_from_supplier_line(image, engine, row, col):
    """Read the printed numeral level, independently of an OCR quantity box."""
    read = getattr(engine, 'read_words', None)
    if not read or row.line_anchor is None:
        return None
    anchor, glyph_h = row.line_anchor
    w = col.width
    x0, x1 = int(col.centre)-round(.29*w), int(col.centre)+round(.29*w)
    y0 = int(anchor)-round(.68*glyph_h)
    y1 = int(anchor)+round(.68*glyph_h)
    if not (row.y0 <= y0 < y1 <= row.y1 and 0 <= x0 < x1 <= image.shape[1]):
        return None
    crop = image[y0:y1, x0:x1]
    crop = cv2.copyMakeBorder(crop, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
    values = []
    for factor in (1., 1.25):
        raster = (crop if factor == 1. else cv2.resize(
            crop, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC))
        words = read(raster, psm=7, languages='eng')
        if len(words) != 1:
            return None
        value, conf = words[0]
        val = _integer(value)
        if val in (None, 0) or conf < .85:
            return None
        values.append(val)
    # A separate, high-confidence reading can recover a missed page token,
    # but may not replace a different printed number recognised by that pass.
    page_values = {_integer(normalize_arabic(t.text).strip()) for t in row.tokens
                   if col.x0 <= t.cx < col.x1}
    return values[0] if (values[0] == values[1] and
                         not (page_values - {None, values[0]})) else None


_LATIN_CONTINUATION = re.compile(
    r"^([A-Z])\s+(?=(?:\d|AMP\b|TAB\b|CAP\b|VIAL\b))", re.I)


def join_crop_name(text):
    """Keep OCR line order, joining a visible one-letter Latin wrap."""
    lines = [clean_text(line) for line in text.splitlines()]
    lines = [line for line in lines if any(c.isalnum() for c in line)]
    if not lines:
        return ""
    combined = lines[0]
    for line in lines[1:]:
        wrap = _LATIN_CONTINUATION.match(line)
        if wrap and re.search(r"[A-Z]{5,}$", combined, re.I):
            combined += wrap[1] + " " + line[wrap.end():]
        else:
            combined += " " + line
    return combined


def name_from_crop(image, engine, row, column, first=False, threshold=False):
    """Reread only product ink; don't include the supplier or quantity cell."""
    h, w = image.shape[:2]
    x0, x1 = max(0, int(column.x0)), min(w, int(column.x1))
    # The first stacked English name begins above its first numeric cell.
    y0 = max(0, int(row.y0 - (.0095*h if first else 0)))
    y1 = min(h, int(row.y1))
    if x1-x0 < 8 or y1-y0 < 8:
        return ""
    crop = image[y0:y1,x0:x1]
    if threshold:
        crop = cv2.createCLAHE(clipLimit=2, tileGridSize=(6,4)).apply(crop)
        crop = cv2.threshold(crop,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)[1]
    crop = cv2.copyMakeBorder(crop,12,12,12,12,cv2.BORDER_CONSTANT,value=255)
    try:
        return join_crop_name(engine.recognize(crop).text)
    except Exception:
        return ""


def corroborates_strength(original, crop):
    """Don't replace a read strength with a conflicting one from the crop."""
    a, b = extract(original), extract(crop)
    if a.strength_value is None:
        return b.strength_value != 0
    if b.strength_value is None:
        return False
    return (a.strength_value, a.strength_unit) == (b.strength_value, b.strength_unit)
