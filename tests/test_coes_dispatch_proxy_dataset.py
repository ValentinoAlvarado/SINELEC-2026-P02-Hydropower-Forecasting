from __future__ import annotations

import hashlib
import json
from pathlib import Path

from scripts.build_coes_dispatch_proxy_dataset import build_dataset


def test_builds_explicit_dispatch_proxy_without_mwh_conversion(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    raw.mkdir()
    rows = []
    for point, name in (("151", "C.H. CHARCANI III"), ("152", "C.H. CHARCANI IV")):
        row = {
            "Ptomedicodi": point,
            "Tipoinfoabrev": "MW",
            "Medifecha": "2025-01-01",
            "NombreEquipo": name,
        }
        row.update({f"H{i}": str(float(i)) for i in range(1, 49)})
        rows.append(row)
    chunk = raw / "chunk.json"
    chunk.write_text(json.dumps(rows), encoding="utf-8")
    digest = hashlib.sha256(chunk.read_bytes()).hexdigest().upper()
    audit = {
        "lectcodi": 6,
        "chunks": [{"raw_file": str(chunk), "sha256": digest, "record_count": len(rows)}],
    }
    (raw / "coes_dispatch_lect6_annual_audit.json").write_text(json.dumps(audit), encoding="utf-8")
    frame, manifest = build_dataset(raw)
    assert len(frame) == 2
    assert set(frame["dispatch_mean_mw"]) == {24.5}
    assert "MWh" not in frame.columns
    assert manifest["status"] == "PROVISIONAL_PROXY_NOT_PLANT_METERED_GENERATION"
    assert manifest["approved_for_official_paper_results"] is False
