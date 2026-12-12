"""Build a reproducible audit and prioritization of COES candidate series."""
from __future__ import annotations

import calendar
import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_csv(path: Path, required: set[str]) -> pd.DataFrame:
    if not path.is_file():
        raise FileNotFoundError(f"No existe el insumo requerido: {path}")
    frame = pd.read_csv(path, low_memory=False)
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"{path.name}: faltan columnas requeridas: {missing}")
    return frame


def _cohort_assignment(screening: pd.DataFrame) -> pd.Series:
    labels = screening["source_series_label_candidate"].fillna("").astype(str).str.strip()
    duplicate = labels.ne("") & labels.duplicated(keep=False)
    bess = labels.str.contains("BESS", case=False, regex=False)
    full_span = (
        screening["first_profile_date"].astype(str).eq("2018-01-01")
        & screening["last_profile_date"].astype(str).eq("2026-10-31")
        & pd.to_numeric(screening["profiled_days"], errors="coerce").eq(3226)
    )
    complete = (
        pd.to_numeric(screening["complete_days"], errors="coerce").eq(3226)
        & pd.to_numeric(screening["complete_day_share"], errors="coerce").ge(1.0 - 1e-12)
        & pd.to_numeric(screening["negative_intervals"], errors="coerce").fillna(0).eq(0)
    )
    result = pd.Series("B_PARTIAL_HISTORY", index=screening.index, dtype="object")
    result.loc[full_span & ~duplicate & ~bess & complete] = "A1_FULL_SPAN_COMPLETE"
    result.loc[full_span & ~duplicate & ~bess & ~complete] = "A2_FULL_SPAN_WITH_GAPS"
    result.loc[duplicate] = "X_DUPLICATE_HEADER_IDENTITY"
    result.loc[bess] = "X_BESS_SIGNED_POWER"
    return result


def _recommended_action(cohort: str) -> str:
    return {
        "A1_FULL_SPAN_COMPLETE": "Priorizar el cruce COES de central/unidad/medidor; investigar igualmente los ceros prolongados",
        "A2_FULL_SPAN_WITH_GAPS": "Cruzar identidad primero; localizar días ausentes y evaluar continuidad por tramo antes de modelar",
        "B_PARTIAL_HISTORY": "Resolver fecha de entrada/salida y causa de cobertura parcial; no comparar directamente con cohortes completas",
        "X_DUPLICATE_HEADER_IDENTITY": "Resolver qué columna/ocurrencia es cada serie; no fusionar registros con el mismo rótulo",
        "X_BESS_SIGNED_POWER": "Separar del universo hidroeléctrico; verificar clasificación tecnológica y semántica de potencia bidireccional",
    }[cohort]


def _markdown_table(frame: pd.DataFrame) -> str:
    columns = [str(column) for column in frame.columns]
    rows = [[str(value) for value in row] for row in frame.itertuples(index=False, name=None)]
    widths = [max([len(columns[i]), *(len(row[i]) for row in rows)]) for i in range(len(columns))]
    header = "| " + " | ".join(columns[i].ljust(widths[i]) for i in range(len(columns))) + " |"
    separator = "| " + " | ".join("-" * widths[i] for i in range(len(columns))) + " |"
    body = ["| " + " | ".join(row[i].ljust(widths[i]) for i in range(len(columns))) + " |" for row in rows]
    return "\n".join([header, separator, *body])


def build_coes_series_audit(
    screening_dir: str | Path,
    crosswalk_path: str | Path,
    output_dir: str | Path,
    *,
    snapshot_date: str = "2026-12-08",
) -> dict[str, Any]:
    screening_dir, crosswalk_path, output_dir = Path(screening_dir), Path(crosswalk_path), Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    screening_path = screening_dir / "coes_series_screening.csv"
    yearly_path = screening_dir / "coes_series_yearly_coverage.csv"
    review_queue_path = screening_dir / "coes_series_review_queue.csv"
    source_manifest_path = screening_dir / "coes_series_screening_manifest.json"

    screening_required = {
        "source_series_id", "source_series_label_candidate", "first_profile_date", "last_profile_date",
        "profiled_days", "complete_days", "complete_day_share", "negative_intervals",
        "zero_run_max_minutes_at_least_threshold", "zero_run_events_at_least_threshold",
        "zero_run_total_minutes_at_least_threshold", "source_column_mapping_count",
        "screening_order_by_coverage", "identity_status", "crosswalk_status",
        "official_operation_start_status", "first_positive_date_candidate",
        "days_before_first_positive_candidate", "days_with_missing_or_invalid_cells",
        "days_with_incomplete_96_interval_rule", "days_with_zero_run_flag",
        "days_with_zero_share_flag", "days_with_timestamp_anomaly", "has_negative_review",
        "has_missing_cells", "has_incomplete_days", "has_timestamp_anomaly",
        "has_zero_run_review", "has_pre_first_positive_period", "screening_note",
        "numeric_intervals", "missing_intervals", "non_numeric_intervals",
        "non_finite_intervals", "positive_intervals", "zero_intervals",
        "zero_share_of_numeric_intervals",
    }
    yearly_required = {
        "calendar_year_candidate", "source_series_id", "source_series_label_candidate",
        "profiled_days", "complete_days", "complete_day_share", "numeric_interval_coverage_ratio",
        "missing_intervals", "negative_intervals", "zero_intervals", "positive_intervals",
    }
    crosswalk_required = {"candidate_group", "screening_rows", "screening_result", "COES_evidence", "assessment", "source_url"}
    screening = _read_csv(screening_path, screening_required)
    yearly = _read_csv(yearly_path, yearly_required)
    crosswalk = _read_csv(crosswalk_path, crosswalk_required)

    if screening["source_series_id"].duplicated().any():
        raise ValueError("coes_series_screening.csv contiene source_series_id duplicados.")
    if yearly.duplicated(["source_series_id", "calendar_year_candidate"]).any():
        raise ValueError("La cobertura anual contiene pares serie-año duplicados.")
    if not set(yearly["source_series_id"].astype(str)).issubset(set(screening["source_series_id"].astype(str))):
        raise ValueError("La cobertura anual contiene series ausentes del screening.")

    priority = screening.copy()
    priority["review_cohort"] = _cohort_assignment(priority)
    priority["zero_run_max_days"] = pd.to_numeric(
        priority["zero_run_max_minutes_at_least_threshold"], errors="coerce"
    ).div(1440.0).round(2)
    priority["recommended_next_action"] = priority["review_cohort"].map(_recommended_action)
    priority = priority.sort_values(["screening_order_by_coverage", "source_series_id"], kind="stable").reset_index(drop=True)

    expected_cohorts = {
        "B_PARTIAL_HISTORY": 103,
        "A1_FULL_SPAN_COMPLETE": 93,
        "A2_FULL_SPAN_WITH_GAPS": 28,
        "X_DUPLICATE_HEADER_IDENTITY": 4,
        "X_BESS_SIGNED_POWER": 2,
    }
    cohort_counts = {str(k): int(v) for k, v in priority["review_cohort"].value_counts().items()}
    if len(priority) != 230 or cohort_counts != expected_cohorts:
        raise ValueError(f"El snapshot cambió respecto a la auditoría 2026-12-08: {len(priority)} series, {cohort_counts}.")

    lookup = priority.set_index("source_series_id")["review_cohort"]
    annual = yearly.copy()
    annual["review_cohort"] = annual["source_series_id"].map(lookup)
    annual["source_column_mapping_count"] = annual["source_series_id"].map(
        priority.set_index("source_series_id")["source_column_mapping_count"]
    )
    annual["complete_day_share"] = pd.to_numeric(annual["complete_day_share"], errors="coerce")
    annual = annual.loc[annual["complete_day_share"] < 1.0 - 1e-12].copy()
    expected_days = annual["calendar_year_candidate"].astype(int).map(
        lambda year: 366 if calendar.isleap(year) else 365
    )
    annual["annual_gap_class"] = "YEAR_WITH_PARTIAL_DAILY_COVERAGE"
    full_year_zero = annual["profiled_days"].eq(expected_days) & annual["complete_days"].eq(0)
    annual.loc[full_year_zero, "annual_gap_class"] = "FULL_YEAR_WITH_ZERO_COMPLETE_DAYS"
    annual = annual.sort_values(
        ["calendar_year_candidate", "source_series_label_candidate", "source_series_id"], kind="stable"
    ).reset_index(drop=True)
    if len(annual) != 226:
        raise ValueError(f"Se esperaban 226 anomalías serie-año; se obtuvieron {len(annual)}.")

    a1 = priority.loc[priority["review_cohort"].eq("A1_FULL_SPAN_COMPLETE")].copy()
    duplicate_headers = priority.loc[priority["review_cohort"].eq("X_DUPLICATE_HEADER_IDENTITY")].copy()
    bess = priority.loc[priority["review_cohort"].eq("X_BESS_SIGNED_POWER")].copy()

    annual_summary = yearly.copy()
    annual_summary["calendar_year_candidate"] = annual_summary["calendar_year_candidate"].astype(int)
    annual_summary = annual_summary.groupby("calendar_year_candidate", as_index=False).agg(
        series_profiled=("source_series_id", "nunique"),
        series_with_incomplete_daily_coverage=("complete_day_share", lambda x: int((pd.to_numeric(x, errors="coerce") < 1.0 - 1e-12).sum())),
        series_with_zero_complete_days=("complete_days", lambda x: int((pd.to_numeric(x, errors="coerce") == 0).sum())),
    )
    annual_summary["year_note"] = annual_summary["calendar_year_candidate"].map(
        lambda year: "Partial year through 2026-10-31" if year == 2026 else "Full calendar year"
    )

    outputs = {
        "priority": output_dir / "P02_COES_series_prioritization.csv",
        "a1": output_dir / "P02_COES_A1_full_span_candidates.csv",
        "annual_anomalies": output_dir / "P02_COES_annual_coverage_anomalies.csv",
        "annual_summary": output_dir / "P02_COES_annual_coverage_summary.csv",
        "duplicate_headers": output_dir / "P02_COES_duplicate_header_candidates.csv",
        "bess_review": output_dir / "P02_COES_BESS_review.csv",
        "crosswalk": output_dir / "P02_COES_official_crosswalk_sample.csv",
    }
    frames = {
        "priority": priority, "a1": a1, "annual_anomalies": annual,
        "annual_summary": annual_summary, "duplicate_headers": duplicate_headers,
        "bess_review": bess, "crosswalk": crosswalk,
    }
    for key, frame in frames.items():
        frame.to_csv(outputs[key], index=False, encoding="utf-8-sig")

    counts_table = priority["review_cohort"].value_counts().rename_axis("Cohorte").reset_index(name="Series")
    zero_top = priority.sort_values("zero_run_max_days", ascending=False).head(7)
    report = [
        "# P02 — Auditoría de series candidatas COES",
        "",
        f"**Fecha del snapshot:** {snapshot_date}",
        "**Estado:** SCREENED_CANDIDATES_NOT_PROMOTED",
        "",
        "## Cohortes",
        _markdown_table(counts_table),
        "",
        "## Anomalías de cobertura anual",
        f"Se identificaron {len(annual)} registros serie-año con cobertura diaria incompleta entre {len(yearly)} perfiles anuales.",
        _markdown_table(annual_summary),
        "",
        "Un año sin días completos no equivale a generación cero. Debe verificarse contra Bronze.",
        "",
        "## BESS y valores negativos",
        f"Los dos candidatos BESS concentran {int(bess['negative_intervals'].sum()):,} intervalos negativos. Se mantienen separados y no se corrigen ni eliminan.",
        "",
        "## Colisiones de encabezado",
        f"Se mantienen {len(duplicate_headers)} IDs asociados a etiquetas duplicadas; no se fusionan.",
        "",
        "## Rachas de ceros más largas",
        _markdown_table(zero_top[["source_series_label_candidate", "zero_run_max_days", "zero_run_events_at_least_threshold"]]),
        "",
        "## Cruce COES documental preliminar",
        _markdown_table(crosswalk[["candidate_group", "assessment", "source_url"]]),
        "",
        "El cruce corrobora parcialmente centrales/empresas/unidades. No confirma identidad del medidor, unidad física, estadístico, timestamp ni frontera de medición.",
        "",
        "## Restricciones",
        "- No se deriva generation_energy_mwh.",
        "- No se convierte MW a MWh/día.",
        "- No se imputan días incompletos ni se sustituyen ceros.",
        "- No se habilita Gold ni entrenamiento.",
    ]
    report_path = output_dir / "P02_COES_series_review_report.md"
    report_path.write_text("\n".join(report) + "\n", encoding="utf-8")
    outputs["report"] = report_path

    repository_root = Path(__file__).resolve().parents[3]
    inputs = [screening_path, yearly_path, crosswalk_path]
    inputs.extend(p for p in (review_queue_path, source_manifest_path) if p.exists())
    inputs.extend([
        Path(__file__).resolve(),
        repository_root / "scripts/build_coes_series_audit.py",
    ])
    manifest = {
        "dataset_id": "P02_COES_SERIES_AUDIT",
        "snapshot_date": snapshot_date,
        "status": "SCREENED_CANDIDATES_NOT_PROMOTED",
        "candidate_series_count": int(len(priority)),
        "cohort_counts": expected_cohorts,
        "annual_profile_rows": int(len(yearly)),
        "annual_incomplete_rows": int(len(annual)),
        "series_with_negative_values": int((priority["negative_intervals"] > 0).sum()),
        "negative_intervals_total": int(priority["negative_intervals"].sum()),
        "zero_run_review_series": int(priority["has_zero_run_review"].sum()),
        "training_authorized": False,
        "gold_authorized": False,
        "series_identity": "UNVERIFIED_CANDIDATE_HEADERS_ONLY",
        "zero_policy": "PRESERVED; ZERO_RUNS_ARE_REVIEW_FLAGS_NOT_EXCLUSIONS",
        "negative_policy": "PRESERVED; BESS_CANDIDATES_SEPARATED_FOR_TECHNOLOGY_REVIEW",
        "limitations": [
            "Cohorts are descriptive work queues, not eligibility decisions.",
            "Annual coverage anomalies do not identify the cause of missing observations.",
            "The COES crosswalk is documentary corroboration, not official meter identity mapping.",
            "Daily energy target is not derived and model training is not authorized.",
        ],
        "input_files": {p.name: {"bytes": p.stat().st_size, "sha256": _sha256(p)} for p in inputs},
        "output_files": {p.name: {"bytes": p.stat().st_size, "sha256": _sha256(p)} for p in outputs.values()},
    }
    manifest_path = output_dir / "P02_COES_series_audit_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {**manifest, "output_dir": str(output_dir), "manifest_path": str(manifest_path)}
