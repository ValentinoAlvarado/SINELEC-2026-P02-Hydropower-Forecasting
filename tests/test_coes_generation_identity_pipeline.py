from __future__ import annotations

import os
from pathlib import Path

from scripts.run_coes_generation_identity_pipeline import (
    _existing_candidate,
    _last_json_object,
)


def test_existing_candidate_returns_newest_nonempty_local_snapshot(tmp_path: Path):
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    first.write_text("[]", encoding="utf-8")
    second.write_text("[1]", encoding="utf-8")
    os.utime(first, (10, 10))
    os.utime(second, (20, 20))

    selected = _existing_candidate(
        tmp_path, (Path("first.json"), Path("second.json"))
    )

    assert selected == second


def test_last_json_object_parses_final_payload_after_diagnostic_json():
    payload = _last_json_object(
        'diagnostic: {"not_final": true}\n{"status": "OK", "count": 2}\n',
        "test",
    )
    assert payload == {"status": "OK", "count": 2}
