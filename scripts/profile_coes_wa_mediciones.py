#!/usr/bin/env python3
"""Profile COES waMediciones H1-H96 source fields without assigning semantics."""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.coes_wa_mediciones_profile import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
