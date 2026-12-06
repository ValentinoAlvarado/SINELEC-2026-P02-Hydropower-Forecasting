"""Compare preserved COES MedidoresGeneracion snapshots row by row.

The comparison reports catalog/field changes only. It does not infer timestamps,
units, plant identity, or training readiness from H1-H96.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

IDENTITY_FIELDS = (
    "ptomedicodi", "tptomedicodi", "tipoinfocodidesc", "tptomedinomb"
)
INTERVAL_FIELDS = tuple(f"h{i}" for i in range(1, 97))


def _value(row: dict, field: str):
    return next((value for key, value in row.items()
                 if str(key).casefold() == field), None)


def _identity(row: dict) -> tuple[str, ...]:
    return tuple("" if _value(row, field) is None
                 else str(_value(row, field)).strip()
                 for field in IDENTITY_FIELDS)


def _load(path: Path) -> list[dict]:
    payload = path.read_bytes()
    value = json.loads(payload.decode("utf-8-sig"))
    if isinstance(value, dict):
        folded = {str(key).casefold(): key for key in value}
        for wrapper in ("data", "value", "d"):
            if wrapper in folded:
                value = value[folded[wrapper]]
                break
    if not isinstance(value, list):
        raise ValueError(f"{path}: expected a JSON array")
    return [row for row in value if isinstance(row, dict) and "$ref" not in row]


def _snapshot(path: Path) -> dict:
    rows = _load(path)
    identities = [_identity(row) for row in rows]
    counts = Counter(identities)
    duplicate_identities = [
        {"identity": list(identity), "count": count}
        for identity, count in counts.items() if count > 1
    ]
    indexed = {}
    for row, identity in zip(rows, identities):
        indexed.setdefault(identity, []).append(row)
    point_codes = sorted({identity[0] for identity in identities if identity[0]})
    return {
        "path": str(path),
        "raw_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "record_count": len(rows),
        "point_code_count": len(point_codes),
        "point_codes": point_codes,
        "duplicate_identity_count": len(duplicate_identities),
        "duplicate_identities": duplicate_identities,
        "rows_by_identity": indexed,
    }


def compare_snapshots(snapshots: list[dict]) -> dict:
    if len(snapshots) < 2:
        raise ValueError("At least two snapshots are required")
    comparisons = []
    for previous, current in pairwise(snapshots):
        old = previous["rows_by_identity"]
        new = current["rows_by_identity"]
        old_keys, new_keys = set(old), set(new)
        added, removed = sorted(new_keys - old_keys), sorted(old_keys - new_keys)
        common = sorted(old_keys & new_keys)
        changed_values = []
        for identity in common:
            # Duplicate identity groups are retained and compared as sorted JSON
            # records; no arbitrary row pairing is imposed.
            old_rows = sorted(old[identity], key=lambda x: json.dumps(x, sort_keys=True))
            new_rows = sorted(new[identity], key=lambda x: json.dumps(x, sort_keys=True))
            old_values = [tuple(_value(row, field) for field in INTERVAL_FIELDS)
                          for row in old_rows]
            new_values = [tuple(_value(row, field) for field in INTERVAL_FIELDS)
                          for row in new_rows]
            if old_values != new_values:
                changed_values.append({
                    "identity": list(identity),
                    "previous_row_count": len(old_rows),
                    "current_row_count": len(new_rows),
                    "interval_vectors_changed": True,
                })
        comparisons.append({
            "from": previous["label"],
            "to": current["label"],
            "added_identity_count": len(added),
            "removed_identity_count": len(removed),
            "common_identity_count": len(common),
            "changed_interval_vector_count": len(changed_values),
            "added_identities": [list(item) for item in added],
            "removed_identities": [list(item) for item in removed],
            "changed_interval_vectors": changed_values,
        })
    return {
        "comparisons": comparisons,
        "assessment": {
            "snapshots_differ": any(
                item["added_identity_count"] or item["removed_identity_count"]
                or item["changed_interval_vector_count"]
                for item in comparisons
            ),
            "interpretation": (
                "The returned point/type identities and/or H1-H96 vectors vary "
                "between requested dates. This establishes request-dependent "
                "response variation only; it does not establish that H1-H96 are "
                "dated observations for the requested date."
            ),
            "timestamp_semantics": "NOT ESTABLISHED",
            "unit_semantics": "NOT ESTABLISHED",
            "plant_identity": "NOT ESTABLISHED",
            "training_ready": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", default="outputs/coes_generation_probe")
    parser.add_argument("--dates", default="2024-01-01,2024-06-01,2024-12-01")
    parser.add_argument("--output", default="outputs/coes_generation_probe/snapshot_diff.json")
    args = parser.parse_args()
    dates = [value.strip() for value in args.dates.split(",") if value.strip()]
    if len(dates) < 2 or len(set(dates)) != len(dates):
        parser.error("Provide at least two unique dates")
    root = Path(args.input_dir)
    snapshots = []
    for date_value in dates:
        path = root / f"coes_medidores_generacion_parameter_{date_value}.json"
        snapshot = _snapshot(path)
        snapshot["label"] = date_value
        snapshots.append(snapshot)
    report = {
        "source": "COES Medidores de Generación API",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "snapshots": [
            {key: value for key, value in item.items() if key != "rows_by_identity"}
            for item in snapshots
        ],
        **compare_snapshots(snapshots),
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
