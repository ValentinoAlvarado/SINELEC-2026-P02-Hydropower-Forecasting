#!/usr/bin/env python3
"""Assess COES central static attributes for a defensible hydropower model shortlist.

The script does not train models or authorize predictors. It joins the profile
CSV to the wide population, applies an explicit engineering rulebook, and
writes an auditable assessment plus a conditional-candidate shortlist.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

VARIABLE_KEY_RE = re.compile(r"^p\d+_")
MISSING_TOKENS = {"", "-", "—", "–", "na", "n/a", "n.a.", "none", "null", "s/d", "sin dato"}


def normalise(text: Any) -> str:
    value = unicodedata.normalize("NFKD", str(text or ""))
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", value).strip().casefold()


def read_csv(path: Path) -> tuple[list[dict[str, str]], list[str]]:
    if not path.is_file():
        raise FileNotFoundError(f"No existe el archivo requerido: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            raise ValueError(f"CSV sin encabezados: {path}")
        return list(reader), list(reader.fieldnames)


def is_missing(value: Any) -> bool:
    return value is None or str(value).strip().casefold() in MISSING_TOKENS


def parse_float(value: Any) -> float | None:
    if is_missing(value):
        return None
    text = str(value).strip().replace(" ", "")
    if "," in text and "." in text:
        return None
    text = text.replace(",", ".")
    if not re.fullmatch(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", text):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _has(label: str, *terms: str) -> bool:
    return any(term in label for term in terms)


def classify_variable(
    field_key: str,
    label_raw: str,
    section_group_raw: str,
    declared_units: str,
    coverage_pct: float,
    n_numeric: int,
    n_text: int,
    n_nonmissing: int,
) -> dict[str, str]:
    """Engineering rules: conservative by default; never approve by coverage alone."""
    label = normalise(label_raw or field_key.replace("_", " "))
    units = normalise(declared_units)
    section = normalise(section_group_raw)

    result = {
        "physical_group": "REQUIRES_CLASSIFICATION",
        "observed_data_type": "UNRESOLVED",
        "engineering_interpretation": "Revisar etiqueta, unidad y ficha fuente.",
        "physical_relevance": "UNASSESSED",
        "predictor_role": "NONE",
        "recommended_transformation": "No transformar hasta validar semántica y unidad.",
        "decision": "REQUIRES_ENGINEERING_REVIEW",
        "recommended_scope": "NOT_FOR_MODEL",
        "decision_reason": "No existe una regla de ingeniería suficientemente específica para clasificar esta propiedad.",
    }

    # Fields that identify entities or point to documents are not physical predictors.
    if _has(label, "nombre de empresa", "nombre de equipo", "empresa que opera", "reservorio de regulacion", "reservorio regulacion") and _has(label, "nombre", "empresa", "equipo"):
        result.update({
            "physical_group": "GENERAL_IDENTIFICATION" if section in {"general", "other", "unclassified"} else "HYDRAULIC_METADATA",
            "observed_data_type": "CATEGORICAL_METADATA",
            "engineering_interpretation": "Nombre o denominación de una entidad; no representa una magnitud física.",
            "physical_relevance": "INDIRECT",
            "predictor_role": "ENTITY_CROSSWALK_ONLY",
            "recommended_transformation": "Usar solo como clave para vincular catálogos oficiales; no codificar el nombre directamente como predictor.",
            "decision": "METADATA_ONLY",
            "recommended_scope": "JOIN_KEY_ONLY",
            "decision_reason": "Identificador nominal con riesgo de memorizar centrales u operadores; requiere un crosswalk si se necesita otra tabla física.",
        })
        return _apply_observed_type(result, n_numeric, n_text, n_nonmissing)

    if _has(label, "batimetr", "diagrama", "esquema hidraul", "caracteristicas tecnicas") or _has(units, "archivo"):
        result.update({
            "physical_group": "DOCUMENTATION",
            "observed_data_type": "DOCUMENT_REFERENCE",
            "engineering_interpretation": "Referencia o disponibilidad de un documento/adjunto técnico, no el contenido físico del documento.",
            "physical_relevance": "POTENTIALLY_HIGH_AFTER_EXTRACTION",
            "predictor_role": "DOCUMENT_PROVENANCE_ONLY",
            "recommended_transformation": "No usar el enlace o marcador como feature. Extraer y validar parámetros del documento por separado, conservando fuente y versión.",
            "decision": "METADATA_ONLY",
            "recommended_scope": "DOCUMENT_EXTRACTION_WORKSTREAM",
            "decision_reason": "El campo acredita documentación, pero no contiene por sí mismo batimetría, topología ni parámetros eléctricos cuantificados.",
        })
        return _apply_observed_type(result, n_numeric, n_text, n_nonmissing)

    if _has(label, "costo variable", "cvss"):
        result.update({
            "physical_group": "OPERATIONAL_ECONOMIC",
            "observed_data_type": "QUANTITATIVE_CONTINUOUS" if n_numeric else "MIXED_OR_TEXT",
            "engineering_interpretation": "Costo variable asociado a sólidos en suspensión; no es una magnitud directa de capacidad o energía.",
            "physical_relevance": "INDIRECT_OPERATIONAL",
            "predictor_role": "DISPATCH_OR_COST_EXPERIMENT_ONLY",
            "recommended_transformation": "Mantener separado; verificar unidad monetaria, vigencia, fórmula y su disponibilidad antes del origen.",
            "decision": "EXCLUDE_FROM_MODEL",
            "recommended_scope": "SEPARATE_DISPATCH_EXPERIMENT",
            "decision_reason": "Para el primer modelo de generación introduce una variable económica cuyo efecto está mediado por despacho y cuya semántica/vigencia no están verificadas.",
        })
        return _apply_observed_type(result, n_numeric, n_text, n_nonmissing)

    if _has(label, "fecha inicio de operacion comercial", "fecha de inicio"):
        result.update({
            "physical_group": "GENERAL_ASSET_METADATA",
            "observed_data_type": "DATE",
            "engineering_interpretation": "Fecha de inicio de operación comercial de la central.",
            "physical_relevance": "INDIRECT_ASSET_AGE",
            "predictor_role": "VERSIONED_STATIC_DERIVED",
            "recommended_transformation": "Validar formato y fecha oficial; derivar antigüedad a la fecha objetivo, no usar fecha cruda como categoría.",
            "decision": "CONDITIONAL_CANDIDATE" if n_nonmissing else "EXCLUDE_FROM_MODEL",
            "recommended_scope": "GLOBAL_AFTER_DATE_VALIDATION" if n_nonmissing and coverage_pct >= 70 else "NOT_FOR_MODEL",
            "decision_reason": "La antigüedad puede representar tecnología/modernización, pero la fecha debe ser válida, comparable y conocida en el origen.",
        })
        return _apply_observed_type(result, n_numeric, n_text, n_nonmissing)

    if _has(label, "numero de unidades", "turbina pelton", "turbina francis", "turbina kaplan", "turbina turgo", "turbina streamdiver"):
        result.update({
            "physical_group": "CENTRAL_CONFIGURATION",
            "observed_data_type": "QUANTITATIVE_DISCRETE",
            "engineering_interpretation": "Conteo de unidades o de unidades por tecnología de turbina.",
            "physical_relevance": "HIGH",
            "predictor_role": "STATIC_CONFIGURATION",
            "recommended_transformation": "Validar que los conteos por tipo sumen el total; mantener cero como conteo válido; considerar vector multi-hot o conteos por tecnología.",
            "decision": "CONDITIONAL_CANDIDATE" if n_nonmissing and coverage_pct >= 70 else "REQUIRES_ENGINEERING_REVIEW" if n_nonmissing else "EXCLUDE_FROM_MODEL",
            "recommended_scope": "GLOBAL_AFTER_COUNT_RECONCILIATION" if n_nonmissing and coverage_pct >= 70 else "SUBSET_ONLY_OR_HOLD" if n_nonmissing else "NOT_FOR_MODEL",
            "decision_reason": "La configuración de turbinas es físicamente relevante; deben reconciliarse jerarquía, totales, ceros y cambios de configuración.",
        })
        return _apply_observed_type(result, n_numeric, n_text, n_nonmissing)

    if _has(label, "tipo") and not _has(label, "tiempo"):
        result.update({
            "physical_group": "CENTRAL_CONFIGURATION",
            "observed_data_type": "CATEGORICAL",
            "engineering_interpretation": "Categoría de tipo de central declarada por COES.",
            "physical_relevance": "HIGH",
            "predictor_role": "STATIC_CATEGORICAL",
            "recommended_transformation": "Normalizar catálogo de categorías, documentar categorías mixtas y codificar categóricamente; no asignar orden numérico arbitrario.",
            "decision": "CONDITIONAL_CANDIDATE" if n_nonmissing else "EXCLUDE_FROM_MODEL",
            "recommended_scope": "GLOBAL_AFTER_CATEGORY_VALIDATION" if n_nonmissing and coverage_pct >= 70 else "SUBSET_ONLY_OR_HOLD",
            "decision_reason": "La tipología puede capturar diferencias de diseño y regulación, pero el catálogo y la consistencia semántica requieren validación.",
        })
        return _apply_observed_type(result, n_numeric, n_text, n_nonmissing)

    if (
        _has(label, "potencia efectiva", "potencia garantizada", "potencia minima", "servicios auxiliares")
        and not _has(label, "caudal")
    ):
        is_aux = _has(label, "servicios auxiliares")
        result.update({
            "physical_group": "CENTRAL_ELECTRICAL_CAPABILITY" if not is_aux else "OPERATIONAL_ELECTRICAL_PARAMETER",
            "observed_data_type": "QUANTITATIVE_CONTINUOUS",
            "engineering_interpretation": (
                "Consumo declarado de servicios auxiliares en MW." if is_aux else
                "Parámetro de potencia de la central en MW; distinguir capacidad efectiva, garantizada y mínima."
            ),
            "physical_relevance": "HIGH",
            "predictor_role": "VERSIONED_STATIC_CANDIDATE",
            "recommended_transformation": "Verificar MW, frontera de medida, vigencia y fecha de publicación; conservar cada magnitud separada. No sustituir energía diaria ni sumar con variables de unidad.",
            "decision": "CONDITIONAL_CANDIDATE" if n_nonmissing and coverage_pct >= 70 else "REQUIRES_ENGINEERING_REVIEW" if n_nonmissing else "EXCLUDE_FROM_MODEL",
            "recommended_scope": "GLOBAL_AFTER_VINTAGE_AND_BOUNDARY_VALIDATION" if n_nonmissing and coverage_pct >= 70 else "SUBSET_ONLY_OR_HOLD" if n_nonmissing else "NOT_FOR_MODEL",
            "decision_reason": "Tiene relación física directa con capacidad/operación, pero debe probarse entidad, frontera, unidad y validez temporal en el origen del pronóstico.",
        })
        return _apply_observed_type(result, n_numeric, n_text, n_nonmissing)

    if _has(label, "rendimiento"):
        result.update({
            "physical_group": "HYDRAULIC_PERFORMANCE",
            "observed_data_type": "QUANTITATIVE_CONTINUOUS",
            "engineering_interpretation": "Indicador de rendimiento declarado por COES; la etiqueta sola no determina si es eficiencia, energía específica u otra razón.",
            "physical_relevance": "HIGH_IF_DEFINITION_CONFIRMED",
            "predictor_role": "VERSIONED_STATIC_CANDIDATE",
            "recommended_transformation": "Obtener definición técnica, numerador, denominador y unidad exacta; comprobar relación con potencia efectiva y caudal. No llamarlo eficiencia (%) sin evidencia.",
            "decision": "REQUIRES_ENGINEERING_REVIEW" if n_nonmissing else "EXCLUDE_FROM_MODEL",
            "recommended_scope": "HOLD_UNTIL_METROLOGICAL_DEFINITION" if n_nonmissing else "NOT_FOR_MODEL",
            "decision_reason": "La cobertura completa no resuelve la ambigüedad dimensional/semántica de 'rendimiento'.",
        })
        return _apply_observed_type(result, n_numeric, n_text, n_nonmissing)

    if _has(label, "caudal", "volumen", "reservorio", "solidos en suspension", "desplazamiento del agua", "tiempo maximo de desplazamiento"):
        if _has(label, "nombre"):
            result.update({
                "physical_group": "HYDRAULIC_METADATA",
                "observed_data_type": "CATEGORICAL_METADATA",
                "engineering_interpretation": "Nombre de reservorio; sirve para identificación y enlace, no es una variable hidráulica cuantitativa.",
                "physical_relevance": "INDIRECT",
                "predictor_role": "RESERVOIR_CROSSWALK_ONLY",
                "recommended_transformation": "Resolver identificador único del reservorio, relación central-reservorio, cuenca, coordenadas y vigencia.",
                "decision": "METADATA_ONLY",
                "recommended_scope": "JOIN_KEY_ONLY",
                "decision_reason": "El texto del nombre no mide almacenamiento ni caudal y puede tener homónimos o cambios de denominación.",
            })
        else:
            group = "RESTRICTIONS_AND_OPERATIONAL_PARAMETERS" if _has(label, "restriccion", "concentracion maxima") else "HYDRAULIC"
            result.update({
                "physical_group": group,
                "observed_data_type": "QUANTITATIVE_CONTINUOUS" if n_numeric else "MIXED_OR_TEXT",
                "engineering_interpretation": "Parámetro hidráulico, de almacenamiento, descarga, calidad de agua o restricción de operación declarado en la ficha.",
                "physical_relevance": "HIGH",
                "predictor_role": "VERSIONED_STATIC_OR_CONSTRAINT",
                "recommended_transformation": "Validar unidad, régimen de regulación, aplicabilidad del reservorio, límites físicos y vigencia; enlazar reservorio/cuenca antes de usar.",
                "decision": (
                    "EXCLUDE_FROM_MODEL" if not n_nonmissing else
                    "REQUIRES_ENGINEERING_REVIEW" if coverage_pct < 30 else
                    "CONDITIONAL_CANDIDATE"
                ),
                "recommended_scope": (
                    "NOT_FOR_MODEL" if not n_nonmissing else
                    "SUBSET_ONLY_OR_HOLD" if coverage_pct < 30 else
                    "GLOBAL_AFTER_HYDRAULIC_CROSSWALK"
                ),
                "decision_reason": (
                    "No hay valores no ausentes en el inventario actual." if not n_nonmissing else
                    "Cobertura inferior al 30 %: no es elegible para un modelo global de 77 centrales; conservar para subpoblaciones y completar el crosswalk." if coverage_pct < 30 else
                    "La variable tiene relevancia física, pero exige confirmar aplicabilidad, identidad hidráulica, unidad y vintage."
                ),
            })
        return _apply_observed_type(result, n_numeric, n_text, n_nonmissing)

    # Apply section-based group as a conservative fallback; no predictor approval.
    section_map = {
        "general": "GENERAL_IDENTIFICATION",
        "central": "CENTRAL_CONFIGURATION",
        "hydraulic": "HYDRAULIC",
        "electrical": "ELECTRICAL",
        "other": "OTHER",
        "unclassified": "UNCLASSIFIED",
    }
    result["physical_group"] = section_map.get(section, "OTHER")
    result["decision_reason"] = "Etiqueta no reconocida por las reglas; requiere revisión de ficha y diccionario COES."
    return _apply_observed_type(result, n_numeric, n_text, n_nonmissing)


def _apply_observed_type(
    result: dict[str, str], n_numeric: int, n_text: int, n_nonmissing: int
) -> dict[str, str]:
    if n_nonmissing == 0:
        result["observed_data_type"] = "NO_OBSERVATIONS"
        if result["decision"] not in {"METADATA_ONLY", "EXCLUDE_FROM_MODEL"}:
            result["decision"] = "EXCLUDE_FROM_MODEL"
            result["recommended_scope"] = "NOT_FOR_MODEL"
            result["decision_reason"] = "La propiedad no tiene valores observados en las 77 centrales actuales."
    elif n_numeric > 0 and n_text > 0:
        result["observed_data_type"] = "MIXED_NUMERIC_AND_TEXT_REVIEW"
    elif n_numeric > 0 and n_text == 0:
        if result["observed_data_type"] not in {"QUANTITATIVE_DISCRETE", "DATE"}:
            result["observed_data_type"] = "QUANTITATIVE_CONTINUOUS"
    elif n_text > 0 and result["observed_data_type"] not in {
        "CATEGORICAL", "CATEGORICAL_METADATA", "DOCUMENT_REFERENCE", "DATE"
    }:
        result["observed_data_type"] = "TEXT_OR_CATEGORICAL_REVIEW"
    return result


def build_assessment(coverage_rows: list[dict[str, str]], wide_rows: list[dict[str, str]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    if not wide_rows:
        raise ValueError("El CSV ancho está vacío.")
    ids = [row.get("central_id", "").strip() for row in wide_rows]
    unique_ids = set(ids)
    if len(unique_ids) != len(ids) or any(not item for item in ids):
        raise ValueError("El CSV ancho contiene central_id vacío o duplicado.")

    assessments: list[dict[str, Any]] = []
    for row in coverage_rows:
        field_key = row.get("field_key", "")
        if not VARIABLE_KEY_RE.match(field_key):
            continue
        label = row.get("variable_label", "")
        units = row.get("declared_units", "")
        coverage_pct = float(row.get("coverage_pct") or 0.0)
        n_numeric = int(float(row.get("n_numeric_candidates") or 0))
        n_text = int(float(row.get("n_text_values") or 0))
        n_nonmissing = int(float(row.get("n_nonmissing") or 0))
        n_missing = int(float(row.get("n_missing") or 0))
        classified = classify_variable(
            field_key, label, row.get("section_group", ""), units,
            coverage_pct, n_numeric, n_text, n_nonmissing
        )
        assessments.append({
            "field_key": field_key,
            "property_id": row.get("property_id", ""),
            "variable_label": label,
            "physical_group": classified["physical_group"],
            "section_group_source": row.get("section_group", ""),
            "declared_units": units,
            "observed_data_type": classified["observed_data_type"],
            "n_centrals": row.get("n_centrals", len(wide_rows)),
            "n_nonmissing": n_nonmissing,
            "n_missing": n_missing,
            "coverage_pct": coverage_pct,
            "coverage_band": row.get("coverage_band", ""),
            "n_numeric_candidates": n_numeric,
            "n_text_values": n_text,
            "n_zero_values": row.get("n_zero_values", ""),
            "n_unique_nonmissing": row.get("n_unique_nonmissing", ""),
            "numeric_min_candidate": row.get("numeric_min_candidate", ""),
            "numeric_max_candidate": row.get("numeric_max_candidate", ""),
            "physical_relevance": classified["physical_relevance"],
            "predictor_role": classified["predictor_role"],
            "recommended_transformation": classified["recommended_transformation"],
            "decision": classified["decision"],
            "recommended_scope": classified["recommended_scope"],
            "decision_reason": classified["decision_reason"],
            "model_authorization": "NOT_AUTHORIZED",
            "availability_contract": "Require metadata_available_at <= forecast_origin and validity interval covering target date.",
        })

    profile_keys = {row["field_key"] for row in assessments}
    wide_keys = {key for key in (wide_rows[0].keys()) if VARIABLE_KEY_RE.match(key)}
    missing_profile = sorted(wide_keys - profile_keys)
    unexpected_profile = sorted(profile_keys - wide_keys)
    if missing_profile or unexpected_profile:
        raise ValueError(
            f"Desalineación entre wide y coverage: sin perfil={missing_profile}; "
            f"fuera de wide={unexpected_profile}"
        )

    assessments.sort(key=lambda row: (
        {"APPROVED_CANDIDATE": 0, "CONDITIONAL_CANDIDATE": 1,
         "REQUIRES_ENGINEERING_REVIEW": 2, "EXCLUDE_FROM_MODEL": 3,
         "METADATA_ONLY": 4}.get(row["decision"], 5),
        -float(row["coverage_pct"]),
        row["physical_group"],
        row["field_key"],
    ))
    shortlist = [row for row in assessments if row["decision"] in {
        "APPROVED_CANDIDATE", "CONDITIONAL_CANDIDATE"
    }]
    summary = {
        "population": {
            "central_rows": len(wide_rows),
            "unique_central_ids": len(unique_ids),
            "expected_centrals": 77,
            "population_status": "MATCHES_EXPECTED" if len(wide_rows) == 77 else "ROW_COUNT_MISMATCH",
        },
        "variables_assessed": len(assessments),
        "decisions": dict(Counter(row["decision"] for row in assessments)),
        "physical_groups": dict(Counter(row["physical_group"] for row in assessments)),
        "conditional_shortlist": len(shortlist),
        "approved_candidates": sum(row["decision"] == "APPROVED_CANDIDATE" for row in assessments),
        "approved_note": "No variable is approved automatically. All static features remain blocked until source vintage, metadata_available_at, validity interval, entity crosswalk and engineering semantics are verified.",
        "unit_discovery": "PENDING; current extraction reports zero discovered units. Central-level assessment does not imply unit-level completeness.",
        "training_authorized": False,
        "target_status": "TARGET_HOLD",
    }
    return assessments, shortlist, summary


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        raise ValueError(f"No hay filas para escribir: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def run(
    input_dir: Path,
    output_dir: Path,
    expected_variables: int | None = 44,
) -> dict[str, Any]:
    coverage_rows, _ = read_csv(input_dir / "coes_hydro_central_ficha_coverage.csv")
    wide_rows, _ = read_csv(input_dir / "coes_hydro_central_ficha_wide.csv")
    assessments, shortlist, summary = build_assessment(coverage_rows, wide_rows)
    if expected_variables is not None and len(assessments) != expected_variables:
        raise ValueError(
            f"Se esperaban {expected_variables} variables COES y se evaluaron {len(assessments)}."
        )
    write_csv(output_dir / "coes_hydro_central_ficha_assessment.csv", assessments)
    write_csv(output_dir / "coes_hydro_static_feature_shortlist.csv", shortlist or [{
        "field_key": "", "decision": "NO_CONDITIONAL_CANDIDATES",
        "decision_reason": "No hay candidatos condicionales; revisar matriz completa."
    }])
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "coes_hydro_static_assessment_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=Path("data/interim/coes/technical_sheets"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/interim/coes/technical_sheets"))
    args = parser.parse_args()
    summary = run(args.input_dir, args.output_dir)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["population"]["population_status"] == "MATCHES_EXPECTED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
