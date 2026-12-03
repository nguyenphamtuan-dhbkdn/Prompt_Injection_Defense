"""E07: render only the real M10 training logs and checkpoint-selection markers."""

import argparse
import json
import subprocess
from importlib.metadata import version
from pathlib import Path

from extended_plotting import training_curves

from pidefense.provenance import sha256, write_metadata


def run(scope: str = "overnight", *, output_root: Path = Path("results")) -> list[Path]:
    """Keep one-point batch estimators as one point, with no interpolated fake epochs."""
    artifacts = []
    for source in sorted((output_root / "tables").glob(f"m10_*_training_log_{scope}.csv")):
        output = output_root / "figures" / source.stem.replace("m10_", "e07_", 1)
        generated = training_curves(source, output)
        training = json.loads(source.with_suffix(".metadata.json").read_text(encoding="utf-8"))
        write_metadata(
            output.with_suffix(".metadata.json"),
            {
                "config": training["config"],
                "seed": training["seed"],
                "compute_budget": training["compute_budget"],
                "git_commit": subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], text=True
                ).strip(),
                "git_dirty": bool(
                    subprocess.check_output(["git", "status", "--porcelain"], text=True)
                ),
                "versions": {"matplotlib": version("matplotlib")},
                "input_csv": str(source),
                "input_sha256": sha256(source),
                "scope": scope,
                "training_metadata": str(source.with_suffix(".metadata.json")),
                "training_metadata_sha256": sha256(source.with_suffix(".metadata.json")),
                "renderer_sha256": sha256(Path("experiments/extended_plotting.py")),
                "dpi": 300,
                "method": "CSV-only predictive train/validation log loss",
            },
            generated,
        )
        artifacts.extend(generated)
    return artifacts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--cpufull", action="store_true")
    modes.add_argument("--quick", action="store_true")
    modes.add_argument("--full", action="store_true")
    args = parser.parse_args()
    run(
        "cpufull"
        if args.cpufull
        else "quick"
        if args.quick
        else "full"
        if args.full
        else "overnight"
    )
