"""SENAMHI station export adapter. Never automates account authentication."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from hydropower_forecasting.sources.local_import import import_local_export

SENAMHI_DOWNLOAD = "https://www.senamhi.gob.pe/?p=descarga-datos-hidrometeorologicos"


class SENAMHIExportAdapter:
    source_id = "senamhi_hydrometeorology"
    institution = "Servicio Nacional de Meteorología e Hidrología del Perú (SENAMHI)"
    dataset_id = "senamhi_station_observations"

    def import_export(
        self, source_file: str | Path, repo_root: str | Path, metadata: dict[str, Any]
    ) -> dict[str, Any]:
        if not metadata.get("station_id"):
            raise ValueError("SENAMHI import requires the exact SENAMHI station code.")
        if not metadata.get("variable"):
            raise ValueError("SENAMHI import requires one explicitly selected variable.")
        return import_local_export(
            source_id=self.source_id,
            institution=self.institution,
            portal_url=SENAMHI_DOWNLOAD,
            source_file=source_file,
            repo_root=repo_root,
            metadata=metadata,
            dataset_id=self.dataset_id,
        )
