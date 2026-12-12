"""Compatibility entry point for the COES SICOES meter-list downloader.

Implementation lives in :mod:`hydropower_forecasting.sources.coes_sicoes_downloader`.
The exported names below preserve imports historically made from this script.
"""
from __future__ import annotations

# Keep the shared module object available for legacy monkeypatches of time.sleep.
import time

from hydropower_forecasting.sources.coes_sicoes_downloader import (
    BASE_URL,
    LIST_URL,
    USER_AGENT,
    SICOESMeterListDownloader,
    build_payload,
    filter_fingerprint,
    is_html_table_response,
    main,
)

__all__ = [
    "BASE_URL",
    "LIST_URL",
    "USER_AGENT",
    "SICOESMeterListDownloader",
    "build_payload",
    "filter_fingerprint",
    "is_html_table_response",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
