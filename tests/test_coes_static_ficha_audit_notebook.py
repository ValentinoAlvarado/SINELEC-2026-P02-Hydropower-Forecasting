from __future__ import annotations

from pathlib import Path

import nbformat


NOTEBOOK = Path("notebooks/01_raw_bronze_silver.ipynb")
RETIRED_NOTEBOOK = Path("notebooks/01b_coes_static_ficha_audit.ipynb")


def test_first_notebook_contains_both_source_audit_workflows() -> None:
    notebook = nbformat.read(NOTEBOOK, as_version=4)
    nbformat.validate(notebook)

    code = "\n".join(
        cell.source if isinstance(cell.source, str) else "".join(cell.source)
        for cell in notebook.cells
        if cell.cell_type == "code"
    )
    markdown = "\n".join(
        cell.source if isinstance(cell.source, str) else "".join(cell.source)
        for cell in notebook.cells
        if cell.cell_type == "markdown"
    )

    for marker in (
        "scripts/audit_coes_wide_exports.py",
        "scripts/build_coes_interval_silver.py",
        "scripts/acquire_coes_hydro_static.py",
        "--extract-only",
        "scripts/profile_coes_central_ficha.py",
        "scripts/assess_coes_central_static_features.py",
        "pd.read_csv",
        "df_coes_assessment",
        "run_manifest.json",
        "sha256_local",
        "long_form_unique_centrals",
    ):
        assert marker in code

    assert "fichas técnicas centrales SICOES" in markdown
    assert "no se muestran ni se publican filas" in markdown.lower()


def test_first_notebook_code_cells_compile_and_are_unexecuted() -> None:
    notebook = nbformat.read(NOTEBOOK, as_version=4)
    for index, cell in enumerate(notebook.cells):
        if cell.cell_type == "code":
            assert cell.execution_count is None
            assert cell.outputs == []
            compile(cell.source, f"{NOTEBOOK}:cell-{index}", "exec")


def test_repository_has_exactly_three_experiment_notebooks() -> None:
    notebook_dir = Path("notebooks")
    actual = {path.name for path in notebook_dir.glob("*.ipynb")}
    expected = {
        "01_raw_bronze_silver.ipynb",
        "02_silver_gold.ipynb",
        "03_gold_model_evaluation.ipynb",
    }
    assert actual == expected, f"Notebook inventory mismatch: {sorted(actual)}"
    assert not RETIRED_NOTEBOOK.exists()
