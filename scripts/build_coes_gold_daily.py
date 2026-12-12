"""Build (or reuse) the verified COES daily target Gold fact table."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import yaml

from hydropower_forecasting.data.coes_gold import build_gold_daily


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fingerprint(path: Path) -> dict:
    resolved = path.resolve()
    if not resolved.is_file():
        return {"path": str(resolved), "exists": False}
    return {
        "path": str(resolved),
        "exists": True,
        "bytes": resolved.stat().st_size,
        "sha256": sha256_file(resolved),
    }


def cached_gold_is_valid(
    manifest_path: Path,
    gold_path: Path,
    status_path: Path,
    inputs: dict,
) -> dict | None:
    if not manifest_path.is_file() or not gold_path.is_file() or not status_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("inputs") != inputs:
            return None
        outputs = {
            "gold_csv": gold_path,
            "status_json": status_path,
        }
        for key, path in outputs.items():
            record = manifest.get("outputs", {}).get(key, {})
            if (
                not path.is_file()
                or path.stat().st_size != int(record.get("bytes", -1))
                or sha256_file(path) != record.get("sha256")
            ):
                return None
        return json.loads(status_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/coes_gold.yaml")
    parser.add_argument("--root", default=".")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    config_path = root / args.config
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))

    gold_path = root / config["gold_csv"]
    status_path = root / config["status_json"]
    manifest_path = status_path.with_name("gold_build_manifest.json")
    source_value = config.get("official_daily_energy_csv")
    source_path = (
        root / source_value
        if source_value
        else root / "__COES_OFFICIAL_DAILY_ENERGY_SOURCE_NOT_CONFIGURED__.csv"
    )
    static_path = root / config["static_dimension_csv"]
    inputs = {
        "config": fingerprint(config_path),
        "official_daily_energy_source": fingerprint(source_path),
        "static_dimension": fingerprint(static_path),
        "gold_builder": fingerprint(
            root / "src/hydropower_forecasting/data/coes_gold.py"
        ),
        "static_dimension_validator": fingerprint(
            root / "src/hydropower_forecasting/data/coes_static_dimension.py"
        ),
    }

    if not args.force:
        cached = cached_gold_is_valid(manifest_path, gold_path, status_path, inputs)
        if cached is not None:
            cached["execution_status"] = "REUSED_VALID_CACHE"
            print(json.dumps(cached, indent=2, ensure_ascii=False))
            return 0 if cached.get("status") == "BUILT" else 2

    report = build_gold_daily(
        source_path,
        gold_path,
        status_path,
        static_csv=static_path,
    )
    if config.get("enabled", True) is False:
        report["status"] = "HOLD"
        report["training_authorized"] = False
        report["disabled_reason"] = config.get(
            "disabled_reason", "Gold is disabled by configuration."
        )
        report["blockers"] = sorted(set(
            report.get("blockers", []) + ["gold_disabled_by_configuration"]
        ))
        status_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    outputs = {
        "gold_csv": {
            "path": str(gold_path.resolve()),
            "bytes": gold_path.stat().st_size,
            "sha256": sha256_file(gold_path),
        },
        "status_json": {
            "path": str(status_path.resolve()),
            "bytes": status_path.stat().st_size,
            "sha256": sha256_file(status_path),
        },
    }
    manifest = {
        "dataset_id": "P02_COES_GOLD_DAILY_BUILD",
        "status": "BUILT" if report.get("status") == "BUILT" else "HOLD",
        "inputs": inputs,
        "outputs": outputs,
        "training_authorized": report.get("training_authorized", False),
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    report["execution_status"] = "BUILT" if report.get("status") == "BUILT" else "HOLD"
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["status"] == "BUILT" else 2


if __name__ == "__main__":
    raise SystemExit(main())
