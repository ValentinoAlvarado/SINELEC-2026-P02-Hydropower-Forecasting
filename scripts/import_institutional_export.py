"""Register an authorized ANA or SENAMHI export without altering its bytes."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from hydropower_forecasting.sources.ana import ANAExportAdapter
from hydropower_forecasting.sources.senamhi import SENAMHIExportAdapter

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, choices=("ana", "senamhi"))
    parser.add_argument("--file", required=True, help="Already downloaded source file.")
    parser.add_argument("--metadata", required=True, help="JSON with station, period, unit and rights metadata.")
    args = parser.parse_args(argv)
    metadata = json.loads(Path(args.metadata).read_text(encoding="utf-8"))
    adapter = ANAExportAdapter() if args.source == "ana" else SENAMHIExportAdapter()
    manifest = adapter.import_export(args.file, ROOT, metadata)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    print("ACQUIRED; coverage and scientific validity remain HOLD until normalization and review.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
