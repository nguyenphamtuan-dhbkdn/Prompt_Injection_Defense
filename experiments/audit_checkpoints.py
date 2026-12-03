"""Verify M10 artifacts against reconstructed M9 splits without scoring the test set."""

import argparse
import subprocess
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path

from extended_common import write_json
from train_models import KINDS

from pidefense.config import load_config
from pidefense.data.multisource import load_corpus
from pidefense.models.checkpoint import verify_checkpoint
from pidefense.provenance import sha256, split_digest, write_metadata
from pidefense.rng import SimRNG


def run(scope: str = "overnight") -> bool:
    """Check byte hashes, ordered split digest and canonical data config, never model scores."""
    rows = []
    for protocol in ("random_stratified", "source_held_out"):
        filename = "data_source_held_out" if protocol == "source_held_out" else "data_multisource"
        config = load_config(f"configs/{filename}.yaml")
        corpus = load_corpus(
            config.data,
            SimRNG.from_config(config).generator,
            offline=True,
            fixture=scope == "quick",
        )
        for kind in KINDS:
            directory = Path("results/models") / protocol / scope / kind
            status, error_type = "verified", None
            if not (directory / "metadata.json").exists():
                status = "not_trained"
            else:
                try:
                    verify_checkpoint(
                        directory,
                        expected_split=split_digest(corpus.splits),
                        expected_data_config=asdict(config.data),
                    )
                except (ValueError, OSError) as error:
                    status, error_type = "invalid", type(error).__name__
            rows.append(
                {
                    "protocol": protocol,
                    "kind": kind,
                    "scope": scope,
                    "status": status,
                    "error_type": error_type,
                    "checkpoint": str(directory),
                }
            )
    output = Path("results/tables") / f"m10_checkpoint_audit_{scope}.json"
    write_json(output, {"checkpoints": rows})
    metadata = {
        "config": {"scope": scope},
        "seed": config.seed,
        "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "git_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], text=True)),
        "versions": {name: version(name) for name in ("numpy", "scikit-learn", "joblib")},
        "source_sha256": {str(Path(__file__)): sha256(Path(__file__))},
        "split_member_metadata": {
            str(Path(row["checkpoint"]) / "metadata.json"): sha256(
                Path(row["checkpoint"]) / "metadata.json"
            )
            for row in rows
            if row["status"] == "verified"
        },
        "method": "SHA-256 bytes + ordered M9 split digest + canonical data config",
    }
    write_metadata(output.with_suffix(".metadata.json"), metadata, [output])
    manifest = Path("results/tables") / f"m10_training_{scope}.json"
    if manifest.exists():
        write_metadata(manifest.with_suffix(".metadata.json"), metadata, [manifest])
    print(f"Checkpoint audit: {sum(r['status'] == 'verified' for r in rows)}/{len(rows)} verified")
    return all(row["status"] == "verified" for row in rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=("overnight", "full", "quick"), default="overnight")
    args = parser.parse_args()
    raise SystemExit(0 if run(args.scope) else 1)
