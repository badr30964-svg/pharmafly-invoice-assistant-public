"""Where a printed table's columns are, from the page itself.

Three independent proposers, each one usable on its own and each one tagged with
what it saw, because on his paper no single signal survives every photo:

  rules       the printed vertical borders, traced down the table. On a curled
              photo a border drifts sideways as the page bends, so it is traced
              band by band rather than sampled at one fixed x - sampling at one x
              kept 2 of 37 candidates on his Healthy page.
  header      the printed heading row, read cell by cell at 3x rather than as a
              whole line: the whole line reads 4 of 10 headings at 2x, 2 at 3x.
  projection  the x positions of the body's own words. Even with no rules and no
              readable heading - his Ibn Sina statement - the words of a table
              fall into vertical stripes, and the gaps between the stripes are
              the column boundaries.

Nothing here decides what a column *means*. It decides where the columns are and
how sure it is, and the caller blocks what it cannot place.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from statistics import median
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from ..ports.ocr import OcrToken, recognize_words
from .grid_read import find_rules
from .normalize import clean_text, normalize_arabic
from .table_detect import cluster_rows


@dataclass
class Proposal:
    """One set of column boundaries, and where it came from."""
    edges: List[float]                 # sorted boundaries, left to right
    source: str
    confidence: float                  # 0..1
    note: str = ""

    @property
    def count(self) -> int:
        return max(0, len(self.edges) - 1)

    @property
    def centres(self) -> List[float]:
        return [(a + b) / 2.0 for a, b in zip(self.edges, self.edges[1:])]


@dataclass
class ColumnModel:
    edges: List[float] = field(default_factory=list)
    sources: Dict[str, float] = field(default_factory=dict)
    agreement: int = 0
    proposals: List[Proposal] = field(default_factory=list)

    @property
    def count(self) -> int:
        return max(0, len(self.edges) - 1)

    @property
    def confidence(self) -> float:
        if not self.edges:
            return 0.0
        best = max(self.sources.values()) if self.sources else 0.0
        # agreement between two independent proposers is worth more than one
        # proposer being very sure of itself
        return min(1.0, best * (0.65 + 0.2 * self.agreement))

    def to_dict(self) -> Dict[str, object]:
        return {"columns": self.count, "confidence": round(self.confidence, 3),
                "sources": {k: round(v, 3) for k, v in self.sources.items()},
                "agreement": self.agreement,
                "edges": [round(e) for e in self.edges]}


# --- proposer 1: printed rules, traced down the table ----------------------

def _trace_verticals(gray: np.ndarray, ys: Sequence[float], xs: Sequence[float],
                     band_tol: int = 4, min_cover: float = 0.55) -> Tuple[List[float], float]:
    """Keep the x positions that are ink in most of the table's row bands."""
    if not ys or not xs:
        return [], 0.0
    h, w = gray.shape[:2]
    ink = (gray < 200).astype(np.uint8)
    bands = [(int(a), int(b)) for a, b in zip(ys[:-1], ys[1:]) if b - a >= 8]
    if not bands:
        return [], 0.0
    kept: List[float] = []
    cover_scores: List[float] = []
    for x in xs:
        covered = 0
        for top, bottom in bands:
            lo, hi = max(0, int(x) - band_tol), min(w, int(x) + band_tol + 1)
            if ink[top:bottom, lo:hi].size and ink[top:bottom, lo:hi].max(axis=1).mean() > 0.5:
                covered += 1
        cover = covered / float(len(bands))
        if cover >= min_cover:
            kept.append(float(x))
            cover_scores.append(cover)
    return kept, (sum(cover_scores) / len(cover_scores) if cover_scores else 0.0)


def rules_proposal(gray: np.ndarray, page_width: float) -> Proposal:
    ys, xs = find_rules(gray)
    kept, cover = _trace_verticals(gray, ys, xs)
    if len(kept) < 3:
        return Proposal([], "rules", 0.0, f"{len(xs)} candidates, {len(kept)} traced")
    kept = sorted(set(kept))
    edges = [0.0] + kept + [float(page_width)]
    # a border traced in every band is strong evidence; one traced in just over
    # half is worth little
    return Proposal(edges, "rules", min(1.0, cover), f"{len(kept)} borders traced")


# --- proposer 2: the printed heading row, read cell by cell ----------------

def _heading_cells(gray: np.ndarray, tokens: Sequence[OcrToken], engine,
                   page_width: float, page_height: float) -> List[float]:
    """x centres of the printed headings, read one cell at a time."""
    rows = cluster_rows(tokens)
    if not rows:
        return []
    heights = sorted(r.height for r in rows)
    line_h = heights[len(heights) // 2] or 20.0
    best: List[float] = []
    for row in rows:
        if not (page_height * 0.10 <= row.cy <= page_height * 0.60):
            continue
        if len(row.tokens) < 4:
            continue
        spread = max(t.cx for t in row.tokens) - min(t.cx for t in row.tokens)
        if spread < page_width * 0.5:
            continue
        top = int(max(0, row.y0 - line_h * 0.8))
        bottom = int(min(gray.shape[0], row.y1 + line_h * 0.8))
        crop = gray[top:bottom]
        if crop.size == 0:
            continue
        # cut the strip at the gaps between the words the page pass saw, then
        # read each piece on its own: a heading cell is small and clean even
        # when the whole line is not
        words = sorted(row.tokens, key=lambda t: t.cx)
        cuts: List[Tuple[int, int]] = []
        start = max(0, int(words[0].cx - line_h))
        for prev, nxt in zip(words, words[1:]):
            if nxt.cx - prev.cx > line_h * 1.6:
                cuts.append((start, int((prev.cx + nxt.cx) / 2)))
                start = int((prev.cx + nxt.cx) / 2)
        cuts.append((start, min(gray.shape[1], int(words[-1].cx + line_h))))
        centres: List[float] = []
        for x0, x1 in cuts:
            piece = gray[top:bottom, max(0, x0):x1]
            if piece.size == 0 or (x1 - x0) < 12:
                continue
            big = cv2.resize(piece, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
            try:
                found = recognize_words(engine, big)
            except Exception:
                continue
            text = " ".join(t.text for t in found.tokens).strip()
            if len(clean_text(text)) >= 2:
                centres.append((x0 + x1) / 2.0)
        if len(centres) > len(best):
            best = centres
        if len(best) >= 6:
            break
    return sorted(best)


def header_proposal(gray: np.ndarray, tokens: Sequence[OcrToken], engine,
                    page_width: float, page_height: float) -> Proposal:
    centres = _heading_cells(gray, tokens, engine, page_width, page_height)
    if len(centres) < 3:
        return Proposal([], "header", 0.0, f"{len(centres)} heading cells read")
    edges = [0.0] + [(a + b) / 2.0 for a, b in zip(centres, centres[1:])] + [float(page_width)]
    return Proposal(edges, "header", min(1.0, len(centres) / 7.0),
                    f"{len(centres)} heading cells read")


# --- proposer 3: the body's own words -------------------------------------

def projection_proposal(tokens: Sequence[OcrToken], page_width: float,
                        page_height: float) -> Proposal:
    """Column boundaries from the gaps between the body's vertical word stripes.

    The words of a table fall into vertical stripes, and a column boundary is a
    stripe of empty page between two of them. A fixed gap threshold cannot find
    that: at 0.8% of the page width a nine-column table came back as nineteen
    stripes, and at 2.5% as three. So the ink is projected onto the x axis and
    the boundaries are the valleys that are deep compared with the peaks beside
    them, which is the classic projection profile and needs no threshold per page.
    """
    rows = [r for r in cluster_rows(tokens)
            if page_height * 0.15 <= r.cy <= page_height * 0.90]
    toks = [t for r in rows for t in r.tokens]
    if len(toks) < 20:
        return Proposal([], "projection", 0.0, f"{len(toks)} body words")
    width = float(page_width)
    xs = sorted(t.cx for t in toks)
    gaps = [b - a for a, b in zip(xs, xs[1:]) if b - a > 0]
    if not gaps:
        return Proposal([], "projection", 0.0, "one word")
    # The threshold comes from the page's own word spacing: inside a column the
    # words sit about one median gap apart, and the space between two columns is
    # several times that. A fixed percentage of the page width cannot serve both
    # a nine-column table and a five-column one, which is what made the earlier
    # attempts come back with nineteen columns and then with three.
    pitch = median(gaps)
    threshold = max(pitch * 3.0, width * 0.012)
    clusters: List[List[float]] = [[xs[0]]]
    for x in xs[1:]:
        if x - clusters[-1][-1] <= threshold:
            clusters[-1].append(x)
        else:
            clusters.append([x])
    strong = [c for c in clusters if len(c) >= 3]
    if len(strong) < 3:
        return Proposal([], "projection", 0.0,
                        f"{len(clusters)} stripes, {len(strong)} with three or more words")
    centres = [median(c) for c in strong]
    valleys = [(a + b) / 2.0 for a, b in zip(centres, centres[1:])]
    support = sum(len(c) for c in strong) / float(len(xs))
    confidence = min(1.0, 0.35 + 0.65 * support)
    edges_out = [0.0] + valleys + [width]
    return Proposal(edges_out, "projection", confidence,
                    f"{len(valleys)} column gaps from the word projection")


# --- merging ---------------------------------------------------------------

def _agree(a: Sequence[float], b: Sequence[float], tol: float) -> int:
    """How many boundaries of `a` have a partner in `b`."""
    return sum(1 for x in a if any(abs(x - y) <= tol for y in b))


def _straddle(proposal: Proposal, tokens: Sequence[OcrToken], tol: float) -> float:
    """Share of body words that a boundary would cut in half.

    A correct set of boundaries runs between the columns, so almost no printed
    word crosses one. A proposal that is too coarse - five columns on a page
    that prints nine - cuts through real columns, and this is what shows it.
    """
    body = [t for t in tokens if (t.text or "").strip()]
    if not body or proposal.count < 1:
        return 1.0
    crossed = 0
    for tok in body:
        x0, x1 = tok.bbox[0], tok.bbox[2]
        for edge in proposal.edges[1:-1]:
            if x0 + tol < edge < x1 - tol:
                crossed += 1
                break
    return crossed / float(len(body))


def _purity(proposal: Proposal, tokens: Sequence[OcrToken],
            page_height: float) -> float:
    """How unmixed each proposed column is.

    A column that holds only dates, or only small integers, is a real column. One
    that holds dates and prices and words together is two columns that were
    merged. Averaged over the columns, this is what tells a seven-column reading
    of a ten-column page from the ten.
    """
    if proposal.count < 1:
        return 0.0
    rows = [r for r in cluster_rows(tokens)
            if page_height * 0.15 <= r.cy <= page_height * 0.90]
    if not rows:
        return 0.0

    def kind(text: str) -> str:
        t = (text or "").strip()
        if not t:
            return "empty"
        if re.search(r"(?:19|20)\d{6}", t):
            return "date"
        if re.fullmatch(r"[1-9]\d{0,2}", t):
            return "small"
        if re.fullmatch(r"\d{4,7}", t):
            return "medium"
        if re.fullmatch(r"\d{1,6}[.,]\d{1,2}", t):
            return "decimal"
        if sum(ch.isalpha() for ch in t) >= 2:
            return "words"
        return "other"

    totals = 0
    score = 0.0
    for a, b in zip(proposal.edges, proposal.edges[1:]):
        counts: Dict[str, int] = {}
        for row in rows:
            text = " ".join(t.text for t in row.tokens if a <= t.cx < b)
            k = kind(text)
            if k == "empty":
                continue
            counts[k] = counts.get(k, 0) + 1
        if not counts:
            continue
        n = sum(counts.values())
        score += (max(counts.values()) / n) * n
        totals += n
    return (score / totals) if totals else 0.0


def build(gray: np.ndarray, tokens: Sequence[OcrToken], engine,
          page_width: float, page_height: float,
          hints: Optional[Sequence[float]] = None) -> ColumnModel:
    """All three proposers, merged into one column model with its confidence."""
    tol = max(6.0, page_width * 0.012)
    proposals = [
        rules_proposal(gray, page_width),
        header_proposal(gray, tokens, engine, page_width, page_height),
        projection_proposal(tokens, page_width, page_height),
    ]
    if hints:
        proposals.append(Proposal([0.0, *sorted(hints), float(page_width)],
                                  "profile", 0.5, "a known supplier's layout"))
    model = ColumnModel(proposals=[p for p in proposals if p.count >= 1])
    usable = [p for p in proposals if p.count >= 1]
    if not usable:
        return model
    # The winner is the proposer the others confirm, among the column counts a
    # printed invoice table actually has. A nineteen-column reading of a
    # nine-column page agrees with nothing and is not a table.
    def plausible(p: Proposal) -> bool:
        return 4 <= p.count <= 14

    def score(p: Proposal) -> Tuple[int, int, float, float]:
        agree = sum(1 for other in usable if other is not p
                    and _agree(p.edges, other.edges, tol) >= max(2, p.count // 2))
        # purity first: a column that mixes dates and prices is two columns that
        # were merged, and that is what breaks everything downstream. Then the
        # words a model cuts in half, then agreement, then confidence.
        pure = _purity(p, tokens, page_height)
        cut = _straddle(p, tokens, tol)
        return int(plausible(p)), round(pure, 2), -round(cut, 2), p.confidence

    # Vote rather than pick: a boundary two proposers found is kept, a boundary
    # only one found is kept only when no printed word crosses it. Picking a
    # single winning proposal meant a coarse reading could win on one metric and
    # throw away boundaries the other two agreed on.
    votes: List[Tuple[float, int]] = []
    for p in usable:
        for edge in p.edges[1:-1]:
            for i, (x, n) in enumerate(votes):
                if abs(x - edge) <= tol:
                    votes[i] = ((x + edge) / 2.0, n + 1)
                    break
            else:
                votes.append((edge, 1))
    body = [t for t in tokens if (t.text or "").strip()]
    kept: List[Tuple[float, int]] = []
    for x, n in sorted(votes):
        crossing = sum(1 for t in body if t.bbox[0] + tol < x < t.bbox[2] - tol)
        if n >= 2 or crossing == 0:
            kept.append((x, n))
    if len(kept) < 3:
        kept = sorted(votes)[:max(0, len(votes))]
    model.agreement = sum(1 for _x, n in kept if n >= 2)
    model.edges = [0.0] + [x for x, _n in kept] + [float(page_width)]
    for p in usable:
        model.sources[p.source] = p.confidence
    return model

