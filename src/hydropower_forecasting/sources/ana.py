"""ANA/SNIRH station export adapter. Uses an authorized local export only."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from hydropower_forecasting.sources.local_import import import_local_export

ANA_PORTAL = "https://snirh.ana.gob.pe/observatoriosnirh/Index.aspx"


class ANAExportAdapter:
    source_id = "ana_snirh"
    institution = "Autoridad Nacional del Agua (ANA)"
    dataset_id = "ana_snirh_station_observations"

    def import_export(
        self, source_file: str | Path, repo_root: str | Path, metadata: dict[str, Any]
    ) -> dict[str, Any]:
        if not metadata.get("station_id"):
            raise ValueError("ANA import requires the exact SNIRH station identifier.")
        if not metadata.get("basin_id"):
            raise ValueError(
                "ANA import requires basin_id from official metadata; use an explicit "
                "UNRESOLVED value only when the source does not publish basin membership."
            )
        return import_local_export(
            source_id=self.source_id,
            institution=self.institution,
            portal_url=ANA_PORTAL,
            source_file=source_file,
            repo_root=repo_root,
            metadata=metadata,
            dataset_id=self.dataset_id,
        )
