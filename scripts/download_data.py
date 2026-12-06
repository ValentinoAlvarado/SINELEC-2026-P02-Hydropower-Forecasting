"""Acquire only sources with complete, explicitly verified download metadata."""
from __future__ import annotations
import argparse
from pathlib import Path
import sys
import yaml
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hydropower_forecasting.data import AcquisitionError, acquire_source  # noqa: E402

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(ROOT / "configs/data.yaml"))
    parser.add_argument("--raw-dir", default=str(ROOT / "data/raw"))
    parser.add_argument("--manifest-dir", default=str(ROOT / "data/manifests"))
    args = parser.parse_args()
    config = yaml.safe_load(Path(args.config).read_text(encoding="utf-8")) or {}
    sources = config.get("download_sources", [])
    if not sources:
        print("HOLD: no verified direct-download definitions. No endpoint was inferred.")
        return 2
    failed = False
    for source in sources:
        try:
            print(acquire_source(source, args.raw_dir, args.manifest_dir))
        except AcquisitionError as exc:
            failed = True
            print(f"HOLD/FAIL {source.get('source_id', '<unknown>')}: {exc}")
    return 1 if failed else 0

if __name__ == "__main__":
    raise SystemExit(main())
