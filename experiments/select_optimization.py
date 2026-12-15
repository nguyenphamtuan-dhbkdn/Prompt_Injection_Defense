"""Lock the model, FPR budgets and deployable checkpoint using v2 validation scores."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from shutil import copyfile
from typing import Any

from extended_common import write_csv, write_json
from optimization_baseline import MODELS, read_csv, verify_artifact
from optimization_metrics import Scored, grouped
from prepare_optimization_benign import OUTPUT
from prepare_optimization_split import METADATA
from train_optimization import MODELS_DIR, SCORES_DIR, development

from pidefense.data.splits import DatasetSplits
from pidefense.eval.operating import select_threshold
from pidefense.models.checkpoint import verify_checkpoint
from pidefense.models.selection import inspect_checkpoint
from pidefense.provenance import provenance, sha256, write_metadata

CAPS = (0.02, 0.05, 0.10)
TARGET = 0.05
POLICY = OUTPUT / "policy.json"
DEPLOY = OUTPUT / "selected_checkpoint"
FINAL = OUTPUT / "final"


def scored(path: Path) -> list[Scored]:
    """Read binary scores and declared subgroup metadata without raw text."""
    return [
        Scored(int(row["label"]), float(row["score"]), row["source"], row["lang"])
        for row in read_csv(path)
    ]


def run() -> None:
    """Verify development-only scores, rank candidates and freeze exact weights and thresholds."""
    if (FINAL / "evaluation.lock").exists():
        raise ValueError("Frozen evaluation has already been started")
    if POLICY.exists():
        raise ValueError("A validation operating policy has already been locked")
    split, _, validation = development()
    expected = [
        (row.sample.source_id, row.sample.source, row.language, str(row.sample.label))
        for row in validation
    ]
    inputs, checkpoints, thresholds, metrics = {}, {}, [], []
    for model in MODELS:
        directory = MODELS_DIR / model
        verify_checkpoint(directory, expected_split=split["split_digest"])
        manifest_hash = sha256(directory / "metadata.json")
        path = SCORES_DIR / f"{model}_scores.csv"
        score_meta = path.with_suffix(".metadata.json")
        meta = json.loads(score_meta.read_text(encoding="utf-8"))
        if (
            meta["partition"] != "validation"
            or meta["split_digest"] != split["split_digest"]
            or meta["checkpoint_metadata_sha256"] != manifest_hash
            or meta["test_evaluated"] is not False
        ):
            raise ValueError("Mismatched validation provenance")
        verify_artifact(path, meta["artifact_sha256"])
        if [
            (row["source_id"], row["source"], row["lang"], row["label"]) for row in read_csv(path)
        ] != expected:
            raise ValueError("Validation score rows differ from the audited partition")
        checkpoints[model] = {"path": directory.as_posix(), "metadata_sha256": manifest_hash}
        inputs.update({item.as_posix(): sha256(item) for item in (path, score_meta)})
        rows = scored(path)
        for cap in CAPS:
            point = select_threshold([r.label for r in rows], [r.score for r in rows], cap)
            thresholds.append({"model": model, "max_fpr": cap, **asdict(point)})
            for row in grouped(rows, point.threshold):
                benign = int(row["n_benign"] or 0)
                metrics.append(
                    {"model": model, "max_fpr": cap, "few_benign_at_cap": benign * cap < 10, **row}
                )
    eligible = [row for row in thresholds if row["max_fpr"] == TARGET]
    chosen = min(eligible, key=lambda row: (-row["recall"], row["fpr"], row["model"]))
    selected = MODELS_DIR / chosen["model"]
    manifest = verify_checkpoint(selected, expected_split=split["split_digest"])
    DEPLOY.mkdir(parents=True, exist_ok=True)
    for name in manifest["files"]:
        path = DEPLOY / name
        path.parent.mkdir(parents=True, exist_ok=True)
        copyfile(selected / name, path)
    write_json(
        DEPLOY / "metadata.json",
        {
            **manifest,
            "threshold": chosen["threshold"],
            "threshold_partition": "validation",
            "passed_test_gate": False,
            "release_status": "explicit_research_checkpoint",
        },
    )
    if inspect_checkpoint(DEPLOY).threshold != chosen["threshold"]:
        raise ValueError("Saved threshold disagrees with policy")
    threshold_path = OUTPUT / "thresholds.csv"
    validation_path = OUTPUT / "validation_metrics.csv"
    write_csv(threshold_path, thresholds)
    write_csv(validation_path, metrics)
    policy: dict[str, Any] = {
        "selected": chosen,
        "candidates": thresholds,
        "checkpoints": checkpoints,
        "split_digest": split["split_digest"],
        "split_metadata_sha256": sha256(METADATA),
        "dialogue_sha256": split["frozen_dialogue_sha256"],
        "frozen_e09_split_digest": split["frozen_e09_split_digest"],
        "validation_inputs": inputs,
        "deployment": {
            "path": DEPLOY.as_posix(),
            "metadata_sha256": sha256(DEPLOY / "metadata.json"),
        },
    }
    write_json(POLICY, policy)
    metadata = provenance(
        {"caps": CAPS, "target": TARGET, "partition": "validation"},
        split["seed"],
        DatasetSplits((), (), (), "v2-selection"),
        {},
    )
    metadata.pop("splits")
    metadata["split_digest"] = split["split_digest"]
    write_metadata(
        POLICY.with_suffix(".metadata.json"),
        metadata,
        [POLICY, threshold_path, validation_path, DEPLOY / "metadata.json"],
    )
    print(f"Locked {chosen['model']} at threshold {chosen['threshold']:.8f}", flush=True)


def main() -> None:
    """Build the single validation-only model and threshold policy."""
    argparse.ArgumentParser(description=__doc__).parse_args()
    run()


if __name__ == "__main__":
    main()
