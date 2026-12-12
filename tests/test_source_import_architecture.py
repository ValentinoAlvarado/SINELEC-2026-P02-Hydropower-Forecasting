from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def _run_python(source: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    return subprocess.run(
        [sys.executable, "-c", source],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("module", "symbol", "marker"),
    [
        ("hydropower_forecasting.sources.ana", "ANAExportAdapter", "ANA_IMPORT_OK"),
        ("hydropower_forecasting.sources.senamhi", "SENAMHIExportAdapter", "SENAMHI_IMPORT_OK"),
        ("hydropower_forecasting.sources.coes_sicoes", "COESSICOESSource", "SICOES_IMPORT_OK"),
    ],
)
def test_source_adapters_import_independently_without_scripts(
    module: str, symbol: str, marker: str
) -> None:
    result = _run_python(
        f"from {module} import {symbol}; "
        "import sys; "
        "assert not any(name == 'scripts' or name.startswith('scripts.') for name in sys.modules); "
        f"print('{marker}')"
    )
    assert result.returncode == 0, result.stderr
    assert marker in result.stdout


def test_sources_package_exports_adapters_lazily_and_preserves_public_api() -> None:
    result = _run_python(
        "import sys; "
        "import hydropower_forecasting.sources as sources; "
        "assert 'hydropower_forecasting.sources.ana' not in sys.modules; "
        "assert 'hydropower_forecasting.sources.coes_sicoes' not in sys.modules; "
        "assert 'hydropower_forecasting.sources.senamhi' not in sys.modules; "
        "from hydropower_forecasting.sources import "
        "ANAExportAdapter, COESSICOESSource, SENAMHIExportAdapter; "
        "assert ANAExportAdapter.__name__ == 'ANAExportAdapter'; "
        "assert COESSICOESSource.__name__ == 'COESSICOESSource'; "
        "assert SENAMHIExportAdapter.__name__ == 'SENAMHIExportAdapter'; "
        "assert set(sources.__all__) == "
        "{'ANAExportAdapter', 'COESSICOESSource', 'SENAMHIExportAdapter'}; "
        "assert not any(name == 'scripts' or name.startswith('scripts.') for name in sys.modules); "
        "print('PUBLIC_SOURCE_API_OK')"
    )
    assert result.returncode == 0, result.stderr
    assert "PUBLIC_SOURCE_API_OK" in result.stdout


def test_src_has_no_import_dependencies_on_scripts_package() -> None:
    source_root = ROOT / "src"
    violations: list[str] = []
    for path in sorted(source_root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            imported = None
            if isinstance(node, ast.Import):
                imported = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                imported = [node.module or ""]
            if imported and any(
                name == "scripts" or name.startswith("scripts.")
                for name in imported
            ):
                violations.append(f"{path.relative_to(ROOT)}:{node.lineno}: {imported}")
    assert not violations, "src/ must not import scripts/:\n" + "\n".join(violations)


def test_sicoes_script_reexports_library_api_and_cli_help_is_compatible() -> None:
    result = _run_python(
        "import scripts.download_sicoes_hydro_monthly as facade; "
        "import hydropower_forecasting.sources.coes_sicoes_downloader as implementation; "
        "assert facade.SICOESMeterListDownloader is implementation.SICOESMeterListDownloader; "
        "assert facade.build_payload is implementation.build_payload; "
        "assert facade.filter_fingerprint is implementation.filter_fingerprint; "
        "assert facade.is_html_table_response is implementation.is_html_table_response; "
        "assert facade.main is implementation.main; "
        "assert facade.LIST_URL == implementation.LIST_URL; "
        "print('SICOES_SCRIPT_FACADE_OK')"
    )
    assert result.returncode == 0, result.stderr
    assert "SICOES_SCRIPT_FACADE_OK" in result.stdout

    cli = subprocess.run(
        [sys.executable, "scripts/download_sicoes_hydro_monthly.py", "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert cli.returncode == 0, cli.stderr
    assert "--date-from" in cli.stdout
    assert "--date-to" in cli.stdout
    assert "--companies" in cli.stdout


def test_parser_script_reexports_library_parser_without_duplicate_implementation() -> None:
    result = _run_python(
        "import scripts.parse_coes_sicoes_meter_html as facade; "
        "import hydropower_forecasting.sources.coes_sicoes_html as implementation; "
        "assert facade.parse_sicoes_meter_html is implementation.parse_sicoes_meter_html; "
        "assert facade.parse_sicoes_meter_pages is implementation.parse_sicoes_meter_pages; "
        "assert facade.is_empty_measurement_page is implementation.is_empty_measurement_page; "
        "assert facade.SICOESHTMLParseError is implementation.SICOESHTMLParseError; "
        "print('SICOES_PARSER_FACADE_OK')"
    )
    assert result.returncode == 0, result.stderr
    assert "SICOES_PARSER_FACADE_OK" in result.stdout
