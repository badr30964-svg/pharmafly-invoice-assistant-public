"""Product matching against the local Pharma Fly catalog (module 6).

Decision order, exactly as the brief requires:
  1. exact barcode  -> trusted, score 0.99;
  2. otherwise score on brand + printed name + dose + form + pack, with hard
     gates when a known attribute disagrees;
  3. never auto-select when two candidates are close (margin rule);
  4. unknown items stay unknown: they are reported, not invented.

Why the brand dominates the score
---------------------------------
A supplier line prints the brand first and then the dose, form and pack
("سيفاكسون 1 جرام امبولات وريدى", "CEFAXONE 1GM عضل"). Dose, form and pack
choose between rows of the same brand; they cannot turn one brand into
another. While the attributes were added up flat, VENOFER 5ML 5AMP outscored
SACROFER AMP on a line that says SACROFER, because SACROFER AMP prints no dose
and so collected fewer bonuses. The weights below make the brand the largest
term and gate rows whose brand is clearly a different product.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Sequence

from ..parsing.normalize import strip_control
from ..config import MatchingSettings
from ..models import CatalogItem, MatchCandidate, MatchResult
from . import attributes as attr_mod
from . import translit
from .normalizer import normalize_name

# every term agreeing on the same product sums to 1.0
W_BRAND = 0.55          # the brand word, compared across scripts as skeletons
W_WHOLE = 0.15          # the whole printed name
W_DOSE = 0.12           # 1 g on the invoice is 1 g in the catalog
W_FORM = 0.08           # tablet is a tablet, an ampoule is an injectable
W_PACK = 0.05           # 30 tablets is 30 tablets
W_ROUTE = 0.03          # IM / IV, printed on one side only sometimes
W_SUPPLIER = 0.02
# below this the brand is a different product, whatever else agrees
BRAND_GATE = 0.55


def _norm_barcode(value: str) -> str:
    """Digits only, without the bidi marks a Pharma Fly export carries.

    Every barcode in his export ends with U+200F, so an exact string compare
    against a scanned code misses and the barcode-first write path silently
    falls through to name matching.
    """
    return "".join(ch for ch in strip_control(value or "") if ch.isdigit())


def _max_possible_ratio(la: int, lb: int) -> float:
    """Upper bound on SequenceMatcher's ratio for two strings of these lengths."""
    if not la or not lb:
        return 0.0
    return 2.0 * min(la, lb) / (la + lb)


def _bag_bound(a: Counter, b: Counter, la: int, lb: int) -> float:
    """Upper bound on the ratio from shared letters alone.

    ratio <= 2*LCS/(la+lb) <= 2*shared_letters/(la+lb), so a pair that fails
    this bound cannot reach a threshold and the full comparison is skipped.
    Being a bound, it never changes a score.
    """
    if not la or not lb:
        return 0.0
    shared = sum(min(n, b.get(ch, 0)) for ch, n in a.items())
    return 2.0 * shared / (la + lb)


def _brand_token(text: str) -> str:
    """The first real word of a printed name: the brand.

    Comparing whole strings made a correct short catalog name score low
    against a long invoice line: "سيفاكسون" and "CEFAXONE" share a skeleton
    exactly, but the invoice's "1 جرام امبولات وريدى 2+ مذيب" diluted that to
    0.15, and the true row fell below the name gate while an unrelated Arabic
    shampoo shared enough letters to win.
    """
    norm = normalize_name(text)
    for tok in norm.split():
        if sum(1 for ch in tok if ch.isalpha()) >= 3:
            return tok
    parts = norm.split()
    return parts[0] if parts else ""


def _brand_similarity(inv_brand: str, cat_brand: str) -> float:
    """Compare two brand words, across scripts, as consonant skeletons."""
    if not inv_brand or not cat_brand:
        return 0.0
    si, sc = translit.skeleton(inv_brand), translit.skeleton(cat_brand)
    sim = 0.0
    if si and sc:
        sim = SequenceMatcher(None, si, sc).ratio()
    # the plain comparison only says something when both brands are written in
    # the same script; across scripts the skeletons are the comparison
    if translit.has_arabic(inv_brand) == translit.has_arabic(cat_brand):
        sim = max(sim, SequenceMatcher(None, inv_brand, cat_brand).ratio())
    if min(len(si), len(sc)) < 4:
        sim *= 0.85          # a three-letter brand collides too easily
    return sim


def _name_similarity(a: str, b: str) -> float:
    return _name_similarity_norm(normalize_name(a), normalize_name(b))


def _name_similarity_norm(na: str, nb: str) -> float:
    if not na or not nb:
        return 0.0
    seq = SequenceMatcher(None, na, nb).ratio()
    ta, tb = set(na.split()), set(nb.split())
    jac = len(ta & tb) / len(ta | tb) if (ta | tb) else 0.0
    contain = 1.0 if (na in nb or nb in na) else 0.0
    return max(seq, 0.6 * jac + 0.4 * seq, 0.85 * contain + 0.15 * seq)


def _skeleton_similarity(a: str, b: str) -> float:
    """Compare two names as consonant skeletons, across scripts."""
    sa, sb = translit.skeleton(a), translit.skeleton(b)
    if not sa or not sb:
        return 0.0
    seq = SequenceMatcher(None, sa, sb).ratio()
    if len(sa) < 4 or len(sb) < 4:
        seq *= 0.8
    return seq


@dataclass
class Scored:
    item: CatalogItem
    score: float
    reasons: List[str]
    evidence: int = 0        # independent agreements: brand, dose, form
    name_sim: float = 0.0
    brand_sim: float = 0.0
    # per-component contributions, so a ranking can be explained without
    # guessing which term pushed a candidate up or down
    components: Dict[str, float] = field(default_factory=dict)
    name_field: str = ""


class ProductMatcher:
    def __init__(self, items: Sequence[CatalogItem], settings: MatchingSettings):
        self.items = list(items)
        self.settings = settings
        self._attr_cache: Dict[int, attr_mod.Attributes] = {}
        for it in self.items:
            self._attr_cache[id(it)] = attr_mod.extract(
                " ".join(x for x in (it.name_en, it.name_ar, it.strength,
                                     it.form) if x))
        # everything the inner loop needs from the catalog side, computed once:
        # 37k rows times a dozen invoice lines must not re-normalise per line
        self._names = []
        for it in self.items:
            variants = []
            for field_name in ("name_en", "name_ar"):
                text = getattr(it, field_name)
                if not text:
                    continue
                brand = _brand_token(text)
                brand_skel, skel = translit.skeleton(brand), translit.skeleton(text)
                variants.append((field_name, normalize_name(text), brand,
                                 brand_skel, Counter(brand_skel), skel, Counter(skel)))
            self._names.append(variants)
        self._by_barcode: Dict[str, CatalogItem] = {}
        for it in self.items:
            for bc in it.barcodes:
                key = _norm_barcode(bc)
                if key:
                    self._by_barcode.setdefault(key, it)
        # when a list is set here, every row the gates rejected is recorded
        # with the gate that dropped it; diagnostics only, no effect on scores
        self.trace: Optional[List[Dict[str, object]]] = None
        # same-brand rows that disagree with the invoice on route, strength or
        # form. They block the line rather than being scored away silently.
        self.last_conflicts: List[str] = []

    def _conflict(self, text: str) -> None:
        if len(self.last_conflicts) < 6 and text not in self.last_conflicts:
            self.last_conflicts.append(text)

    def _drop(self, it: CatalogItem, gate: str, **vals: object) -> None:
        if self.trace is not None:
            row: Dict[str, object] = {"code": it.code, "name": it.display_name,
                                      "gate": gate}
            row.update(vals)
            self.trace.append(row)

    def _barcode_owner(self, barcode: str) -> Optional[CatalogItem]:
        return self._by_barcode.get(_norm_barcode(barcode))

    def match(self, raw_name: str, barcode: Optional[str] = None,
              supplier: str = "") -> MatchResult:
        barcode = _norm_barcode(barcode)
        if barcode:
            it = self._by_barcode.get(barcode)
            if it is not None:
                return MatchResult(
                    item_id=it.id, code=it.code, name=it.display_name,
                    score=self.settings.barcode_trust, band="high",
                    method="barcode", barcode_to_type=barcode,
                    reasons=[f"باركود مطابق تمامًا: {barcode}"])
        scored = self._score_all(raw_name, supplier)
        if not scored:
            return MatchResult(
                band="none", method="none",
                reasons=["لا يوجد أي صنف قريب في قائمة Pharma Fly - سيدخل كصنف جديد"],
                barcodes_to_attach=[barcode] if barcode else [])
        scored.sort(key=lambda s: s.score, reverse=True)
        best = scored[0]
        second = scored[1] if len(scored) > 1 else None
        margin = best.score - (second.score if second else 0.0)

        band = "low"
        # a band that says "probable" has to be backed by at least two
        # independent agreements: SACROFER landing on CEREBROLYSIN at medium
        # was the failure that would put the wrong item on a pharmacy invoice
        if (best.score >= self.settings.high_threshold
                and margin >= self.settings.min_margin and best.evidence >= 2
                and best.name_sim >= 0.85):
            band = "high"
        elif (best.score >= self.settings.medium_threshold
                and best.evidence >= 2 and best.name_sim >= 0.70):
            band = "medium"

        reasons = list(best.reasons)
        if band == "medium" and margin < self.settings.min_margin:
            reasons.append(f"الفرق بين أفضل اختيارين صغير ({margin:.2f})")
        alts = [MatchCandidate(item_id=s.item.id, code=s.item.code,
                               name=s.item.display_name, score=round(s.score, 3),
                               reasons=s.reasons[:3])
                for s in scored[1:4]]
        res = MatchResult(
            item_id=best.item.id if band == "high" else None,
            code=best.item.code if band == "high" else "",
            name=best.item.display_name if band == "high" else "",
            score=round(best.score, 3), band=band, method="attributes",
            reasons=reasons, alternatives=alts, matched_name_field=best.name_field,
            conflicts=list(self.last_conflicts))

        if band == "high":
            # a barcode on the matched item is kept as a note, never as the
            # value typed: an existing line is entered by its catalogue code
            if best.item.barcodes:
                res.barcode_to_type = best.item.barcodes[0]
            elif barcode:
                res.barcode_to_type = barcode
            # a barcode printed on this invoice that the item does not carry
            # yet: it is attached to the same item, never a second item.
            # (A barcode that belongs to another item was already caught by
            # the exact barcode lookup above, so it never reaches here.)
            if barcode and barcode not in [_norm_barcode(b) for b in best.item.barcodes]:
                res.barcodes_to_attach = [barcode]
                res.reasons.append(
                    f"باركود جديد للصنف نفسه ({barcode}) - سيُضاف بجانب الموجود")
        else:
            # not confirmed: the line is entered as a new item, with the best
            # candidate offered so a human can pick the existing item instead
            res.suggested_item_id = best.item.id
            res.suggested_code = best.item.code
            res.suggested_name = best.item.display_name
            res.reasons.append("غير مؤكد - سيدخل كصنف جديد إلا إذا اخترت الصنف الموجود")
            if barcode:
                owner = self._barcode_owner(barcode)
                if owner is not None:
                    res.reasons.append(
                        f"الباركود {barcode} مسجل بالفعل على صنف آخر ({owner.code})")
        return res

    def _score_all(self, raw_name: str, supplier: str) -> List[Scored]:
        inv_attr = attr_mod.extract(raw_name)
        inv_brand = _brand_token(raw_name)
        inv_brand_skel = translit.skeleton(inv_brand)
        inv_brand_bag = Counter(inv_brand_skel)
        inv_skel = translit.skeleton(raw_name)
        inv_skel_bag = Counter(inv_skel)
        inv_norm = normalize_name(raw_name)
        inv_translit = normalize_name(translit.transliterate(raw_name))
        sup_norm = normalize_name(supplier)
        self.last_conflicts = []
        out: List[Scored] = []
        for idx, it in enumerate(self.items):
            cat_attr = self._attr_cache[id(it)]
            # Evaluate both name fields independently. The name and its own
            # brand must pass the same gates; do not combine evidence across
            # two aliases or let them occupy two runner-up positions.
            best_name = None
            for field_name, normalized, brand, brand_skel, brand_bag, skel, bag in self._names[idx]:
                brand_bound = _bag_bound(inv_brand_bag, brand_bag,
                                         len(inv_brand_skel), len(brand_skel))
                if brand_bound < BRAND_GATE and _bag_bound(
                        inv_skel_bag, bag, len(inv_skel), len(skel)) < 0.30:
                    continue
                brand_sim = _brand_similarity(inv_brand, brand)
                whole_skel = SequenceMatcher(None, inv_skel, skel).ratio() if inv_skel and skel else 0.0
                if len(inv_skel) < 4 or len(skel) < 4:
                    whole_skel *= 0.8
                if brand_sim < BRAND_GATE and (whole_skel < 0.30 or (inv_brand and brand)):
                    continue
                whole = _name_similarity_norm(inv_norm, normalized)
                if field_name == "name_en":
                    whole = max(whole, _name_similarity_norm(inv_translit, normalized))
                rank = W_BRAND * brand_sim + W_WHOLE * whole
                if best_name is None or rank > best_name[0]:
                    best_name = rank, brand_sim, whole, field_name
            if best_name is None:
                self._drop(it, "brand")
                continue
            _, brand_sim, whole, field_name = best_name
            name_sim = 0.75 * brand_sim + 0.25 * whole
            score = W_BRAND * brand_sim + W_WHOLE * whole
            if score < 0.35:
                self._drop(it, "name", name=round(name_sim, 3),
                           brand=round(brand_sim, 3), skel=round(whole_skel, 3))
                continue
            reasons: List[str] = [f"الاسم التجاري {brand_sim:.2f}"]
            evidence = 0
            comp: Dict[str, float] = {"brand": round(W_BRAND * brand_sim, 3),
                                      "whole": round(W_WHOLE * whole, 3)}
            if brand_sim >= 0.98:
                evidence += 1
                reasons.append("الاسم التجاري مطابق")
            if whole >= 0.70:
                reasons.append(f"الاسم الكامل {whole:.2f}")
            if whole >= 0.95:
                # the whole printed name is the catalog name: nothing about
                # the line is ambiguous, so it counts as its own evidence.
                # Without this an Arabic catalog row whose name carries no
                # dose scored 0.70 and still fell to "low -> new item", which
                # is how a matcher that cannot read Arabic quietly invites the
                # pharmacist to create a duplicate item.
                evidence += 1
                reasons.append("الاسم المطبوع مطابق للكتالوج")

            # strength: a known mismatch is disqualifying, not a small penalty
            if inv_attr.strength_value is not None and cat_attr.strength_value is not None:
                same_unit = inv_attr.strength_unit == cat_attr.strength_unit
                same_val = abs(inv_attr.strength_value - cat_attr.strength_value) < 1e-6
                if not (same_val and same_unit):
                    if brand_sim >= 0.95:
                        self._conflict(
                            f"{it.code} {it.display_name}: التركيز "
                            f"{inv_attr.strength_value:g}{inv_attr.strength_unit} "
                            f"مقابل {cat_attr.strength_value:g}{cat_attr.strength_unit}")
                    self._drop(it, "strength",
                               invoice=f"{inv_attr.strength_value}{inv_attr.strength_unit}",
                               catalog=f"{cat_attr.strength_value}{cat_attr.strength_unit}")
                    continue            # hard gate: 600 mg is never 200 mg
                score += W_DOSE
                evidence += 1
                comp["dose"] = W_DOSE
                reasons.append("التركيز مطابق")
            elif inv_attr.strength_value is not None:
                reasons.append("تركيز الصنف غير مسجل في الكتالوج")

            if inv_attr.form and cat_attr.form:
                if inv_attr.form == cat_attr.form:
                    score += W_FORM
                    evidence += 1
                    comp["form"] = W_FORM
                    reasons.append("الشكل الدوائي مطابق")
                elif (inv_attr.form_family
                      and inv_attr.form_family == cat_attr.form_family):
                    # an ampoule and a vial are both an injectable: the same
                    # product, printed differently by the supplier
                    score += W_FORM / 3
                    comp["form_family"] = round(W_FORM / 3, 3)
                    reasons.append(
                        f"نفس العائلة ({inv_attr.form} / {cat_attr.form})")
                else:
                    if brand_sim >= 0.95:
                        self._conflict(
                            f"{it.code} {it.display_name}: الشكل "
                            f"{inv_attr.form} مقابل {cat_attr.form}")
                    self._drop(it, "form", invoice=inv_attr.form,
                               catalog=cat_attr.form)
                    continue            # hard gate: an ampoule is not a cream

            if inv_attr.route and cat_attr.route:
                if inv_attr.route == cat_attr.route:
                    score += W_ROUTE
                    comp["route"] = W_ROUTE
                    reasons.append("طريق الإعطاء مطابق")
                else:
                    # suppliers print the route loosely and the pharmacist
                    # orders by name, dose and pack, so a different route
                    # costs a little, it does not disqualify the row
                    score -= W_ROUTE
                    comp["route_penalty"] = -W_ROUTE
                    reasons.append(
                        f"طريق مختلف ({inv_attr.route} / {cat_attr.route})")
                    if brand_sim >= 0.98:
                        # same product name, different route: on the shelf
                        # that is a different product, so this blocks
                        self._conflict(
                            f"{it.code} {it.display_name}: طريق "
                            f"{inv_attr.route} مقابل {cat_attr.route}")

            if inv_attr.pack_size and cat_attr.pack_size:
                if inv_attr.pack_size == cat_attr.pack_size:
                    score += W_PACK
                    comp["pack"] = W_PACK
                    reasons.append("حجم العبوة مطابق")
                else:
                    score *= 0.90
                    comp["pack_penalty"] = -0.10
                    reasons.append(
                        f"حجم العبوة مختلف ({inv_attr.pack_size} مقابل {cat_attr.pack_size})")

            if sup_norm and it.supplier and sup_norm in normalize_name(it.supplier):
                score += W_SUPPLIER
                comp["supplier"] = W_SUPPLIER
                reasons.append("نفس المورد")
            comp["total"] = round(min(score, 0.985), 3)
            out.append(Scored(item=it, score=min(score, 0.985), reasons=reasons,
                              evidence=evidence, name_sim=name_sim,
                              brand_sim=brand_sim, components=comp, name_field=field_name))
        return out
