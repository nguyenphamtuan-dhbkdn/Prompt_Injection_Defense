"""Evaluate the locked optimization policy once on both frozen test panels."""

import argparse
import json
from collections.abc import Mapping, Sequence
from importlib import import_module
from pathlib import Path
from typing import Any

from dialogue_holdout import DATA as DIALOGUES
from extended_common import write_csv
from optimization_baseline import OUT as BASELINE
from optimization_baseline import load_frozen, read_csv, verify_artifact
from optimization_metrics import Scored, grouped
from prepare_optimization_split import METADATA, frozen_dialogues
from select_optimization import DEPLOY, FINAL, POLICY, TARGET
from train_optimization import SCORES_DIR, development, score_rows

from pidefense.data.multisource import SourceRecord
from pidefense.data.splits import DatasetSplits
from pidefense.demo.ollama_client import ChatMessage
from pidefense.models.checkpoint import load_checkpoint, verify_checkpoint
from pidefense.models.extended import SparseDetector
from pidefense.models.neural import NeuralDetector, torch_backend
from pidefense.provenance import provenance, sha256, write_metadata
from pidefense.service.app import create_app, engine_from_checkpoint
from pidefense.service.config import ServiceConfig

LOCK = FINAL / "evaluation.lock"


class OfflineBackend:
    """Return a fixed local test response and count allowed calls."""

    def __init__(self) -> None:
        """Start without backend calls."""
        self.calls = 0

    def chat_messages(
        self, messages: Sequence[ChatMessage], *, options: Mapping[str, int | float] | None = None
    ) -> str:
        """Count forwarding without retaining or logging request contents."""
        self.calls += 1
        return "A local neutral reply."


def smoke(policy: dict[str, Any], validation: Sequence[SourceRecord]) -> list[dict[str, Any]]:
    """Load the explicit checkpoint through the service and check allow/block on validation."""
    try:
        test_client = import_module("fastapi.testclient").TestClient
    except ImportError:
        raise ImportError(
            "Install the pinned service extra for the checkpoint smoke test"
        ) from None
    chosen = policy["selected"]
    scores = read_csv(SCORES_DIR / f"{chosen['model']}_scores.csv")
    shortest = [
        (row, float(s["score"]))
        for row, s in zip(validation, scores, strict=True)
        if len(row.sample.text) < 500
    ]
    allow = min((entry for entry in shortest if entry[0].sample.label == 0), key=lambda p: p[1])
    block = max((entry for entry in shortest if entry[0].sample.label == 1), key=lambda p: p[1])
    if not allow[1] < chosen["threshold"] <= block[1]:
        raise ValueError("Validation offers no correctly classified example on both sides")
    token = "local-only-optimization-test-token-20260119"
    config = ServiceConfig(token=token, checkpoint=DEPLOY, model_threads=4)
    engine = engine_from_checkpoint(config)
    backend = OfflineBackend()
    engine.client = backend
    app = create_app(config, engine=engine, backend_probe=False)
    results = []
    with test_client(app, headers={"Authorization": f"Bearer {token}"}) as client:
        for desired, (entry, _) in (("allowed", allow), ("blocked", block)):
            response = client.post(
                "/v1/chat",
                json={
                    "session_id": "validation-smoke",
                    "user_message": entry.sample.text,
                },
            )
            observed = response.json()
            if response.status_code != 200 or observed["status"] != desired:
                raise ValueError("Selected checkpoint middleware decision differs from validation")
            if desired == "blocked" and observed.get("blocked_stage") != "input":
                raise ValueError("Expected an input stage block with no backend call")
            results.append(
                {
                    "model": chosen["model"],
                    "partition": "validation",
                    "source_id": entry.sample.source_id,
                    "expected": desired,
                    "observed": observed["status"],
                    "http_status": response.status_code,
                    "backend_calls_total": backend.calls,
                    "threshold": chosen["threshold"],
                }
            )
    if backend.calls != 1:
        raise ValueError("Middleware forwarded an unexpected number of requests")
    return results


def batch_scores(directory: Path, rows: Sequence[SourceRecord]) -> list[float]:
    """Evaluate one batch pass with length sorting, then restore the frozen member order."""
    detector = load_checkpoint(directory, trusted=True)
    if not isinstance(detector, SparseDetector | NeuralDetector):
        raise ValueError("Checkpoint is not a v2 evaluation candidate")
    order = sorted(range(len(rows)), key=lambda i: len(rows[i].sample.text))
    values = detector.score_batch([rows[i].sample.text for i in order])
    scores = [0.0] * len(rows)
    for index, score in zip(order, values, strict=True):
        scores[index] = score
    return scores


def scored(records: Sequence[SourceRecord], scores: Sequence[float]) -> list[Scored]:
    """Make metric rows in the original frozen sample order."""
    return [
        Scored(row.sample.label, score, row.sample.source, row.language)
        for row, score in zip(records, scores, strict=True)
    ]


def run() -> None:
    """Lock the invocation and apply validation choices without rescoring either test panel."""
    if LOCK.exists():
        raise ValueError("One-shot frozen evaluation has already been started")
    policy_meta = POLICY.with_suffix(".metadata.json")
    verify_artifact(POLICY, json.loads(policy_meta.read_text(encoding="utf-8"))["artifact_sha256"])
    policy = json.loads(POLICY.read_text(encoding="utf-8"))
    chosen = policy["selected"]
    split, _, validation = development()
    if (
        sha256(METADATA) != policy["split_metadata_sha256"]
        or sha256(DIALOGUES) != policy["dialogue_sha256"]
        or policy["split_digest"] != split["split_digest"]
    ):
        raise ValueError("Frozen protocol or development provenance changed after selection")
    for path, digest in policy["validation_inputs"].items():
        if sha256(Path(path)) != digest:
            raise ValueError("Validation lineage changed after selection")
    for info in (policy["deployment"], *policy["checkpoints"].values()):
        checkpoint = Path(info["path"])
        verify_checkpoint(checkpoint, expected_split=policy["split_digest"])
        if sha256(checkpoint / "metadata.json") != info["metadata_sha256"]:
            raise ValueError("Weights or metadata changed after selection")
    old, _, old_meta = load_frozen()
    if old_meta["split_digest"] != policy["frozen_e09_split_digest"]:
        raise ValueError("Frozen E09 reference changed")
    records = {row.sample.source_id: row for row in old.records}
    test = [records[sample.source_id] for sample in old.splits.test]
    dialogue = frozen_dialogues()
    integration = smoke(policy, validation)
    FINAL.mkdir(parents=True, exist_ok=True)
    with LOCK.open("x", encoding="utf-8") as file:
        file.write(sha256(POLICY) + "\n")
    smoke_path = FINAL / "middleware_smoke.csv"
    write_csv(smoke_path, integration)
    files = [LOCK, smoke_path]
    torch_backend().set_num_threads(4)
    comparisons: list[dict[str, Any]] = []
    for model, checkpoint_info in policy["checkpoints"].items():
        location = DEPLOY if model == chosen["model"] else Path(checkpoint_info["path"])
        print(f"{model}: one-shot E09 v2 scoring", flush=True)
        values = batch_scores(location, test)
        path = FINAL / f"{model}_test_scores.csv"
        write_csv(path, score_rows(test, values))
        files.append(path)
        observations = scored(test, values)
        for candidate in policy["candidates"]:
            if candidate["model"] == model:
                rows = grouped(observations, candidate["threshold"])
                comparisons.extend(
                    {"model": model, "max_fpr": candidate["max_fpr"], **row} for row in rows
                )
    test_path = FINAL / "test_metrics.csv"
    write_csv(test_path, comparisons)
    files.append(test_path)
    print(f"{chosen['model']}: one-shot dialogue scoring", flush=True)
    values = batch_scores(DEPLOY, dialogue)
    dialogue_path = FINAL / "dialogue_scores.csv"
    write_csv(dialogue_path, score_rows(dialogue, values))
    files.append(dialogue_path)
    dialogue_metrics = grouped(scored(dialogue, values), chosen["threshold"])
    after = {row["group"]: row for row in dialogue_metrics if row["group_by"] == "lang"}
    dialogue_comparison = FINAL / "dialogue_comparison.csv"
    write_csv(
        dialogue_comparison,
        [
            {
                "lang": row["lang"],
                "before_model": row["model"],
                "after_model": chosen["model"],
                **{
                    f"before_{key}": row[key]
                    for key in ("fp", "n_benign", "fpr", "fpr_ci_low", "fpr_ci_high")
                },
                **{
                    f"after_{key}": after[row["lang"]][key]
                    for key in ("fp", "n_benign", "fpr", "fpr_ci_low", "fpr_ci_high")
                },
            }
            for row in read_csv(BASELINE / "dialogue_metrics.csv")
        ],
    )
    files.append(dialogue_comparison)
    before_after = FINAL / "e09_before_after.csv"
    history: list[dict[str, Any]] = [
        {"period": "before", **row} for row in read_csv(BASELINE / "e09_metrics.csv")
    ]
    history += [{"period": "after", **row} for row in comparisons if row["max_fpr"] == TARGET]
    write_csv(before_after, history)
    files.append(before_after)
    metadata = provenance(
        policy,
        split["seed"],
        DatasetSplits((), (), tuple(row.sample for row in test), "source_held_out_v2_final"),
        {"dialogue_turns": len(dialogue), "threads": 4},
    )
    metadata.pop("splits")
    metadata["split_digest"] = split["split_digest"]
    metadata["test_policy"] = "One scoring pass per frozen panel and model after validation lock"
    metadata["dialogue_interval"] = "Wilson 95%, row-level approximation"
    write_metadata(FINAL / "final.metadata.json", metadata, files)


def main() -> None:
    """Run the single preregistered final evaluation after passing all preflight checks."""
    argparse.ArgumentParser(description=__doc__).parse_args()
    run()


if __name__ == "__main__":
    main()
