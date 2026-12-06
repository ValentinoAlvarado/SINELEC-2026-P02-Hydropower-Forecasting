from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_dispatch_proxy_cli_help_works_outside_repository_root(tmp_path: Path):
    root = Path(__file__).resolve().parents[1]
    script = root / "scripts" / "train_coes_dispatch_proxy.py"
    result = subprocess.run(
        [sys.executable, str(script), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "--config" in result.stdout
