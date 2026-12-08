"""Validate notebook format and parse every Python code cell without executing side effects."""
from __future__ import annotations
import ast
from pathlib import Path
import nbformat

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOK_ROOT = ROOT / "notebooks"

def main() -> int:
    notebooks = sorted(NOTEBOOK_ROOT.rglob("*.ipynb"))
    if not notebooks:
        raise SystemExit("No notebooks found.")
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
            source = cell.source if isinstance(cell.source, str) else "".join(cell.source)
            try:
                ast.parse(source, filename=f"{path.name}:cell-{index}")
            except SyntaxError as exc:
                failures.append(f"{path.relative_to(ROOT)} cell {index}: SyntaxError at line {exc.lineno}: {exc.msg}")
        print(f"PASS {path.relative_to(ROOT)}")
    if failures:
        for failure in failures:
            print(f"FAIL {failure}")
        return 1
    print(f"Notebook validation PASS: {len(notebooks)} notebooks, {total_code_cells} Python code cells parsed.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
