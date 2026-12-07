"""Acquire COES SICOES hydro meter exports in resumable calendar-month windows."""
from __future__ import annotations
import argparse, json, os
from datetime import date
from pathlib import Path
from hydropower_forecasting.sources.base import AcquisitionWindow
from hydropower_forecasting.sources.coes_sicoes import COESSICOESSource

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date-from", type=date.fromisoformat, default=date(2000, 1, 1))
    parser.add_argument("--date-to", type=date.fromisoformat, default=date.today())
    parser.add_argument("--companies", default=os.getenv("COES_COMPANIES", ""))
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw/coes/sicoes_meter_list"))
    parser.add_argument("--pause-seconds", type=float, default=1.0)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--max-pages", type=int, default=500)
    args = parser.parse_args()
    if not args.companies.strip(): parser.error("Provide --companies or COES_COMPANIES with explicit numeric COES company IDs")
    source = COESSICOESSource(args.output_dir, companies=args.companies, pause_seconds=args.pause_seconds, timeout=args.timeout, cookie=os.getenv("COES_COOKIE"), max_pages=args.max_pages)
    manifest = source.acquire_history(AcquisitionWindow(args.date_from, args.date_to))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    target = args.output_dir / "historical_acquisition_manifest.json"
    target.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"months_requested": manifest["months_requested"], "acquisition_status": manifest["acquisition_status"], "manifest": str(target), "training_authorized": False}, ensure_ascii=False, indent=2))
    return 0 if manifest["months_requested"] else 2

if __name__ == "__main__": raise SystemExit(main())
