"""Compatibility import facade for the COES SICOES HTML parser.

The parser implementation is maintained in
:mod:`hydropower_forecasting.sources.coes_sicoes_html`.
"""
from __future__ import annotations

from hydropower_forecasting.sources.coes_sicoes_html import (
    SICOESHTMLParseError,
    is_empty_measurement_page,
    parse_sicoes_meter_html,
    parse_sicoes_meter_pages,
)

__all__ = [
    "SICOESHTMLParseError",
    "is_empty_measurement_page",
    "parse_sicoes_meter_html",
    "parse_sicoes_meter_pages",
]
