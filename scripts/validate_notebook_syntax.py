"""Validate notebook format, Python syntax, and the canonical notebook interface."""
from __future__ import annotations

import ast
from pathlib import Path

import nbformat

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOK_ROOT = ROOT / "notebooks"
EXPECTED = {
    "01_raw_bronze_silver.ipynb",
    "01b_coes_static_ficha_audit.ipynb",
    "02_silver_gold.ipynb",
    "02b_coes_series_readiness.ipynb",
    "02c_coes_series_audit_review.ipynb",
    "03_gold_model_evaluation.ipynb",
}


def main() -> int:
    notebooks = sorted(NOTEBOOK_ROOT.glob("*.ipynb"))
    names = {path.name for path in notebooks}
    if names != EXPECTED:
        missing = sorted(EXPECTED - names)
        unexpected = sorted(names - EXPECTED)
        print(f"Notebook interface mismatch. Missing={missing}; unexpected={unexpected}")
        return 1

    total_code_cells = 0
    failures: list[str] = []
    for path in notebooks:
        try:
            notebook = nbformat.read(path, as_version=4)
            nbformat.validate(notebook)
        except Exception as exc:
            failures.append(f"{path.relative_to(ROOT)}: nbformat validation failed: {exc}")
            continue
        for index, cell in enumerate(notebook.cells, start=1):
            if cell.cell_type != "code":
                continue
            total_code_cells += 1
            try:
                ast.parse(cell.source, filename=f"{path.name}:cell-{index}")
            except SyntaxError as exc:
                failures.append(
                    f"{path.relative_to(ROOT)} cell {index}: "
                    f"SyntaxError at line {exc.lineno}: {exc.msg}"
                )
        print(f"PASS {path.relative_to(ROOT)}")

    if failures:
        for failure in failures:
            print(f"FAIL {failure}")
        return 1
    print(
        f"Notebook validation PASS: exactly {len(notebooks)} notebooks, "
        f"{total_code_cells} Python code cells parsed."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
