#!/usr/bin/env python3
"""Profile completeness and value quality of COES central technical-sheet CSVs.

Coverage is based on non-missing source values, not merely on the existence of
a property row in a ficha. Literal zero is a reported value; blank cells,
dashes and common missing-value tokens are not.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

MISSING_TOKENS = {
    "", "-", "—", "–", "na", "n/a", "n.a.", "none", "null", "s/d", "sin dato"
}
VARIABLE_KEY_RE = re.compile(r"^p\d+_")


def read_csv(path: Path) -> tuple[list[dict[str, str]], list[str]]:
    if not path.is_file():
        raise FileNotFoundError(f"No existe el archivo requerido: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            raise ValueError(f"El CSV no tiene encabezados: {path}")
        return list(reader), list(reader.fieldnames)


def parse_json_list(value: str | None) -> list[str]:
    if not value:
        return []
    try:
        decoded = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return [value] if value.strip() else []
    if isinstance(decoded, list):
        return [str(item) for item in decoded if item is not None and str(item).strip()]
    if decoded is None:
        return []
    return [str(decoded)]


def is_missing(value: Any) -> bool:
    return value is None or str(value).strip().casefold() in MISSING_TOKENS


def numeric_candidate(value: Any) -> float | None:
    """Parse only unambiguous scalar numeric strings; do not infer dates/ranges."""
    if is_missing(value):
        return None
    text = str(value).strip().replace(" ", "")
    if "," in text and "." in text:
        return None
    text = text.replace(",", ".")
    if not re.fullmatch(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", text):
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def coverage_band(coverage_pct: float) -> str:
    if coverage_pct >= 100.0:
        return "COMPLETE"
    if coverage_pct >= 90.0:
        return "HIGH"
    if coverage_pct >= 70.0:
        return "MODERATE"
    if coverage_pct >= 30.0:
        return "LOW"
    if coverage_pct > 0.0:
        return "SPARSE"
    return "NO_DATA"


def section_group(section_paths: list[str]) -> str:
    if not section_paths:
        return "UNCLASSIFIED"
    first = section_paths[0].split(" > ", maxsplit=1)[0].strip().upper()
    if "GENERALES" in first:
        return "GENERAL"
    if "CENTRAL" in first:
        return "CENTRAL"
    if "HIDRAUL" in first:
        return "HYDRAULIC"
    if "ELECTR" in first:
        return "ELECTRICAL"
    return "OTHER"


def build_coverage_profile(
    wide_rows: list[dict[str, str]],
    wide_columns: list[str],
    dictionary_rows: list[dict[str, str]],
    expected_centrals: int | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if not wide_rows:
        raise ValueError("El CSV ancho no contiene centrales.")
    if "central_id" not in wide_columns:
        raise ValueError("El CSV ancho no contiene la columna central_id.")

    variable_keys = [name for name in wide_columns if VARIABLE_KEY_RE.match(name)]
    if not variable_keys:
        raise ValueError("No se encontraron columnas de variables COES con patrón p<id>_.")

    ids = [row.get("central_id", "").strip() for row in wide_rows]
    valid_ids = [value for value in ids if value]
    id_counts = Counter(valid_ids)
    duplicate_ids = sorted(key for key, count in id_counts.items() if count > 1)

    metadata = {row.get("field_key", ""): row for row in dictionary_rows}
    output_rows: list[dict[str, Any]] = []
    for key in variable_keys:
        values = [row.get(key, "") for row in wide_rows]
        observed = [str(value).strip() for value in values if not is_missing(value)]
        numeric_values = [
            parsed for value in observed
            if (parsed := numeric_candidate(value)) is not None
        ]
        text_count = len(observed) - len(numeric_values)
        zero_count = sum(value == 0.0 for value in numeric_values)
        missing_count = len(wide_rows) - len(observed)
        coverage_pct = 100.0 * len(observed) / len(wide_rows)

        meta = metadata.get(key, {})
        labels = parse_json_list(meta.get("field_labels"))
        sections = parse_json_list(meta.get("section_paths"))
        units = parse_json_list(meta.get("declared_units"))
        output_rows.append({
            "field_key": key,
            "property_id": meta.get("property_id", ""),
            "variable_label": " | ".join(labels),
            "section_group": section_group(sections),
            "section_paths": " | ".join(sections),
            "declared_units": " | ".join(units),
            "n_centrals": len(wide_rows),
            "n_nonmissing": len(observed),
            "n_missing": missing_count,
            "coverage_pct": round(coverage_pct, 2),
            "coverage_band": coverage_band(coverage_pct),
            "n_numeric_candidates": len(numeric_values),
            "n_text_values": text_count,
            "n_zero_values": zero_count,
            "n_unique_nonmissing": len(set(observed)),
            "numeric_min_candidate": min(numeric_values) if numeric_values else None,
            "numeric_max_candidate": max(numeric_values) if numeric_values else None,
            "n_centrals_with_property": meta.get("n_centrals_with_property", ""),
            "model_role": "STATIC_CANDIDATE_REQUIRES_ENGINEERING_REVIEW",
        })

    output_rows.sort(
        key=lambda row: (
            -float(row["coverage_pct"]),
            str(row["section_group"]),
            str(row["field_key"]),
        )
    )

    summary = {
        "source": "COES SICOES central technical-sheet wide CSV",
        "central_rows": len(wide_rows),
        "expected_centrals": expected_centrals,
        "population_status": (
            "MATCHES_EXPECTED"
            if expected_centrals is None or len(wide_rows) == expected_centrals
            else "ROW_COUNT_MISMATCH"
        ),
        "central_id_nonempty": len(valid_ids),
        "central_id_unique": len(id_counts),
        "duplicate_central_ids": duplicate_ids,
        "technical_variables": len(variable_keys),
        "coverage_bands": dict(Counter(row["coverage_band"] for row in output_rows)),
        "variables_with_100pct_coverage": sum(
            row["coverage_pct"] == 100.0 for row in output_rows
        ),
        "variables_with_zero_values": sum(row["n_zero_values"] > 0 for row in output_rows),
        "variables_with_mixed_numeric_and_text": sum(
            row["n_numeric_candidates"] > 0 and row["n_text_values"] > 0
            for row in output_rows
        ),
        "note": (
            "Coverage excludes blanks, dashes and common missing-value tokens. "
            "Literal zero is counted as an observed value. Numeric parsing is a "
            "candidate only and does not approve engineering semantics or model use."
        ),
        "outputs": [
            "coes_hydro_central_ficha_coverage.csv",
            "coes_hydro_central_ficha_profile_summary.json",
        ],
    }
    return output_rows, summary


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        raise ValueError(f"No hay filas para escribir: {path}")
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def profile_files(
    input_dir: Path,
    output_dir: Path,
    expected_centrals: int | None = 77,
) -> dict[str, Any]:
    wide_path = input_dir / "coes_hydro_central_ficha_wide.csv"
    dictionary_path = input_dir / "coes_hydro_central_ficha_dictionary.csv"
    wide_rows, wide_columns = read_csv(wide_path)
    dictionary_rows, _ = read_csv(dictionary_path)
    coverage_rows, summary = build_coverage_profile(
        wide_rows, wide_columns, dictionary_rows, expected_centrals=expected_centrals
    )
    if summary["duplicate_central_ids"]:
        summary["population_status"] = "DUPLICATE_CENTRAL_IDS"
    write_csv(output_dir / "coes_hydro_central_ficha_coverage.csv", coverage_rows)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "coes_hydro_central_ficha_profile_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path("data/interim/coes/technical_sheets"),
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/interim/coes/technical_sheets"),
    )
    parser.add_argument("--expected-centrals", type=int, default=77)
    args = parser.parse_args()
    summary = profile_files(args.input_dir, args.output_dir, args.expected_centrals)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["population_status"] == "MATCHES_EXPECTED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
