"""Validate and version static unit attributes without inventing identities."""
from __future__ import annotations

import pandas as pd

def _all_timezone_aware(values: pd.Series) -> bool:
    try:
        return bool(values.notna().all()) and all(pd.Timestamp(value).tzinfo is not None for value in values)
    except (TypeError, ValueError):
        return False


REQUIRED = {
    "company_id", "plant_id", "unit_id", "attribute", "value", "unit",
    "source_ref", "reference_date", "available_at", "valid_from", "valid_to",
    "confidence", "validation_status",
}


def validate_static_dimension(frame: pd.DataFrame) -> pd.DataFrame:
    missing = REQUIRED - set(frame.columns)
    if missing:
        raise ValueError(f"Static dimension missing columns: {sorted(missing)}")
    result = frame.copy()
    verified = result["validation_status"].astype(str).str.upper().eq("VERIFIED")
    required_text = [
        "company_id", "plant_id", "unit_id", "attribute", "unit",
        "source_ref", "confidence", "value",
    ]
    for column in required_text:
        result[column] = result[column].astype("string")
        verified &= result[column].notna() & result[column].str.strip().ne("")
    availability_is_aware = _all_timezone_aware(result["available_at"])
    result["available_at"] = pd.to_datetime(result["available_at"], utc=True, errors="coerce")
    if not availability_is_aware:
        verified &= False
    result["reference_date"] = pd.to_datetime(result["reference_date"], errors="coerce")
    result["valid_from"] = pd.to_datetime(result["valid_from"], errors="coerce")
    result["valid_to"] = pd.to_datetime(result["valid_to"], errors="coerce")
    verified &= result["available_at"].notna()
    verified &= result["reference_date"].notna()
    verified &= result["valid_from"].notna() & result["valid_to"].notna()
    verified &= result["valid_from"].le(result["valid_to"])
    result["attribute_verified"] = verified
    return result
