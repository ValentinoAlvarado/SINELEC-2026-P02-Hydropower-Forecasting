#!/usr/bin/env python3
"""Assess COES unit-ficha attributes without approving predictors or training."""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.coes_unit_static_assessment import main_assess  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main_assess())
