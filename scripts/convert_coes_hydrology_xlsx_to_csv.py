from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import shutil
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any


EXPECTED_STEMS = (
    "2018-2021_Caudal",
    "2022-2026_Caudal",
    "2018-2020_Volumen",
    "2021-2023_Volumen",
    "2024-2026_Volumen",
)
SUPPORTED_EXTENSIONS = {".xlsx", ".xls", ".xlsm", ".xlsb"}
DEFAULT_SOURCE_DIR = Path.home() / "Downloads" / "New folder"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_name(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip())
    return value.strip("._-") or "sheet"


def csv_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, float) and math.isnan(value):
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    return str(value)


def find_source_file(source_dir: Path, stem: str) -> Path:
    matches = [
        path for path in source_dir.iterdir()
        if path.is_file()
        and path.suffix.lower() in SUPPORTED_EXTENSIONS
        and path.stem.casefold() == stem.casefold()
        and not path.name.startswith("~$")
    ]
    if len(matches) != 1:
        available = sorted(
            p.name for p in source_dir.iterdir()
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
        )
        raise FileNotFoundError(
            f"Se esperaba exactamente un archivo para '{stem}', se encontraron "
            f"{len(matches)}. Archivos Excel disponibles: {available}"
        )
    return matches[0]


def copy_original(source: Path, destination: Path, force: bool) -> str:
    destination.parent.mkdir(parents=True, exist_ok=True)
    source_hash = sha256_file(source)
    if destination.exists():
        existing_hash = sha256_file(destination)
        if existing_hash == source_hash:
            return source_hash
        if not force:
            raise FileExistsError(
                f"Ya existe un original diferente: {destination}. "
                "No se sobrescribe. Revisa el archivo o vuelve a ejecutar con --force."
            )
    shutil.copy2(source, destination)
    if sha256_file(destination) != source_hash:
        raise IOError(f"La copia del original no superó SHA-256: {destination}")
    return source_hash


def _is_finite_excel_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def write_sheet_csv(sheet: Any, destination: Path, force: bool) -> dict[str, Any]:
    rows = sheet.to_python(skip_empty_area=False)
    if not rows:
        raise ValueError(f"La hoja '{sheet.name}' está vacía; no se exporta silenciosamente.")

    width = max((len(row) for row in rows), default=0)
    if width == 0:
        raise ValueError(f"La hoja '{sheet.name}' no contiene celdas.")

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    numeric_cells_path = destination.with_name(f"{destination.stem}__numeric_cells.csv")
    temporary_numeric_cells = numeric_cells_path.with_suffix(numeric_cells_path.suffix + ".tmp")
    numeric_cell_count = 0

    try:
        with temporary.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(
                stream,
                delimiter=",",
                quotechar='"',
                quoting=csv.QUOTE_MINIMAL,
                lineterminator="\\n",
            )
            for row in rows:
                normalized = [csv_value(value) for value in row]
                normalized.extend([""] * (width - len(normalized)))
                writer.writerow(normalized)

        with temporary_numeric_cells.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\\n")
            writer.writerow(["row_index_zero_based", "column_index_zero_based", "cell_type"])
            for row_index, row in enumerate(rows):
                for column_index, value in enumerate(row):
                    if not _is_finite_excel_number(value):
                        continue
                    cell_type = "INTEGER" if isinstance(value, int) else "FLOAT"
                    writer.writerow([row_index, column_index, cell_type])
                    numeric_cell_count += 1

        generated_hash = sha256_file(temporary)
        numeric_cells_hash = sha256_file(temporary_numeric_cells)

        def existing_status(path: Path, generated_sha: str, label: str) -> str:
            if not path.exists():
                return "BUILT"
            existing_sha = sha256_file(path)
            if existing_sha == generated_sha:
                return "REUSED_IDENTICAL"
            if not force:
                raise FileExistsError(
                    f"El {label} existente tiene contenido distinto y se preservó: {path}. "
                    "Inspecciona sus hashes; usa --force sólo si deseas regenerarlo expresamente."
                )
            return "REBUILT_WITH_EXPLICIT_FORCE"

        csv_status = existing_status(destination, generated_hash, "CSV")
        numeric_status = existing_status(
            numeric_cells_path, numeric_cells_hash, "numeric-cell sidecar"
        )

        if csv_status != "REUSED_IDENTICAL":
            temporary.replace(destination)
        else:
            temporary.unlink(missing_ok=True)

        if numeric_status != "REUSED_IDENTICAL":
            temporary_numeric_cells.replace(numeric_cells_path)
        else:
            temporary_numeric_cells.unlink(missing_ok=True)

    except Exception:
        temporary.unlink(missing_ok=True)
        temporary_numeric_cells.unlink(missing_ok=True)
        raise

    return {
        "sheet_name": sheet.name,
        "csv_path": str(destination),
        "rows_including_headers": len(rows),
        "columns": width,
        "csv_bytes": destination.stat().st_size,
        "csv_sha256": sha256_file(destination),
        "numeric_cells_path": str(numeric_cells_path),
        "numeric_cells_bytes": numeric_cells_path.stat().st_size,
        "numeric_cells_sha256": sha256_file(numeric_cells_path),
        "numeric_cell_count": numeric_cell_count,
        "numeric_cells_execution_status": numeric_status,
        "encoding": "UTF-8 with BOM",
        "delimiter": ",",
        "execution_status": (
            "REUSED_IDENTICAL_CSV" if csv_status == "REUSED_IDENTICAL"
            else csv_status
        ),
    }

def convert_one(source: Path, project_root: Path, force: bool) -> dict[str, Any]:
    try:
        from python_calamine import CalamineWorkbook
    except ImportError as exc:
        raise RuntimeError(
            'Excel workbook conversion requires: python -m pip install -e ".[excel-ingestion]"'
        ) from exc

    raw_xlsx_dir = project_root / "data/raw/coes/hydrology/xlsx"
    raw_csv_dir = project_root / "data/raw/coes/hydrology/csv"
    copied_original = raw_xlsx_dir / source.name
    original_hash = copy_original(source, copied_original, force)

    workbook = CalamineWorkbook.from_path(str(copied_original))
    try:
        sheet_names = workbook.sheet_names
        if not sheet_names:
            raise ValueError(f"El libro no contiene hojas de cálculo: {source.name}")

        sheets: list[dict[str, Any]] = []
        for sheet_name in sheet_names:
            sheet = workbook.get_sheet_by_name(sheet_name)
            output_name = f"{source.stem}__{safe_name(sheet_name)}.csv"
            output_path = raw_csv_dir / output_name
            sheets.append(write_sheet_csv(sheet, output_path, force))
    finally:
        workbook.close()

    return {
        "source_filename": source.name,
        "source_path": str(source),
        "preserved_original_path": str(copied_original),
        "source_bytes": source.stat().st_size,
        "source_sha256": original_hash,
        "sheets": sheets,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Copia y convierte los cinco reportes COES de hidrología Excel a CSV, conservando originales."
    )
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR)
    parser.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--force", action="store_true", help="Permite reemplazar copias/CSV existentes deliberadamente.")
    args = parser.parse_args()

    source_dir = args.source_dir.expanduser().resolve()
    project_root = args.project_root.expanduser().resolve()
    if not source_dir.is_dir():
        raise FileNotFoundError(f"No existe la carpeta de entrada: {source_dir}")
    if not (project_root / "pyproject.toml").is_file():
        raise FileNotFoundError(f"No parece ser la raíz del repositorio P02: {project_root}")

    results = []
    for stem in EXPECTED_STEMS:
        source = find_source_file(source_dir, stem)
        print(f"[CONVERT] {source.name}")
        results.append(convert_one(source, project_root, args.force))

    manifest = {
        "schema_version": "1.1",
        "project": "SINELEC-2026-P02-Hydropower-Forecasting",
        "source_system": "COES SICOES - Histórico de Hidrología",
        "conversion_library": "python-calamine",
        "source_directory": str(source_dir),
        "originals_directory": str(project_root / "data/raw/coes/hydrology/xlsx"),
        "csv_directory": str(project_root / "data/raw/coes/hydrology/csv"),
        "files": results,
        "warning": (
            "CSV conserva valores de celdas, no formato, estilos ni fórmulas. Un sidecar separado "
            "registra las coordenadas y tipos de las celdas numéricas de Excel para evitar ambigüedades "
            "de separadores decimales. No se han agregado series; revisar metadatos y periodos antes de Silver."
        ),
    }
    manifest_path = project_root / "data/manifests/coes/hydrology_excel_to_csv_manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    temp_manifest = manifest_path.with_suffix(".json.tmp")
    temp_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_manifest.replace(manifest_path)

    print("\nCONVERSION COMPLETED")
    print(f"Originales preservados: {manifest['originals_directory']}")
    print(f"CSV generados:          {manifest['csv_directory']}")
    print(f"Manifiesto:             {manifest_path}")
    for item in results:
        for sheet in item["sheets"]:
            print(
                f"  {Path(sheet['csv_path']).name}: "
                f"{sheet['rows_including_headers']} filas x {sheet['columns']} columnas; "
                f"SHA256={sheet['csv_sha256']}"
            )
    print("\nLos .xlsx originales no se modificaron. Los datos siguen locales y no se subieron a Git.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(2)