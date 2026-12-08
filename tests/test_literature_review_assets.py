from __future__ import annotations

import csv
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LITERATURE_DIR = ROOT / "docs" / "literature_review"


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def test_public_literature_matrix_is_rectangular_and_doi_traceable():
    path = LITERATURE_DIR / "selected_studies.csv"
    records = read_csv(path)

    assert len(records) >= 10
    required = {
        "authors",
        "year",
        "title",
        "doi",
        "doi_verification_status",
        "study_tier",
        "relevance_to_P02",
        "record_status",
    }
    assert required.issubset(records[0])
    assert all(row["doi"].strip() for row in records)
    dois = [row["doi"].strip().lower() for row in records]
    assert len(dois) == len(set(dois))
    assert all(row["source_system"] == "Public publisher/DOI metadata" for row in records)
    assert all(row["collection"] == "NR" for row in records)
    assert all(row["accession_number"] == "NR" for row in records)


def test_wos_history_does_not_fabricate_results_or_accession_numbers():
    records = read_csv(LITERATURE_DIR / "search_history.csv")
    wos = [row for row in records if row["source_system"] == "Web of Science"]

    assert {row["search_id"] for row in wos} == {
        "WOS-A", "WOS-B", "WOS-C", "WOS-D", "WOS-E", "WOS-F"
    }
    assert all(row["status"] == "PREPARED_NOT_EXECUTED" for row in wos)
    assert all(row["result_count"] == "" for row in wos)
    assert all(row["records_exported"] == "" for row in wos)
    assert all(row["query_or_search_terms"].startswith("TS=(") for row in wos)
    assert "NEAR/3" in next(row for row in wos if row["search_id"] == "WOS-E")[
        "query_or_search_terms"
    ]
    method_query = next(row for row in wos if row["search_id"] == "WOS-B")[
        "query_or_search_terms"
    ]
    operation_query = next(row for row in wos if row["search_id"] == "WOS-C")[
        "query_or_search_terms"
    ]
    assert "model$" in method_query
    assert "behavio?r" in operation_query


def test_extraction_template_contains_required_scientific_fields():
    path = LITERATURE_DIR / "literature_extraction_template.csv"
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        headers = next(reader)

    required = {
        "authors", "year", "title", "doi", "journal_or_conference",
        "country_and_system", "dataset_name_and_source", "input_variables",
        "target_variable", "target_unit", "forecast_horizon_or_experimental_condition",
        "algorithms", "validation_strategy", "metrics", "reported_results",
        "limitations", "relevance_to_P02",
    }
    assert required.issubset(set(headers))


def test_main_notebook_reads_literature_matrix_without_external_download_or_write():
    path = ROOT / "notebooks" / "03_gold_model_evaluation.ipynb"
    notebook = json.loads(path.read_text(encoding="utf-8"))
    cells = {cell.get("id"): cell for cell in notebook["cells"]}

    assert "literature-review-readonly" in cells
    assert "literature-review-load" in cells
    source = "".join(cells["literature-review-load"]["source"])
    assert "pd.read_csv(LITERATURE_PATH" in source
    assert "pd.read_csv(SEARCH_HISTORY_PATH" in source
    assert "requests" not in source.lower()
    assert "to_csv" not in source.lower()
    assert "open(" not in source.lower()
