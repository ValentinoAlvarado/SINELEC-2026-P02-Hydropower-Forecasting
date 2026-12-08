from __future__ import annotations

from pathlib import Path

import nbformat


NOTEBOOK = Path("notebooks/01b_coes_static_ficha_audit.ipynb")


def test_static_ficha_audit_notebook_is_valid_and_unexecuted() -> None:
    notebook = nbformat.read(NOTEBOOK, as_version=4)
    nbformat.validate(notebook)

    assert notebook.cells
    for index, cell in enumerate(notebook.cells):
        if cell.cell_type == "code":
            assert cell.execution_count is None
            assert cell.outputs == []
            compile(cell.source, f"{NOTEBOOK}:cell-{index}", "exec")


def test_notebook_orchestrates_the_complete_audit() -> None:
    notebook = nbformat.read(NOTEBOOK, as_version=4)
    code = "\n".join(
        cell.source for cell in notebook.cells if cell.cell_type == "code"
    )
    required_steps = (
        "scripts/acquire_coes_hydro_static.py",
        "--extract-only",
        "scripts/profile_coes_central_ficha.py",
        "scripts/assess_coes_central_static_features.py",
        "pd.read_csv",
        "df_assessment",
        "run_manifest.json",
        "sha256_file",
        "long_wide_disagreement_centrals",
    )
    for marker in required_steps:
        assert marker in code


def test_notebook_keeps_raw_and_intermediate_data_local() -> None:
    notebook = nbformat.read(NOTEBOOK, as_version=4)
    source = "\n".join(
        cell.source for cell in notebook.cells if cell.cell_type in {"code", "markdown"}
    )
    assert "raw_files_committed" in source
    assert "intermediate_csvs_committed" in source
    assert "data/interim/coes/technical_sheets" in source
    assert ("C:" + chr(92) + "Users") not in source
