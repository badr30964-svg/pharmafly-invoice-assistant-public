"""Builds data/catalog_sample.csv - a synthetic stand-in for a Pharma Fly export.

The names and prices come from the invoices Ahmed photographed (Ibn Sina and two
Arabic suppliers) plus deliberate near-miss decoys (wrong strength, wrong pack)
so the matcher's refusal to merge similar products is visible. Barcodes are
generated with a valid EAN-13 check digit; they are NOT the products' real
barcodes and must be replaced by a real Pharma Fly export.
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from pharmafly_assistant.barcode.normalize import make_ean13  # noqa: E402

ITEMS = [
    # name_en, name_ar, strength, form, pack, supplier, sell, cost, qty, barcode12
    ("ALPHA CHYMOTRYPSIN 5MG 3 AMP", "الفا كيموتريبسين 5 مجم 3 امبول", "5mg", "ampoule", 3, "AMOUN", 65.0, 50.8, 12, "622100100001"),
    ("DEXAPHEN 120ML SYP", "ديكسافين 120 مل شراب", "120ml", "syrup", 1, "PHARC", 24.0, 15.75, 8, "622100100002"),
    ("FLAGYL 500MG 20 TAB", "فلاجيل 500 مجم 20 قرص", "500mg", "tablet", 20, "AVENT", 34.0, 24.0, 20, "622100100003"),
    ("GYPTI LIPOSOMAL IRON 30 CAP", "جبتي ليبوزومال ايرون 30 كبسولة", "30cap", "capsule", 30, "GLOBAL", 24.0, 24.0, 6, "622100100004"),
    ("LENEX 50GM FOOT CREAM", "لينكس 50 جم كريم قدم", "50gm", "cream", 1, "HEALW", 108.77, 108.77, 4, "622100100005"),
    ("SUPERKIDS IRON DROPS 30 ML", "سوبر كيدز ايرون دروبس 30 مل", "30ml", "drops", 1, "PARKVI", 105.26, 105.26, 5, "622100100006"),
    ("TOPOPRAZ AN 20 MG 14 TAB", "توبوبراز 20 مجم 14 قرص", "20mg", "tablet", 14, "HEKMA", 100.0, 72.0, 9, "622100100007"),
    ("WELLOFUN G 2% 40GM CREAM", "ويلوفن ج 2% 40 جم كريم", "2%", "cream", 1, "HEALW", 48.0, 34.5, 7, "622100100008"),
    # near-miss decoys: same family, different strength or pack
    ("FLAGYL 200MG 20 TAB", "فلاجيل 200 مجم 20 قرص", "200mg", "tablet", 20, "AVENT", 22.0, 16.0, 15, "622100100101"),
    ("FLAGYL 500MG 10 TAB", "فلاجيل 500 مجم 10 قرص", "500mg", "tablet", 10, "AVENT", 20.0, 14.0, 10, "622100100102"),
    ("ALPHA CHYMOTRYPSIN 5MG 6 AMP", "الفا كيموتريبسين 5 مجم 6 امبول", "5mg", "ampoule", 6, "AMOUN", 120.0, 95.0, 5, "622100100103"),
    ("DEXAPHEN 60ML SYP", "ديكسافين 60 مل شراب", "60ml", "syrup", 1, "PHARC", 14.0, 9.5, 11, "622100100104"),
    # Arabic-supplier items (second and third invoice)
    ("ACCU-CHEK SENSOR DEVICE", "جهاز قياس السكر اكوا", "", "device", 1, "ROCHE", 950.0, 700.0, 2, "622100100201"),
    ("ACCU-CHEK TEST STRIPS 50", "شرائط قياس السكر 50 شريط", "", "strips", 50, "ROCHE", 450.0, 312.5, 4, "622100100202"),
    ("OMRON BLOOD PRESSURE MONITOR", "جهاز قياس الضغط اورون", "", "device", 1, "OMRON", 1450.0, 1100.0, 1, "622100100203"),
    ("PANADOL 500MG 20 TAB", "بنادول 500 مجم 20 قرص", "500mg", "tablet", 20, "GSK", 30.0, 22.5, 30, "622100100204"),
    ("AUGMENTIN 1GM 14 TAB", "اوجمنتين 1 جم 14 قرص", "1g", "tablet", 14, "GSK", 190.0, 145.0, 6, "622100100205"),
    ("CONGESTAL 20 TAB", "كونجستال 20 قرص", "", "tablet", 20, "PHARCO", 25.0, 18.0, 25, "622100100206"),
    ("VITAMIN D3 50000 IU 4 CAP", "فيتامين د3 50000 وحدة 4 كبسولة", "50000iu", "capsule", 4, "MEDIPHARM", 60.0, 45.0, 8, "622100100207"),
    ("ZITHROMAX 500MG 3 TAB", "زيثروماكس 500 مجم 3 قرص", "500mg", "tablet", 3, "PFIZER", 95.0, 72.0, 4, "622100100208"),
]


def main() -> None:
    out = ROOT / "data" / "catalog_sample.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["code", "name_en", "name_ar", "strength", "form", "pack_size",
                    "supplier", "sell_price", "cost_price", "qty_on_hand", "barcode"])
        for i, (en, ar, st, form, pack, sup, sell, cost, qty, bc12) in enumerate(ITEMS, 1):
            w.writerow([f"PF{i:05d}", en, ar, st, form, pack, sup, sell, cost, qty,
                        make_ean13(bc12)])
    print(f"wrote {out} with {len(ITEMS)} items")


if __name__ == "__main__":
    main()
