"""Screen COES Silver candidate series by coverage and data-quality dimensions.

This module does not promote source identities, interpret zero runs as outages,
apply arbitrary eligibility thresholds, derive energy, or authorize training.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd

DAILY_REQUIRED = {
    "source_series_id",
    "source_series_label_candidate",
    "operating_date_candidate",
    "interval_rows_present",
    "duplicate_interval_timestamps",
    "nonstandard_cadence_intervals",
    "valid_numeric_intervals",
    "missing_intervals",
    "non_numeric_intervals",
    "non_finite_intervals",
    "zero_intervals",
    "positive_intervals",
    "negative_intervals",
    "zero_run_threshold_events",
    "intervals_before_first_positive_candidate",
    "complete_96_unique_regular_valid_intervals",
    "complete_zero_day",
    "zero_share_review_flag",
    "zero_run_review_flag",
    "pre_first_positive_candidate",
}
CATALOG_REQUIRED = {
    "source_series_id",
    "source_series_label_candidate",
    "source_column_mappings",
    "first_positive_date_candidate",
    "identity_status",
    "crosswalk_status",
    "official_operation_start_status",
}
ZERO_RUN_REQUIRED = {"source_series_id", "duration_minutes"}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _as_bool(series: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(series):
        return series.fillna(False)
    return series.astype("string").str.strip().str.casefold().isin(
        {"true", "1", "yes", "y"}
    )


def _as_numeric(frame: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    for name in columns:
        frame[name] = pd.to_numeric(frame[name], errors="coerce").fillna(0)
    return frame


def _mapping_count(value: Any) -> int:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return 0
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
    except (json.JSONDecodeError, TypeError):
        return 0
    return len(parsed) if isinstance(parsed, list) else 0


def build_series_screening(
    silver_dir: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    """Build multi-axis series screening tables from the COES Silver products."""
    silver = Path(silver_dir).expanduser().resolve()
    output = Path(output_dir).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)

    repository_root = Path(__file__).resolve().parents[3]
    paths = {
        "daily_quality": silver / "silver_coes_daily_quality.csv",
        "series_catalog": silver / "silver_coes_series_catalog.csv",
        "zero_runs": silver / "silver_coes_zero_runs_ge_threshold.csv",
        "silver_manifest": silver / "silver_manifest.json",
        "builder_module": Path(__file__).resolve(),
        "builder_cli": repository_root / "scripts/analyze_coes_series_readiness.py",
    }
    missing_files = [name for name, path in paths.items() if not path.is_file()]
    if missing_files:
        raise FileNotFoundError(
            "Missing Silver input(s): " + ", ".join(missing_files)
        )

    manifest = json.loads(paths["silver_manifest"].read_text(encoding="utf-8"))
    if manifest.get("daily_energy_derived") is not False:
        raise ValueError("Unexpected Silver contract: daily_energy_derived must be false.")
    if manifest.get("training_authorized") is not False:
        raise ValueError("Unexpected Silver contract: training_authorized must be false.")

    daily = pd.read_csv(paths["daily_quality"], low_memory=False)
    catalog = pd.read_csv(paths["series_catalog"], low_memory=False)
    zero_runs = pd.read_csv(paths["zero_runs"], low_memory=False)

    for name, frame, required in (
        ("daily_quality", daily, DAILY_REQUIRED),
        ("series_catalog", catalog, CATALOG_REQUIRED),
        ("zero_runs", zero_runs, ZERO_RUN_REQUIRED),
    ):
        absent = sorted(required - set(frame.columns))
        if absent:
            raise ValueError(f"{name} missing required columns: {absent}")

    if catalog["source_series_id"].duplicated().any():
        raise ValueError("Series catalog contains duplicate source_series_id values.")
    duplicate_daily_keys = int(
        daily.duplicated(["source_series_id", "operating_date_candidate"]).sum()
    )
    catalog_ids = set(catalog["source_series_id"].dropna().astype(str))
    unknown_daily_ids = sorted(set(daily["source_series_id"].dropna().astype(str)) - catalog_ids)
    unknown_zero_run_ids = sorted(
        set(zero_runs["source_series_id"].dropna().astype(str)) - catalog_ids
    )
    if unknown_daily_ids or unknown_zero_run_ids:
        raise ValueError(
            "Silver QA contains series IDs absent from catalog: "
            f"daily={unknown_daily_ids[:10]}, zero_runs={unknown_zero_run_ids[:10]}"
        )
    if duplicate_daily_keys:
        raise ValueError(
            f"Daily quality contains {duplicate_daily_keys} duplicate series/date rows; "
            "screening would inflate coverage statistics."
        )

    bool_daily = [
        "complete_96_unique_regular_valid_intervals",
        "complete_zero_day",
        "zero_share_review_flag",
        "zero_run_review_flag",
        "pre_first_positive_candidate",
    ]
    for column in bool_daily:
        daily[column] = _as_bool(daily[column])

    numeric_columns = [
        "interval_rows_present",
        "duplicate_interval_timestamps",
        "nonstandard_cadence_intervals",
        "valid_numeric_intervals",
        "missing_intervals",
        "non_numeric_intervals",
        "non_finite_intervals",
        "zero_intervals",
        "positive_intervals",
        "negative_intervals",
        "zero_run_threshold_events",
        "intervals_before_first_positive_candidate",
    ]
    daily = _as_numeric(daily, numeric_columns)
    daily["operating_date_candidate"] = pd.to_datetime(
        daily["operating_date_candidate"], errors="coerce"
    )
    if daily["operating_date_candidate"].isna().any():
        raise ValueError("Daily quality contains invalid operating_date_candidate values.")
    daily["calendar_year_candidate"] = daily["operating_date_candidate"].dt.year
    daily["has_any_numeric_observation"] = daily["valid_numeric_intervals"].gt(0)
    daily["has_positive_observation"] = daily["positive_intervals"].gt(0)
    daily["has_negative_review"] = daily["negative_intervals"].gt(0)
    daily["has_missing_or_invalid_cell"] = (
        daily[["missing_intervals", "non_numeric_intervals", "non_finite_intervals"]]
        .sum(axis=1)
        .gt(0)
    )

    aggregations: dict[str, tuple[str, str]] = {
        "profiled_days": ("operating_date_candidate", "size"),
        "first_profile_date": ("operating_date_candidate", "min"),
        "last_profile_date": ("operating_date_candidate", "max"),
        "complete_days": ("complete_96_unique_regular_valid_intervals", "sum"),
        "complete_zero_days": ("complete_zero_day", "sum"),
        "positive_observation_days": ("has_positive_observation", "sum"),
        "days_with_any_numeric_observation": ("has_any_numeric_observation", "sum"),
        "days_with_negative_review": ("has_negative_review", "sum"),
        "days_with_missing_or_invalid_cells": ("has_missing_or_invalid_cell", "sum"),
        "days_with_incomplete_96_interval_rule": (
            "complete_96_unique_regular_valid_intervals", lambda values: (~values).sum()
        ),
        "days_with_missing_timestamp_rows": (
            "interval_rows_present", lambda values: values.lt(96).sum()
        ),
        "days_with_timestamp_anomaly": (
            "duplicate_interval_timestamps", lambda values: values.gt(0).sum()
        ),
        "days_with_zero_share_flag": ("zero_share_review_flag", "sum"),
        "days_with_zero_run_flag": ("zero_run_review_flag", "sum"),
        "days_before_first_positive_candidate": ("pre_first_positive_candidate", "sum"),
        "interval_rows_present": ("interval_rows_present", "sum"),
        "duplicate_interval_timestamps": ("duplicate_interval_timestamps", "sum"),
        "nonstandard_cadence_intervals": ("nonstandard_cadence_intervals", "sum"),
        "numeric_intervals": ("valid_numeric_intervals", "sum"),
        "missing_intervals": ("missing_intervals", "sum"),
        "non_numeric_intervals": ("non_numeric_intervals", "sum"),
        "non_finite_intervals": ("non_finite_intervals", "sum"),
        "zero_intervals": ("zero_intervals", "sum"),
        "positive_intervals": ("positive_intervals", "sum"),
        "negative_intervals": ("negative_intervals", "sum"),
        "zero_run_threshold_events": ("zero_run_threshold_events", "sum"),
        "intervals_before_first_positive_candidate": (
            "intervals_before_first_positive_candidate", "sum"
        ),
    }
    grouped = daily.groupby("source_series_id", sort=False).agg(**aggregations).reset_index()
    grouped["calendar_span_days"] = (
        grouped["last_profile_date"] - grouped["first_profile_date"]
    ).dt.days + 1
    grouped["unprofiled_calendar_days_within_span"] = (
        grouped["calendar_span_days"] - grouped["profiled_days"]
    ).clip(lower=0)
    grouped["complete_day_share"] = (
        grouped["complete_days"] / grouped["profiled_days"].replace(0, pd.NA)
    ).fillna(0.0)
    grouped["numeric_interval_coverage_ratio"] = (
        grouped["numeric_intervals"] / (grouped["profiled_days"] * 96).replace(0, pd.NA)
    ).fillna(0.0)
    grouped["negative_review_interval_share"] = (
        grouped["negative_intervals"] / grouped["numeric_intervals"].replace(0, pd.NA)
    ).fillna(0.0)
    grouped["zero_share_of_numeric_intervals"] = (
        grouped["zero_intervals"] / grouped["numeric_intervals"].replace(0, pd.NA)
    ).fillna(0.0)

    catalog_columns = [
        "source_series_id",
        "source_series_label_candidate",
        "source_column_mappings",
        "first_positive_date_candidate",
        "identity_status",
        "crosswalk_status",
        "official_operation_start_status",
    ]
    catalog_view = catalog[catalog_columns].copy()
    catalog_view["source_column_mapping_count"] = catalog_view[
        "source_column_mappings"
    ].map(_mapping_count)
    catalog_view = catalog_view.drop(columns=["source_column_mappings"])

    if zero_runs.empty:
        zero_summary = pd.DataFrame(
            columns=[
                "source_series_id", "zero_run_events_at_least_threshold",
                "zero_run_total_minutes_at_least_threshold",
                "zero_run_max_minutes_at_least_threshold",
            ]
        )
    else:
        zero_runs["duration_minutes"] = pd.to_numeric(
            zero_runs["duration_minutes"], errors="coerce"
        ).fillna(0)
        zero_summary = zero_runs.groupby("source_series_id", as_index=False).agg(
            zero_run_events_at_least_threshold=("duration_minutes", "size"),
            zero_run_total_minutes_at_least_threshold=("duration_minutes", "sum"),
            zero_run_max_minutes_at_least_threshold=("duration_minutes", "max"),
        )

    screening = catalog_view.merge(
        grouped, on="source_series_id", how="left", validate="one_to_one"
    )
    screening = screening.merge(
        zero_summary, on="source_series_id", how="left", validate="one_to_one"
    )
    fill_zero = [
        "profiled_days", "complete_days", "complete_zero_days",
        "positive_observation_days", "days_with_any_numeric_observation",
        "days_with_negative_review", "days_with_missing_or_invalid_cells",
        "days_with_incomplete_96_interval_rule", "days_with_missing_timestamp_rows",
        "days_with_timestamp_anomaly", "days_with_zero_share_flag", "days_with_zero_run_flag",
        "days_before_first_positive_candidate", "interval_rows_present",
        "duplicate_interval_timestamps", "nonstandard_cadence_intervals",
        "numeric_intervals", "missing_intervals", "non_numeric_intervals",
        "non_finite_intervals", "zero_intervals", "positive_intervals",
        "negative_intervals", "zero_run_threshold_events",
        "intervals_before_first_positive_candidate", "calendar_span_days",
        "unprofiled_calendar_days_within_span", "zero_run_events_at_least_threshold",
        "zero_run_total_minutes_at_least_threshold", "zero_run_max_minutes_at_least_threshold",
    ]
    for column in fill_zero:
        if column in screening:
            screening[column] = pd.to_numeric(screening[column], errors="coerce").fillna(0)
    for column in [
        "complete_day_share", "numeric_interval_coverage_ratio",
        "negative_review_interval_share", "zero_share_of_numeric_intervals",
    ]:
        screening[column] = pd.to_numeric(screening[column], errors="coerce").fillna(0.0)

    # Independent ranks are reported; no opaque weighted score or eligibility cutoff.
    screening["rank_complete_days"] = screening["complete_days"].rank(
        method="min", ascending=False
    ).astype(int)
    screening["rank_complete_day_share"] = screening["complete_day_share"].rank(
        method="min", ascending=False
    ).astype(int)
    screening["rank_numeric_interval_coverage"] = screening[
        "numeric_interval_coverage_ratio"
    ].rank(method="min", ascending=False).astype(int)
    screening["rank_positive_observation_days"] = screening[
        "positive_observation_days"
    ].rank(method="min", ascending=False).astype(int)

    screening["has_negative_review"] = screening["negative_intervals"].gt(0)
    screening["has_missing_cells"] = screening[
        ["missing_intervals", "non_numeric_intervals", "non_finite_intervals"]
    ].sum(axis=1).gt(0)
    screening["has_incomplete_days"] = screening[
        "days_with_incomplete_96_interval_rule"
    ].gt(0)
    screening["has_timestamp_anomaly"] = (
        screening["duplicate_interval_timestamps"].gt(0)
        | screening["nonstandard_cadence_intervals"].gt(0)
    )
    screening["has_zero_run_review"] = screening[
        "zero_run_events_at_least_threshold"
    ].gt(0)
    screening["has_pre_first_positive_period"] = screening[
        "days_before_first_positive_candidate"
    ].gt(0)
    screening["has_no_positive_observations"] = screening[
        "positive_intervals"
    ].eq(0)
    screening["screening_note"] = (
        "CANDIDATE_ONLY_REQUIRES_IDENTITY_AND_METROLOGICAL_VALIDATION"
    )
    screening = screening.sort_values(
        [
            "rank_complete_days",
            "rank_complete_day_share",
            "rank_numeric_interval_coverage",
            "source_series_id",
        ],
        kind="stable",
    ).reset_index(drop=True)
    screening.insert(0, "screening_order_by_coverage", range(1, len(screening) + 1))

    yearly = daily.groupby(
        ["source_series_id", "source_series_label_candidate", "calendar_year_candidate"],
        as_index=False,
    ).agg(
        profiled_days=("operating_date_candidate", "size"),
        complete_days=("complete_96_unique_regular_valid_intervals", "sum"),
        positive_observation_days=("has_positive_observation", "sum"),
        complete_zero_days=("complete_zero_day", "sum"),
        numeric_intervals=("valid_numeric_intervals", "sum"),
        missing_intervals=("missing_intervals", "sum"),
        non_numeric_intervals=("non_numeric_intervals", "sum"),
        non_finite_intervals=("non_finite_intervals", "sum"),
        zero_intervals=("zero_intervals", "sum"),
        positive_intervals=("positive_intervals", "sum"),
        negative_intervals=("negative_intervals", "sum"),
    )
    yearly["complete_day_share"] = (
        yearly["complete_days"] / yearly["profiled_days"].replace(0, pd.NA)
    ).fillna(0.0)
    yearly["numeric_interval_coverage_ratio"] = (
        yearly["numeric_intervals"] / (yearly["profiled_days"] * 96).replace(0, pd.NA)
    ).fillna(0.0)
    yearly = yearly.sort_values(
        ["source_series_id", "calendar_year_candidate"], kind="stable"
    )

    review_columns = [
        "screening_order_by_coverage", "source_series_id",
        "source_series_label_candidate", "first_positive_date_candidate",
        "profiled_days", "complete_days", "complete_day_share",
        "numeric_interval_coverage_ratio", "missing_intervals",
        "non_numeric_intervals", "non_finite_intervals", "negative_intervals",
        "zero_intervals", "positive_intervals", "zero_run_events_at_least_threshold",
        "zero_run_max_minutes_at_least_threshold", "has_negative_review",
        "has_missing_cells", "has_incomplete_days", "has_timestamp_anomaly",
        "has_zero_run_review", "has_pre_first_positive_period",
        "has_no_positive_observations", "identity_status", "crosswalk_status",
    ]
    review_queue = screening.loc[
        screening[
            ["has_negative_review", "has_missing_cells", "has_incomplete_days",
             "has_timestamp_anomaly", "has_zero_run_review",
             "has_pre_first_positive_period", "has_no_positive_observations"]
        ].any(axis=1),
        review_columns,
    ].copy()

    output_files = {
        "screening": output / "coes_series_screening.csv",
        "yearly": output / "coes_series_yearly_coverage.csv",
        "review_queue": output / "coes_series_review_queue.csv",
    }
    screening.to_csv(output_files["screening"], index=False)
    yearly.to_csv(output_files["yearly"], index=False)
    review_queue.to_csv(output_files["review_queue"], index=False)

    summary: dict[str, Any] = {
        "dataset_id": "P02_COES_CANDIDATE_SERIES_SCREENING",
        "status": "SCREENED_CANDIDATES_NOT_PROMOTED",
        "source_silver_manifest_sha256": _sha256(paths["silver_manifest"]),
        "input_files": {
            name: {"path": path.name, "bytes": path.stat().st_size, "sha256": _sha256(path)}
            for name, path in paths.items()
        },
        "candidate_series_count": int(len(screening)),
        "daily_quality_rows": int(len(daily)),
        "duplicate_series_date_rows": duplicate_daily_keys,
        "series_with_at_least_one_complete_day": int(screening["complete_days"].gt(0).sum()),
        "series_with_zero_complete_days": int(screening["complete_days"].eq(0).sum()),
        "series_with_no_positive_observations": int(
            screening["has_no_positive_observations"].sum()
        ),
        "series_with_negative_review": int(screening["has_negative_review"].sum()),
        "series_with_missing_or_invalid_cells": int(screening["has_missing_cells"].sum()),
        "series_with_incomplete_days": int(screening["has_incomplete_days"].sum()),
        "series_with_timestamp_anomaly": int(screening["has_timestamp_anomaly"].sum()),
        "series_with_zero_run_review": int(screening["has_zero_run_review"].sum()),
        "series_with_pre_first_positive_period": int(
            screening["has_pre_first_positive_period"].sum()
        ),
        "total_complete_days_across_series": int(screening["complete_days"].sum()),
        "total_profiled_series_days": int(screening["profiled_days"].sum()),
        "training_authorized": False,
        "gold_authorized": False,
        "series_identity": "UNVERIFIED_CANDIDATE_HEADERS_ONLY",
        "zero_policy": "PRESERVED; ZERO_RUNS_ARE_REVIEW_FLAGS_NOT_EXCLUSIONS",
        "negative_policy": "PRESERVED; NEGATIVES_ARE_REVIEW_FLAGS",
        "eligibility_policy": "NO_ARBITRARY_CUTOFF_OR_COMPOSITE_SCORE",
        "outputs": {},
        "limitations": [
            "Ranks describe coverage and data-quality dimensions, not verified plant suitability.",
            "Zero runs may be real operating states; they are not treated as invalid.",
            "Numerically complete days may still contain negative values flagged for review.",
            "Candidate series labels do not establish company, plant, unit or meter identity.",
            "Daily date assignment remains provisional pending COES timestamp semantics.",
            "No MWh/day target is derived and no model training is authorized.",
        ],
    }
    for key, path in output_files.items():
        summary["outputs"][key] = {
            "path": path.name,
            "bytes": path.stat().st_size,
            "sha256": _sha256(path),
        }
    summary_path = output / "coes_series_screening_manifest.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary
