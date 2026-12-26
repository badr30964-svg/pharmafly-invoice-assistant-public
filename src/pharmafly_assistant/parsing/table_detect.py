"""Table structure detection that does not assume a fixed supplier template.

The four steps, in order:

1. **Rows** - cluster OCR words by vertical overlap. A word joins the row it
   overlaps, which survives skew and uneven line spacing.
2. **Header band** - the printed headings are often stacked over two to five
   lines on these invoices (Ibn Sina prints "سعر" above "الصيدلي"). The header
   is the band of consecutive rows that names the most *different* columns,
   which is what separates the real heading from the letterhead: the letterhead
   repeats one or two words, the heading names ten or more.
3. **Columns** - heading words are clustered by horizontal overlap into one
   column each, then each column centre is pulled onto the actual values below
   it (the values are the authority on where the column really sits).
4. **Assignment** - every word of a data row goes to the column whose centre is
   nearest its own, so a word can never jump two columns away.

Nothing here depends on a supplier name or a fixed column order.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median
import re
from typing import Dict, List, Optional, Sequence, Tuple

from ..ports.ocr import OcrToken
from .headers import COLUMN_SYNONYMS, FOOTER_MARKERS
from .normalize import arabic_ratio, clean_text, normalize_arabic


@dataclass
class Row:
    tokens: List[OcrToken]
    y0: float
    y1: float
    line_anchor: Optional[Tuple[float, float]] = None  # (baseline centre, glyph height)

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2.0

    @property
    def height(self) -> float:
        return max(1.0, self.y1 - self.y0)

    def text(self) -> str:
        return " ".join(t.text for t in sorted(self.tokens, key=lambda t: t.cx))


@dataclass
class Column:
    key: str
    label: str
    x0: float
    x1: float
    order: int = 0
    cx: float = 0.0
    keys: List[str] = field(default_factory=list)
    tokens: List[OcrToken] = field(default_factory=list)

    @property
    def centre(self) -> float:
        return self.cx if self.cx else (self.x0 + self.x1) / 2.0

    @property
    def width(self) -> float:
        return self.x1 - self.x0


@dataclass
class TableLayout:
    columns: List[Column] = field(default_factory=list)
    rows: List[Row] = field(default_factory=list)
    header_rows: List[Row] = field(default_factory=list)
    direction: str = "rtl"
    unmapped_labels: List[str] = field(default_factory=list)
    # where the rows came from: "code_column" when each row is one printed item
    # line anchored on the page's own code column
    row_source: str = ""

    @property
    def header_row(self) -> Optional[Row]:
        """First printed heading row; everything above it is invoice header."""
        return self.header_rows[0] if self.header_rows else None

    def column_for_x(self, x: float) -> Optional[Column]:
        if not self.columns:
            return None
        return min(self.columns, key=lambda c: abs(c.centre - x))

    def cells_for(self, row: Row) -> Dict[str, List[OcrToken]]:
        cells: Dict[str, List[OcrToken]] = {}
        for tok in row.tokens:
            col = self.column_for_x(tok.cx)
            if col is None:
                continue
            for key in (col.keys or [col.key]):
                cells.setdefault(key, []).append(tok)
        return cells

    def keys_of(self, key: str) -> List[str]:
        for col in self.columns:
            if key == col.key or key in col.keys:
                return list(col.keys or [col.key])
        return [key]

    def column_keys(self) -> List[str]:
        return [c.key for c in self.columns]

    def to_dict(self) -> Dict[str, object]:
        return {
            "direction": self.direction,
            "columns": [{"key": c.key, "label": c.label,
                         "x0": round(c.x0, 1), "x1": round(c.x1, 1),
                         "centre": round(c.centre, 1)}
                        for c in self.columns],
            "row_count": len(self.rows),
            "header_rows": len(self.header_rows),
            "unmapped_labels": self.unmapped_labels,
        }


def cluster_rows(tokens: Sequence[OcrToken], tolerance: float = 0.55) -> List[Row]:
    """Group words into visual rows by line centre.

    Distance between centres, not interval overlap: overlap chains every row
    of a dense table into one giant "row" once the group grows tall, which is
    exactly what a table header does. Centre distance keeps rows separate.
    """
    if not tokens:
        return []
    heights = sorted(t.height for t in tokens)
    line_h = heights[len(heights) // 2] or 20.0
    ordered = sorted(tokens, key=lambda t: t.cy)
    groups: List[List[OcrToken]] = []
    for tok in ordered:
        if groups:
            grp = groups[-1]
            cy = sum(t.cy for t in grp) / len(grp)
            tol = max(line_h * tolerance, 0.35 * min(t.height for t in grp))
            if abs(tok.cy - cy) <= tol:
                grp.append(tok)
                continue
        groups.append([tok])
    rows = []
    for grp in groups:
        grp.sort(key=lambda t: t.cx)
        rows.append(Row(tokens=grp, y0=min(t.bbox[1] for t in grp),
                        y1=max(t.bbox[3] for t in grp)))
    rows.sort(key=lambda r: r.cy)
    return rows


def _synonyms_normalised() -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    for key, labels in COLUMN_SYNONYMS.items():
        for lab in labels:
            norm = normalize_arabic(lab).strip()
            if norm:
                out.append((key, norm))
    return out


_SYNONYMS = _synonyms_normalised()
# Longest first so "اجمالي الكمية" wins over "اجمالي".
_SYNONYMS.sort(key=lambda kv: len(kv[1]), reverse=True)


def _label_key(text: str, exact: bool = False) -> Optional[str]:
    """Canonical column key for a printed heading, or None.

    Strict on purpose: an exact match, or a synonym that starts the heading
    ("سعر" for "سعر الصيدلي"). Loose containment matched the letterhead and
    the footer totals on real photos, so it is gone.
    """
    norm = normalize_arabic(clean_text(text)).strip()
    if not norm or len(norm) < 2:
        return None
    for key, syn in _SYNONYMS:
        if norm == syn:
            return key
    if exact:
        return None
    for key, syn in _SYNONYMS:
        if len(syn) >= 3 and norm.startswith(syn):
            return key
    return None


def find_header_band(rows: Sequence[Row], page_height: float,
                     min_distinct: int = 4,
                     max_scan_ratio: float = 0.75) -> List[Row]:
    """The band of consecutive rows that names the most different columns."""
    limit = page_height * max_scan_ratio if page_height else float("inf")
    hits: List[Tuple[int, List[str]]] = []
    for idx, row in enumerate(rows):
        if row.cy > limit:
            continue
        keys = [k for k in (_label_key(t.text) for t in row.tokens) if k]
        if keys:
            hits.append((idx, keys))
    if not hits:
        return []
    clusters: List[List[Tuple[int, List[str]]]] = [[hits[0]]]
    for item in hits[1:]:
        if item[0] - clusters[-1][-1][0] <= 2:
            clusters[-1].append(item)
        else:
            clusters.append([item])

    def score(cluster: List[Tuple[int, List[str]]]) -> Tuple[int, int]:
        distinct = len({k for _, keys in cluster for k in keys})
        total = sum(len(keys) for _, keys in cluster)
        return distinct, total

    best = max(clusters, key=score)
    if score(best)[0] < min_distinct:
        return []
    return list(rows[best[0][0]:best[-1][0] + 1])


def _x_overlap(a: OcrToken, b: OcrToken) -> float:
    top = min(a.bbox[2], b.bbox[2]) - max(a.bbox[0], b.bbox[0])
    if top <= 0:
        return 0.0
    return top / max(1.0, min(a.bbox[2] - a.bbox[0], b.bbox[2] - b.bbox[0]))


def body_peaks(body: Sequence[Row], page_width: float,
               gap_ratio: float = 0.022,
               min_support: Optional[int] = None) -> List[Tuple[float, int, float, float]]:
    """Where the printed values actually sit, from their x positions.

    Returns (centre, support, x0, x1) per peak. The box matters as much as the
    centre: a heading is matched to the column whose printed values it covers,
    which is what tells the pharmacist-price column apart from the batch
    column even though their headings sit at similar distances.
    """
    toks = [t for r in body for t in r.tokens]
    if not toks:
        return []
    if min_support is None:
        min_support = 1 if len(toks) < 15 else 2
    ordered = sorted(toks, key=lambda t: t.cx)
    gap = max(page_width * gap_ratio, 8.0)
    groups: List[List[OcrToken]] = [[ordered[0]]]
    for tok in ordered[1:]:
        if tok.cx - groups[-1][-1].cx <= gap:
            groups[-1].append(tok)
        else:
            groups.append([tok])
    peaks = []
    for grp in groups:
        if len(grp) < min_support:
            continue
        peaks.append((median([t.cx for t in grp]), len(grp),
                      min(t.bbox[0] for t in grp), max(t.bbox[2] for t in grp)))
    return peaks


def heading_candidates(band: Sequence[Row]) -> List[Tuple[str, float, float, float, bool]]:
    """Every printed heading, as a single word or as two words forming one.

    Two words make one heading whether they are printed side by side
    ("اجمالي الكمية") or stacked on two lines ("الصنف المورد", "سعر الصيدلي").
    A joined pair is matched only on an exact synonym: a prefix match on two
    joined words invented headings out of neighbouring columns.
    Returns (text, x0, x1, cx, is_pair).
    """
    pairs: List[Tuple[str, float, float, float, bool]] = []
    singles: List[Tuple[str, float, float, float, bool]] = []
    rows = list(band)
    for row in rows:
        toks = sorted(row.tokens, key=lambda t: t.cx)
        for a, b in zip(toks, toks[1:]):
            gap = b.bbox[0] - a.bbox[2]
            if gap > 1.5 * max(a.height, b.height):
                continue
            for text in (f"{a.text} {b.text}", f"{b.text} {a.text}"):
                clean = clean_text(text)
                if _label_key(clean, exact=True):
                    pairs.append((clean, min(a.bbox[0], b.bbox[0]),
                                  max(a.bbox[2], b.bbox[2]),
                                  (a.bbox[0] + b.bbox[2]) / 2.0, True))
                    break
    for i, row in enumerate(rows):
        for other in rows[i + 1:i + 3]:
            if abs(other.cy - row.cy) > 3.0 * max(row.height, other.height):
                continue
            for a in row.tokens:
                for b in other.tokens:
                    if _x_overlap(a, b) < 0.5:
                        continue
                    for text in (f"{a.text} {b.text}", f"{b.text} {a.text}"):
                        clean = clean_text(text)
                        if _label_key(clean, exact=True):
                            pairs.append((clean, min(a.bbox[0], b.bbox[0]),
                                          max(a.bbox[2], b.bbox[2]),
                                          (a.bbox[0] + b.bbox[2]) / 2.0, True))
                            break
    for row in rows:
        for tok in row.tokens:
            text = clean_text(tok.text)
            if text:
                singles.append((text, tok.bbox[0], tok.bbox[2], tok.cx, False))
    return pairs + singles


def label_peaks(peaks: Sequence[Tuple[float, int, float, float]],
                band: Sequence[Row], page_width: float) -> List[List[str]]:
    """Give every value peak the heading printed above it.

    Matching is on the *box overlap* between a heading and the values printed
    under it: a long Arabic heading is printed wide and its centre drifts off
    its own values, but its box still covers them. Two-word headings are
    matched first, and a single word that sits inside a two-word heading of the
    same column is dropped, so "الصنف" inside "الصنف المورد" cannot also claim
    the item-name column. Two headings can land on one column when the printer
    puts them closer together than OCR can resolve; both keys are kept and the
    parser separates the values by content.
    """
    centres = [cx for cx, _, _, _ in peaks]
    if len(centres) > 1:
        gaps = [b - a for a, b in zip(centres, centres[1:]) if b - a > 1]
        pitch = median(gaps) if gaps else page_width / 12.0
    else:
        pitch = page_width / 12.0

    keys: List[List[str]] = [[] for _ in peaks]
    pair_boxes: List[List[Tuple[float, float, str]]] = [[] for _ in peaks]

    def best_slot(hx0: float, hx1: float, hcx: float):
        best_i, best_rank = None, None
        for i in range(len(peaks)):
            _, _, px0, px1 = peaks[i]
            ov = max(0.0, min(hx1, px1) - max(hx0, px0))
            if ov > 0:
                rank = (0, -ov)
            else:
                d = min(abs(hcx - px0), abs(hcx - px1), abs(centres[i] - hcx))
                if d > pitch * 0.35:
                    continue
                rank = (1, d)
            if best_rank is None or rank < best_rank:
                best_i, best_rank = i, rank
        return best_rank, best_i

    candidates = heading_candidates(band)
    pair_cands = [(t, x0, x1, cx) for t, x0, x1, cx, is_pair in candidates if is_pair]
    single_cands = [(t, x0, x1, cx) for t, x0, x1, cx, is_pair in candidates if not is_pair]

    # 1. two-word headings first: they are the least ambiguous
    for text, hx0, hx1, hcx in pair_cands:
        key = _label_key(text)
        if not key or key in {k for ks in keys for k in ks}:
            continue
        rank, i = best_slot(hx0, hx1, hcx)
        if i is None:
            continue
        keys[i].append(key)
        pair_boxes[i].append((hx0, hx1, key))

    # 2. single words, unless one already sits inside a two-word heading of
    #    the same column ("الصنف" inside "الصنف المورد")
    claimed = {k for ks in keys for k in ks}
    chosen: Dict[str, Tuple[Tuple[int, float], int]] = {}
    for text, hx0, hx1, hcx in single_cands:
        key = _label_key(text)
        if not key or key in claimed:
            continue
        rank, i = best_slot(hx0, hx1, hcx)
        if i is None:
            continue
        if any(hx0 >= px0 - 4 and hx1 <= px1 + 4 and pk != key
               for px0, px1, pk in pair_boxes[i]):
            continue
        if key not in chosen or rank < chosen[key][0]:
            chosen[key] = (rank, i)
    for key, (rank, i) in chosen.items():
        if key not in keys[i]:
            keys[i].append(key)
    return keys


def detect(tokens: Sequence[OcrToken], page_width: float,
           page_height: float = 0.0, min_header_hits: int = 3) -> TableLayout:
    rows = cluster_rows(tokens)
    if not page_height:
        page_height = max((t.bbox[3] for t in tokens), default=0.0)
    layout = TableLayout(rows=rows)
    band = find_header_band(rows, page_height, min_distinct=min_header_hits)
    if not band:
        # sparse or badly rotated pages name fewer columns; try again lower
        band = find_header_band(rows, page_height, min_distinct=2)
    if not band:
        band = find_header_band(rows, page_height, min_distinct=1)
    if not band:
        return layout
    layout.header_rows = band
    band_end = max(r.y1 for r in band)
    body = [r for r in rows if r.y0 >= band_end - 1]
    peaks = body_peaks(body, page_width)
    if not peaks:
        return layout
    keys = label_peaks(peaks, band, page_width)
    columns: List[Column] = []
    for i, (cx, support, px0, px1) in enumerate(peaks):
        ks = keys[i]
        columns.append(Column(key=ks[0] if ks else f"unknown{i}",
                              label=" / ".join(ks) if ks else "",
                              x0=cx, x1=cx, cx=cx, keys=ks))
    columns.sort(key=lambda c: c.centre)
    for i, col in enumerate(columns):
        col.order = i
        left = 0.0 if i == 0 else (columns[i - 1].centre + col.centre) / 2.0
        right = (page_width if i == len(columns) - 1
                 else (col.centre + columns[i + 1].centre) / 2.0)
        col.x0, col.x1 = left, right
    seen: Dict[str, int] = {}
    for col in columns:
        if col.key in seen:
            seen[col.key] += 1
            col.key = f"{col.key}#{seen[col.key]}"
        else:
            seen[col.key] = 1
    layout.columns = columns
    layout.unmapped_labels = [c.key for c in columns if c.key.startswith("unknown")]
    if columns:
        right = max(columns, key=lambda c: c.centre)
        layout.direction = "rtl" if arabic_ratio(right.label) > 0.35 else "ltr"
    layout.rows = body
    return layout


# a printed line identifier: an item code, a batch number or a serial. The
# receipt from one supplier prints a batch on every line (010725, 7M5N,
# 4532A0125) and no product code at all, and for anchoring a row that is just as
# good: what matters is one distinct value per printed line.
CODE_TOKEN = re.compile(r"^[0-9][0-9A-Za-z.\-/]{2,11}$")


def _numeric_clusters(tokens: Sequence[OcrToken], page_width: float,
                      gap_ratio: float = 0.010) -> List[List[OcrToken]]:
    """Groups of numeric words that sit at the same x, one per printed line."""
    numeric = [t for t in tokens
               if CODE_TOKEN.match((t.text or "").strip())
               and any(c.isdigit() for c in t.text)]
    if not numeric:
        return []
    ordered = sorted(numeric, key=lambda t: t.cx)
    gap = max(page_width * gap_ratio, 8.0)
    groups: List[List[OcrToken]] = [[ordered[0]]]
    for tok in ordered[1:]:
        if tok.cx - groups[-1][-1].cx <= gap:
            groups[-1].append(tok)
        else:
            groups.append([tok])
    return [g for g in groups if len(g) >= 3]


def _code_score(group: Sequence[OcrToken]) -> Tuple[float, int, float]:
    """How much this column looks like an item code column.

    A code repeats once per printed line and is different on every line; a
    quantity repeats the same small numbers over and over. So the score is the
    share of distinct values, then the length of the numbers. Nothing here is a
    threshold on the value itself.
    """
    texts = [(t.text or "").strip() for t in group]
    distinct = len(set(texts)) / float(len(texts))
    lengths = sorted(len(t.replace(".", "")) for t in texts)
    median_len = lengths[len(lengths) // 2]
    return distinct, median_len, float(len(texts))


def _drift_fit(codes: Sequence[OcrToken]) -> Tuple[float, float, float]:
    """Where the code column sits on each line: a line through the codes.

    The column is not a rectangle on a phone photo. It leans, so the band has to
    follow it line by line. Returns (x at y=0, slope, allowed half width).
    """
    if len(codes) < 2:
        return codes[0].cx, 0.0, 60.0
    n = float(len(codes))
    mean_y = sum(t.cy for t in codes) / n
    mean_x = sum(t.cx for t in codes) / n
    var = sum((t.cy - mean_y) ** 2 for t in codes)
    slope = (sum((t.cy - mean_y) * (t.cx - mean_x) for t in codes) / var) if var else 0.0
    intercept = mean_x - slope * mean_y
    resid = [abs(t.cx - (intercept + slope * t.cy)) for t in codes]
    resid.sort()
    half = max(60.0, 3.0 * resid[len(resid) // 2] + 40.0)
    return intercept, slope, half


def _band_anchors(tokens: Sequence[OcrToken], intercept: float, slope: float,
                 half_width: float) -> Tuple[List[OcrToken], float]:
    """One anchor per printed line inside the code column, following its drift.

    The reader does not read every code, so the line spacing cannot come from the
    codes it read: codes on alternate lines would give double the real pitch and
    two printed lines would be folded into one row. The spacing comes from the
    words that are in the column, whatever they are, and the code is preferred
    where it was read.
    """
    band = sorted((t for t in tokens
                   if abs(t.cx - (intercept + slope * t.cy)) <= half_width),
                  key=lambda t: t.cy)
    if not band:
        return [], 0.0
    lines: List[List[OcrToken]] = [[band[0]]]
    for tok in band[1:]:
        if tok.cy - lines[-1][-1].cy > 25.0:
            lines.append([tok])
        else:
            lines[-1].append(tok)
    ys = [sorted(t.cy for t in line)[len(line) // 2] for line in lines]
    gaps = [b - a for a, b in zip(ys, ys[1:]) if b - a > 1.0]
    pitch = median(gaps) if gaps else 0.0
    anchors: List[OcrToken] = []
    for line in lines:
        codes = [t for t in line if CODE_TOKEN.match((t.text or "").strip())]
        pick = max(codes, key=lambda t: len(t.text.strip())) if codes else max(
            line, key=lambda t: len((t.text or "").strip()))
        anchors.append(pick)
    return anchors, pitch


def quantity_column_x(rows: Sequence[Row], exclude_x: float,
                      page_width: float) -> Optional[float]:
    """The x of the printed quantity column, from the rows themselves.

    A quantity column holds one small count per printed line. So: cluster the
    numeric words by x, drop the cluster the code sits in, drop any cluster
    holding a number too large to be a count, and among what is left take the
    column that covers the most rows. Ties go to the column with more different
    values, then to the one nearest the printed prose.
    """
    # the outer band of the page is a margin, not a printed column: a page-edge
    # mark at x 257 on a 3000 px page is not a quantity, and a guard based on the
    # leftmost prose word fails whenever the prose itself does not reach the edge
    margin = page_width * 0.08
    numeric: List[Tuple[int, OcrToken, int]] = []
    for i, r in enumerate(rows):
        for t in r.tokens:
            txt = (t.text or "").strip().replace(",", "")
            if re.fullmatch(r"\d{1,4}", txt) and margin <= t.cx <= page_width - margin:
                numeric.append((i, t, int(txt)))
    if not numeric:
        return None
    numeric.sort(key=lambda item: item[1].cx)
    gap = max(page_width * 0.012, 30.0)
    clusters: List[List[Tuple[int, OcrToken, int]]] = [[numeric[0]]]
    for item in numeric[1:]:
        if item[1].cx - clusters[-1][-1][1].cx <= gap:
            clusters[-1].append(item)
        else:
            clusters.append([item])
    prose = [t.cx for r in rows for t in r.tokens
             if any(c.isalpha() for c in (t.text or ""))]
    prose_centre = median(prose) if prose else page_width / 2.0
    candidates = []
    for grp in clusters:
        centre = median([t.cx for _, t, _ in grp])
        if abs(centre - exclude_x) <= gap:
            continue                       # that is the code column
        values = [v for _, _, v in grp]
        if not values or max(values) > 50:
            continue                       # totals, prices and codes live here
        row_ids = [i for i, _, _ in grp]
        if len(set(row_ids)) < 4:
            continue                       # a column appears on most lines
        if len(set(row_ids)) < max(4, 0.25 * len(rows)):
            # a quantity column covers the item lines, and a page has letterhead
            # and footer lines too, so it need not cover half of every row
            continue
        if len(set(row_ids)) != len(row_ids):
            continue                       # two numbers in one line: not a count
        candidates.append((len(set(row_ids)), len(set(values)),
                           -abs(centre - prose_centre), centre))
    if not candidates:
        return None
    candidates.sort(reverse=True)
    return candidates[0][3]


def _prose_run(tokens: Sequence[OcrToken]) -> Optional[Tuple[float, float]]:
    """The x span of the longest run of prose words in a row, right to left.

    Numbers inside the name ("1 400 جرام") are part of it when they sit between
    prose words. This is the name region of that row, found from the row itself,
    so it works whether the printed name sits left of the quantity column or
    right of it.
    """
    words = sorted([t for t in tokens if (t.text or "").strip()], key=lambda t: -t.cx)
    def prose(t):
        return any(c.isalpha() for c in t.text)
    def numeric(t):
        return re.fullmatch(r"[\d.,]+", t.text.strip()) is not None
    best: List[OcrToken] = []
    i = 0
    while i < len(words):
        if prose(words[i]):
            cur, j = [words[i]], i + 1
            while j < len(words):
                if prose(words[j]):
                    cur.append(words[j]); j += 1
                elif numeric(words[j]) and j + 1 < len(words) and prose(words[j + 1]):
                    cur.append(words[j]); j += 1
                else:
                    break
            if len(cur) > len(best):
                best = cur
            i = j
        else:
            i += 1
    if len(best) < 2:
        return None
    return min(t.cx for t in best), max(t.cx for t in best)


def second_quantity_x(rows: Sequence[Row], qty_x: float, code_x: float,
                      page_width: float) -> Optional[float]:
    """The x of the other quantity column, if the page prints two.

    The Healthy sheet prints كمية and اجمالي الكمية side by side and they carry the
    same count on every line. Reading both and blocking the row when they
    disagree is how a wrong number is caught without guessing which column the
    reader misread.
    """
    margin = page_width * 0.08
    cand = []
    for i, r in enumerate(rows):
        for t in r.tokens:
            txt = (t.text or "").strip().replace(",", "")
            if re.fullmatch(r"\d{1,3}", txt) and margin <= t.cx <= page_width - margin:
                cand.append((i, t, int(txt)))
    if not cand:
        return None
    cand.sort(key=lambda item: item[1].cx)
    gap = max(page_width * 0.012, 30.0)
    clusters = [[cand[0]]]
    for item in cand[1:]:
        if item[1].cx - clusters[-1][-1][1].cx <= gap:
            clusters[-1].append(item)
        else:
            clusters.append([item])
    best = None
    for grp in clusters:
        centre = median([t.cx for _, t, _ in grp])
        if abs(centre - qty_x) <= gap or abs(centre - code_x) <= gap:
            continue
        values = [v for _, _, v in grp]
        if not values or max(values) > 50 or median(values) > 15:
            continue
        row_ids = [i for i, _, _ in grp]
        if len(set(row_ids)) != len(row_ids) or len(set(row_ids)) < max(4, 0.25 * len(rows)):
            continue
        dist = abs(centre - qty_x)
        if best is None or dist < best[0]:
            best = (dist, centre)
    return best[1] if best else None


def rows_from_code_column(tokens: Sequence[OcrToken], page_width: float
                          ) -> Tuple[Optional[TableLayout], Dict[str, object]]:
    """Item rows anchored on the printed code column.

    Each page prints a code for every item in its own column. The column is found
    from the numeric words the reader read, then each printed line inside that
    column starts a row and the row runs to the line above the next one.

    A candidate column is only used when the name zone it implies is a plausible
    region of the page: at least a fifth of the page width and at most two
    thirds, so a sliver against an edge or an inverted zone is rejected and the
    next candidate is tried. Nothing here knows which supplier printed the page.
    """
    groups = _numeric_clusters(tokens, page_width)
    if not groups:
        return None, {"reason": "no numeric column with three or more entries"}
    scored = sorted(((_code_score(g), g) for g in groups),
                    key=lambda pair: (pair[0][0], pair[0][1], pair[0][2]),
                    reverse=True)
    rejected = []
    for (distinct, median_len, count), best in scored:
        if distinct < 0.9 or median_len < 3:
            continue
        if count < 3:
            continue
        anchor_x = median([t.cx for t in best])
        intercept, slope, half_width = _drift_fit(best)
        anchors, pitch = _band_anchors(tokens, intercept, slope, half_width)
        if len(anchors) < 3 or pitch <= 0:
            rejected.append({"anchor_x": round(anchor_x), "why": "no line spacing"})
            continue
        ys = [t.cy for t in anchors]
        rows: List[Row] = []
        for i in range(len(ys)):
            top = ys[i] - pitch * 0.45
            bottom = (ys[i] + ys[i + 1]) / 2.0 if i + 1 < len(ys) else ys[i] + pitch * 0.6
            if i + 1 < len(ys):
                bottom = min(bottom, ys[i + 1] - pitch * 0.45)
            members = [t for t in tokens if top <= t.cy < bottom]
            if not members:
                continue
            rows.append(Row(tokens=members, y0=min(t.bbox[1] for t in members),
                            y1=max(t.bbox[3] for t in members)))
        if not rows:
            rejected.append({"anchor_x": round(anchor_x), "why": "no row held any word"})
            continue
        qty_x = quantity_column_x(rows, anchor_x, page_width)
        if qty_x is None:
            # an item table prints a quantity on every line. Without one the
            # column we picked is a block of text, not the item table: on the
            # receipt that produced sixteen letterhead "items"
            # and on the Ibn Sina statement eleven. Refusing beats reading a
            # region we do not believe in.
            rejected.append({"anchor_x": round(anchor_x),
                             "why": "no quantity column beside it"})
            continue
        zone_left = qty_x
        zone_width = anchor_x - zone_left
        share = zone_width / page_width if page_width else 0.0
        if not (0.20 <= share <= 0.67):
            rejected.append({"anchor_x": round(anchor_x),
                             "why": f"name zone {share:.0%} of the page",
                             "qty_x": (round(qty_x) if qty_x is not None else None)})
            continue
        name_left, name_right = zone_left, anchor_x
        # accepted: build the columns and hand back the rows
        toks = [t for r in rows for t in r.tokens]
        ordered = sorted(toks, key=lambda t: t.cx)
        gap = max(page_width * 0.010, 8.0)
        raw: List[List[OcrToken]] = [[ordered[0]]]
        for tok in ordered[1:]:
            if tok.cx - raw[-1][-1].cx <= gap:
                raw[-1].append(tok)
            else:
                raw.append([tok])
        centres = sorted(median([t.cx for t in g]) for g in raw if len(g) >= 2)
        columns: List[Column] = []
        code_i = min(range(len(centres)), key=lambda i: abs(centres[i] - anchor_x))
        qty_i = (min(range(len(centres)), key=lambda i: abs(centres[i] - qty_x))
                 if qty_x is not None else None)
        for i, cx in enumerate(centres):
            if i == code_i:
                key = "code"
            elif qty_i is not None and i == qty_i:
                key = "qty"
            else:
                key = f"unknown{i}"
            columns.append(Column(key=key, label="", x0=cx, x1=cx, cx=cx, order=i,
                                  keys=[key]))
        for i, col in enumerate(columns):
            left = 0.0 if i == 0 else (columns[i - 1].centre + col.centre) / 2.0
            right = page_width if i == len(columns) - 1 else (col.centre + columns[i + 1].centre) / 2.0
            col.x0, col.x1 = left, right
        qty_total_x = second_quantity_x(rows, qty_x, anchor_x, page_width)
        if qty_total_x is not None:
            total_i = min(range(len(centres)), key=lambda i: abs(centres[i] - qty_total_x))
            if columns[total_i].key.startswith("unknown"):
                columns[total_i].key = "qty_total"
                columns[total_i].keys = ["qty_total"]
        qty_col = next((c for c in columns if c.key == "qty"), None)
        if qty_col is not None:
            # the quantity column is as wide as the numbers in it, not the gap to
            # its neighbours: a wider band swallows the discount value printed
            # beside it and puts a number he never bought into the invoice
            near = [t.cx for r in rows for t in r.tokens
                    if abs(t.cx - qty_col.centre) <= 60.0
                    and re.fullmatch(r"\d{1,4}", (t.text or "").strip())]
            if near:
                # tight: the quantity numbers themselves, not the gap around them
                qty_col.x0 = min(near) - 12.0
                qty_col.x1 = max(near) + 12.0
            spread = [t.cx - qty_col.centre for r in rows for t in r.tokens
                      if abs(t.cx - qty_col.centre) <= 60.0
                      and re.fullmatch(r"\d{1,4}", (t.text or "").strip())]
            if spread:
                tol = max(18.0, 2.5 * median([abs(d) for d in spread]))
                qty_col.x0 = max(qty_col.x0, qty_col.centre - tol)
                qty_col.x1 = min(qty_col.x1, qty_col.centre + tol)
        code_col = next((c for c in columns if c.key == "code"), None)
        if code_col is not None:
            xs = [t.cx for t in best]
            code_col.x0 = min(xs) - 40.0
            code_col.x1 = max(xs) + 40.0
        # no name column is keyed on purpose: the name comes from the row's own
        # prose, and a column model is what sliced names into fragments before
        info_name = {}
        layout = TableLayout(columns=columns, rows=rows, direction="rtl",
                             row_source="code_column")
        info = {"anchor_x": round(anchor_x), "distinct_share": round(distinct, 2),
                "median_digits": median_len, "codes_read": int(count),
                "pitch": round(pitch), "drift_slope": round(slope, 4),
                "band_half_width": round(half_width),
                "qty_x": (round(qty_x) if qty_x is not None else None),
                "name_zone_share": round(share, 2),
                "qty_total_x": (round(qty_total_x) if qty_total_x is not None else None),
                "anchor_lines": len(anchors), "rows": len(rows),
                "columns": len(columns), "rejected": rejected, **info_name}
        return layout, info
    return None, {"reason": "no code column implies a plausible name zone",
                  "rejected": rejected, "anchor_rejected": bool(rejected)}


def is_footer(row: Row) -> bool:
    text = normalize_arabic(row.text())
    hits = sum(1 for m in FOOTER_MARKERS
               if normalize_arabic(m) and normalize_arabic(m) in text)
    return hits >= 2

