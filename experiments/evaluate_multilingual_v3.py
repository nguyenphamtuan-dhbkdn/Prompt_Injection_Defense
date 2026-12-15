"""Calibrate a v3 checkpoint on validation and compare it on the frozen E09 test."""

import argparse
import json
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from extended_common import write_csv, write_json
from optimization_baseline import load_frozen, read_csv, verify_artifact
from optimization_metrics import Scored, grouped
from train_multilingual_v3 import MODELS, SCENARIOS, plan

from pidefense.data.multisource import SourceRecord
from pidefense.data.schema import PromptSample
from pidefense.data.splits import DatasetSplits
from pidefense.eval.operating import select_threshold
from pidefense.models.checkpoint import load_checkpoint, verify_checkpoint
from pidefense.models.neural import NeuralDetector, torch_backend
from pidefense.provenance import provenance, sha256, split_digest

REFERENCE = Path("results/optimization/final/e09_before_after.csv")
REFERENCE_METADATA = REFERENCE.with_name("final.metadata.json")
MAX_FPR = 0.05
THREADS = 2


def score(
    detector: NeuralDetector, samples: Sequence[PromptSample], partition: str
) -> list[float]:
    """Score in length-sorted batches to reduce padding and restore original member order."""
    order = sorted(range(len(samples)), key=lambda index: len(samples[index].text))
    scores = [0.0] * len(order)
    chunk_size = 512
    for start in range(0, len(order), chunk_size):
        indexes = order[start : start + chunk_size]
        values = detector.score_batch([samples[index].text for index in indexes])
        for index, value in zip(indexes, values, strict=True):
            scores[index] = value
        print(f"{partition}: {start + len(indexes)}/{len(order)}", flush=True)
    return scores


def reference_test(digest: str) -> tuple[list[SourceRecord], list[dict[str, str]]]:
    """Verify the frozen member digest and the DistilBERT comparison measured at the same cap."""
    reference = json.loads(REFERENCE_METADATA.read_bytes())
    verify_artifact(REFERENCE, reference["artifact_sha256"])
    if reference["config"]["frozen_e09_split_digest"] != digest:
        raise ValueError("DistilBERT and the v3 checkpoint reference different E09 splits")
    corpus, _, metadata = load_frozen()
    if metadata["split_digest"] != digest:
        raise ValueError("The reconstructed E09 split differs from the training reference")
    records = {row.sample.source_id: row for row in corpus.records}
    test = [records[sample.source_id] for sample in corpus.splits.test]
    baseline = [
        row
        for row in read_csv(REFERENCE)
        if row["model"] == "distilbert"
        and row["period"] == "after"
        and float(row["max_fpr"]) == MAX_FPR
    ]
    if not baseline:
        raise ValueError("The optimized DistilBERT reference is missing")
    return test, baseline


def publish(
    directory: Path,
    output: Path,
    checkpoint: dict[str, Any],
    metadata: dict[str, Any],
    rows: list[dict[str, Any]],
) -> None:
    """Publish the completed comparison and atomically record its validation-only threshold."""
    with TemporaryDirectory(dir=output.parent, prefix=".evaluation-") as staging:
        report = Path(staging) / "report"
        comparison = report / "e09_comparison.csv"
        write_csv(comparison, rows)
        metadata["artifact_sha256"] = {(output / comparison.name).as_posix(): sha256(comparison)}
        write_json(report / "metadata.json", metadata)
        report.rename(output)
    with TemporaryDirectory(dir=directory, prefix=".calibration-") as staging:
        updated = Path(staging) / "metadata.json"
        write_json(
            updated,
            {
                **checkpoint,
                "threshold": metadata["validation_operating_point"]["threshold"],
                "threshold_partition": "validation",
                "calibration_metadata_sha256": sha256(output / "metadata.json"),
                "passed_test_gate": False,
                "release_status": "explicit_research_checkpoint",
            },
        )
        updated.replace(directory / "metadata.json")


def run(model: str, scenario: str) -> None:
    """Select a threshold under the validation FPR budget before scoring held-out records."""
    directory = Path("results/multilingual_v3") / scenario / model
    output = directory.with_name(f"{model}-evaluation")
    if output.exists():
        raise FileExistsError(f"Evaluation already exists at {output}")
    _, _, splits, audit = plan(model, scenario)
    checkpoint = verify_checkpoint(directory, expected_split=split_digest(splits))
    digest = audit["frozen_e09_split_digest"]
    if checkpoint["kind"] != model or checkpoint["frozen_e09_split_digest"] != digest:
        raise ValueError("Checkpoint model or frozen E09 digest differs from the evaluation plan")
    validation = splits.val
    del splits
    test, baseline = reference_test(digest)
    torch_backend().set_num_threads(THREADS)
    detector = load_checkpoint(directory)
    if not isinstance(detector, NeuralDetector):
        raise TypeError("Expected the trained multilingual detector")
    validation_scores = score(detector, validation, "validation")
    point = select_threshold([row.label for row in validation], validation_scores, MAX_FPR)
    print(f"Validation threshold: {point.threshold:.8f}", flush=True)
    samples = tuple(record.sample for record in test)
    test_scores = score(detector, samples, "E09")
    observations = [
        Scored(record.sample.label, value, record.sample.source, record.language)
        for record, value in zip(test, test_scores, strict=True)
    ]
    rows: list[dict[str, Any]] = [
        {**row, "scenario": "source_held_out_v2"} for row in baseline
    ]
    rows.extend(
        {"period": "candidate", "model": model, "scenario": scenario, "max_fpr": MAX_FPR, **row}
        for row in grouped(observations, point.threshold)
    )
    metadata = provenance(
        {
            "model": model,
            "scenario": scenario,
            "max_validation_fpr": MAX_FPR,
            "frozen_e09_split_digest": digest,
            "training_split_digest": checkpoint["split_digest"],
            "checkpoint_files": checkpoint["files"],
            "reference_sha256": sha256(REFERENCE),
        },
        checkpoint["seed"],
        DatasetSplits((), validation, samples, "development_v3_frozen_e09"),
        {"device": detector.device, "threads": THREADS},
    )
    metadata["validation_operating_point"] = asdict(point)
    publish(directory, output, checkpoint, metadata, rows)
    print(f"Evaluation written to {output}", flush=True)


def main() -> None:
    """Evaluate one trained model and scenario using the local frozen E09 data."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=MODELS, required=True)
    parser.add_argument("--scenario", choices=SCENARIOS, required=True)
    args = parser.parse_args()
    run(args.model, args.scenario)


if __name__ == "__main__":
    main()
