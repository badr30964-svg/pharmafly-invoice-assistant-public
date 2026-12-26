"""Render a synthetic purchase invoice at 300 dpi, for the read probe.

The point is a control: if the reader cannot read this, the problem is ours and
not the pharmacy's camera. It uses his column set and the same drug names that
appear on the two real photos, so the numbers are comparable.

  python tools/make_synthetic_invoice.py --out /tmp/syn/synth.png

Writes the PNG and `<out>.geo.json`, the name-cell box of every row, so a
measurement can crop exactly what the table would have cut.

He has other invoices and will send more, so the shapes below are varied on
purpose and none of them is the shape the program may assume:

  --rows 3                  a shorter invoice
  --with-bonus              the bonus column carries a quantity on some lines
  --with-discount           the discount column, with one line left blank
  --no-code-row 2           a line whose code is not printed at all
  --supplier/--invoice-no   another supplier, another number

Requires Noto Sans Arabic for the Arabic cells; DejaVu for the Latin ones. Both
ship with most Linux images. On Windows, point --ar-font and --lat-font at any
two TTFs that cover the scripts.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# his grid, right to left, with the width each column takes at 300 dpi. The
# bonus and discount columns are added only when the invoice carries them.
BASE_COLUMNS = [("كود", 240), ("اسم الصنف", 900), ("الكمية", 200),
                ("سعر البيع", 260), ("التكلفة", 260), ("تاريخ الصلاحية", 330)]
EXTRA_COLUMNS = {"discount": ("خصم اساسى", 240), "bonus": ("بونص", 200)}

# the key each column reads from a row dict
COLUMN_KEYS = {"كود": "code", "اسم الصنف": "name", "الكمية": "qty",
               "سعر البيع": "sell", "التكلفة": "cost", "تاريخ الصلاحية": "expiry",
               "خصم اساسى": "discount", "بونص": "bonus"}

ROWS = [
    {"code": "263547", "name": "SACROFER 5 ML 5 AMP", "qty": "2", "sell": "25.00",
     "cost": "18.00", "expiry": "2029-08-01", "discount": "25.0", "bonus": "0"},
    {"code": "681817", "name": "GLUCOPPA GE XR 1000MG 30 TAB", "qty": "1",
     "sell": "145.00", "cost": "110.00", "expiry": "2028-05-31",
     "discount": "16.0", "bonus": "1"},
    {"code": "9044", "name": "HEXITOL 100CC ANTISEPTIC MW", "qty": "3",
     "sell": "12.50", "cost": "9.00", "expiry": "2027-11-30",
     "discount": "10.0", "bonus": "0"},
    {"code": "45211", "name": "كيتوكومب 15 جرام كريم", "qty": "2", "sell": "30.00",
     "cost": "22.00", "expiry": "2028-02-28", "discount": "12.5", "bonus": "0"},
    {"code": "31772", "name": "كونجستال 20 قرص", "qty": "1", "sell": "18.00",
     "cost": "12.50", "expiry": "2028-09-30", "discount": "0.0", "bonus": "2"},
    {"code": "12050", "name": "سيفاكسون 1 جرام امبولات وريدى 2 + مذيب", "qty": "1",
     "sell": "55.00", "cost": "40.00", "expiry": "2027-06-30",
     "discount": "25.0", "bonus": "0"},
    {"code": "55890", "name": "فولبادكس 8 مجم 30 كبسولة", "qty": "2",
     "sell": "42.00", "cost": "31.00", "expiry": "2029-01-31",
     "discount": "20.0", "bonus": "0"},
]

A4_300 = (2480, 3508)


def _columns(with_discount: bool, with_bonus: bool):
    cols = list(BASE_COLUMNS)
    if with_discount:
        cols.insert(3, EXTRA_COLUMNS["discount"])
    if with_bonus:
        cols.insert(len(cols) - 1, EXTRA_COLUMNS["bonus"])
    return cols


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/tmp/syn/synth.png")
    ap.add_argument("--ar-font",
                    default="/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf")
    ap.add_argument("--ar-bold",
                    default="/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf")
    ap.add_argument("--lat-font",
                    default="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    # the defaults are synthetic on purpose: a fixture, a screenshot or a CI log
    # must never carry a real supplier's name or a real invoice number. A local
    # read probe can pass the real ones on the command line.
    ap.add_argument("--supplier", default="مورد تجريبي")
    ap.add_argument("--invoice-no", default="SYNTH-UI-1")
    ap.add_argument("--date", default="2026-12-08")
    ap.add_argument("--rows", type=int, default=0,
                    help="how many item rows to print (0 = the whole set)")
    ap.add_argument("--with-discount", action="store_true",
                    help="print the discount column, one line left blank")
    ap.add_argument("--with-bonus", action="store_true",
                    help="print the bonus column")
    ap.add_argument("--blank-discount-row", type=int, default=0,
                    help="1-based row whose discount cell is left empty")
    ap.add_argument("--rows-json", default=None,
                    help="a JSON list of row dicts to use instead of the built-in rows")
    ap.add_argument("--no-code-row", type=int, default=0,
                    help="1-based row whose code is not printed at all")
    args = ap.parse_args(argv)

    if args.rows_json:
        rows = [dict(r) for r in json.loads(Path(args.rows_json).read_text(encoding="utf-8"))]
    else:
        rows = [dict(r) for r in (ROWS[:args.rows] if args.rows > 0 else ROWS)]
    if args.blank_discount_row:
        rows[args.blank_discount_row - 1]["discount"] = ""
    if args.no_code_row:
        rows[args.no_code_row - 1]["code"] = ""

    columns = _columns(args.with_discount, args.with_bonus)
    w, h = A4_300
    # extra columns must still fit the page: scale every width to the printable
    # band instead of letting the leftmost column run off the paper
    available = w - 300
    total = sum(cw for _, cw in columns)
    if total > available:
        scale = available / float(total)
        columns = [(name, max(120, int(cw * scale))) for name, cw in columns]
    f_title = ImageFont.truetype(args.ar_bold, 64)
    f_meta = ImageFont.truetype(args.ar_font, 40)
    f_head = ImageFont.truetype(args.ar_bold, 40)
    f_lat = ImageFont.truetype(args.lat_font, 36)
    f_ar = ImageFont.truetype(args.ar_font, 38)

    img = Image.new("L", (w, h), 255)
    d = ImageDraw.Draw(img)
    d.text((w - 150, 150), "فاتورة مشتريات", font=f_title, fill=0, anchor="ra")
    meta = [f"رقم الفاتورة: {args.invoice_no}", f"التاريخ: {args.date}",
            f"المورد: {args.supplier}"]
    for i, s in enumerate(meta):
        d.text((w - 150, 270 + i * 60), s, font=f_meta, fill=0, anchor="ra")

    edges = []
    x = w - 150
    for name, cw in columns:
        edges.append((name, x - cw, x))
        x -= cw

    top, hh, rh = 470, 95, 105
    for name, x0, x1 in edges:
        d.rectangle([x0, top, x1, top + hh], outline=0, width=3)
        d.text(((x0 + x1) // 2, top + hh // 2), name, font=f_head, fill=0, anchor="mm")

    geo = []
    for r, row in enumerate(rows):
        y0 = top + hh + r * rh
        y1 = y0 + rh
        for name, x0, x1 in edges:
            d.rectangle([x0, y0, x1, y1], outline=0, width=2)
            val = str(row.get(COLUMN_KEYS[name], ""))
            if not val:
                continue                     # a cell the invoice leaves empty
            arabic = any("\u0600" <= ch <= "\u06ff" for ch in val)
            d.text(((x0 + x1) // 2, (y0 + y1) // 2), val,
                   font=(f_ar if arabic else f_lat), fill=0, anchor="mm")
        name_edge = [e for e in edges if e[0] == "اسم الصنف"][0]
        geo.append({"truth": row["name"], "box": [name_edge[1], name_edge[2], y0, y1],
                    "code": row["code"], "qty": row["qty"],
                    "bonus": row.get("bonus", ""),
                    "discount": row.get("discount", "")})

    d.rectangle([edges[-1][1], top, edges[0][2], top + hh + len(rows) * rh],
                outline=0, width=4)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    geo_path = out.with_suffix(out.suffix + ".geo.json")
    geo_path.write_text(json.dumps(geo, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {out} {img.size} and {geo_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
