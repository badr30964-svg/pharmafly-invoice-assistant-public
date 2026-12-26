"""Run the whole pipeline over a folder of invoice photos and dump a report."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pharmafly_assistant.config import load_settings          # noqa: E402
from pharmafly_assistant.bootstrap import process_file  # noqa: E402


def main() -> None:
    engine = sys.argv[1] if len(sys.argv) > 1 else "paddle"
    settings = load_settings()
    settings.ensure_dirs()
    out = []
    for img in sorted((ROOT / "data" / "samples").glob("*.jpg")):
        try:
            res = process_file(img, settings, engine_name=engine)
            payload = res.summary()
            payload["items"] = [
                {"line": i.line_no, "name": i.raw_name, "qty": i.quantity,
                 "price": i.unit_price, "total": i.line_total,
                 "batch": i.batch_no, "expiry": i.expiry,
                 "match": (i.match.band if i.match else None),
                 "match_score": (i.match.score if i.match else None),
                 "match_name": (i.match.name if i.match else None)}
                for i in res.invoice.items]
            payload["columns"] = res.invoice.layout.get("columns", [])
            payload["issues"] = [v.to_dict() for v in res.validation.issues]
            out.append(payload)
            print(json.dumps(payload, ensure_ascii=False))
        except Exception as exc:  # one bad photo must not stop the run
            print(json.dumps({"source": img.name, "error": repr(exc)}, ensure_ascii=False))
    (ROOT / "data" / "runtime" / "sample_report.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
