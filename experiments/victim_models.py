"""Inventory copied model artifacts without unpickling; export evidence under results/."""

import argparse
import json
import subprocess
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from pidefense.models.selection import (
    MODEL_ORDER,
    WEIGHT_SUFFIXES,
    checkpoint_inventory,
    select_checkpoint,
)
from pidefense.provenance import sha256


def main() -> None:
    """Record every candidate, its sidecars, validation threshold and integrity status."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("results"))
    parser.add_argument("--output", type=Path, default=Path("results/victim/model_inventory.json"))
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(Path("results").resolve()):
        parser.error("Inventory output must remain under results/")
    records = checkpoint_inventory(args.root)
    archives = []
    for path in sorted(args.root.rglob("*.zip")):
        try:
            with ZipFile(path) as archive:
                weights = [
                    name for name in archive.namelist() if Path(name).suffix in WEIGHT_SUFFIXES
                ]
            archives.append({"path": str(path), "weight_entries": weights})
        except BadZipFile:
            archives.append({"path": str(path), "error_type": "BadZipFile"})
    selected = select_checkpoint(args.root)
    report = {
        "config": {"root": str(args.root), "priority": MODEL_ORDER},
        "seed": 20260119,
        "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "versions": {name: version(name) for name in ("pidefense", "numpy", "scikit-learn")},
        "source_sha256": sha256(Path(__file__)),
        "selection_source_sha256": sha256(Path("src/pidefense/models/selection.py")),
        "selected": asdict(selected),
        "checkpoints": records,
        "archives": archives,
        "note": "Family priority is operator-declared, not proof of strongest measured accuracy.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "selected": asdict(selected),
                "families": sorted({r["kind"] for r in records if r["valid"]}),
                "candidates": len(records),
                "valid": sum(r["valid"] for r in records),
                "inventory": str(args.output),
            },
            default=str,
        )
    )


if __name__ == "__main__":
    main()
