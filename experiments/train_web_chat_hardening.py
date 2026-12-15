"""Fit and lock a bilingual guard candidate, then compare it on untouched local panels."""

import argparse
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np
from extended_common import write_csv, write_json
from hardening_policy import FloatArray, Policy, Validation
from numpy.typing import NDArray
from optimization_metrics import Metric, Scored, grouped
from prepare_web_chat_hardening import OUTPUT, Panels, build, settings
from train_optimization import extract_features

from pidefense.data.multisource import SourceRecord
from pidefense.models.checkpoint import load_checkpoint, save_checkpoint
from pidefense.models.extended import train_sparse
from pidefense.models.neural import NeuralDetector, TorchValue, torch_backend
from pidefense.provenance import provenance, sha256, split_digest, write_metadata
from pidefense.rng import SimRNG

BASE = Path("results/multilingual_v3/A/xlm-roberta-base")
RUN = OUTPUT / "run"


@dataclass(frozen=True)
class Trial:
    """One validation-locked decision rule and the identifier of its frozen linear head."""

    name: str
    head: str
    policy: Policy


def head_state(head: TorchValue) -> tuple[TorchValue, TorchValue]:
    """Keep only the two-class projection weights in memory for each trial."""
    return head.weight.detach().clone(), head.bias.detach().clone()


def set_head(head: TorchValue, state: tuple[TorchValue, TorchValue]) -> None:
    """Restore exactly one fitted projection without replacing the shared encoder."""
    with torch_backend().no_grad():
        head.weight.copy_(state[0])
        head.bias.copy_(state[1])


def head_scores(state: tuple[Any, Any], matrix: NDArray[np.float32]) -> FloatArray:
    """Apply the normal final linear layer and positive-class softmax to frozen features."""
    torch = torch_backend()
    with torch.inference_mode():
        values = torch.nn.functional.linear(torch.from_numpy(matrix), *state)
        return np.asarray(torch.softmax(values, dim=-1)[:, 1].tolist(), dtype=np.float64)


def fit_heads(
    head: TorchValue,
    train: NDArray[np.float32],
    labels: list[int],
    rng: SimRNG,
    config: dict[str, Any],
) -> dict[str, tuple[Any, Any]]:
    """Fit short AdamW schedules with identical seeded batch orders and class weights."""
    torch = torch_backend()
    base = head_state(head)
    states = {"base": base}
    features = torch.from_numpy(train)
    targets = torch.tensor(labels, dtype=torch.long)
    positives = sum(labels)
    weights = torch.tensor([len(labels) / (2 * n) for n in (len(labels) - positives, positives)])
    orders = [rng.generator.permutation(len(labels)) for _ in range(config["epochs"])]
    for rate in config["learning_rates"]:
        set_head(head, base)
        optimizer = torch.optim.AdamW(head.parameters(), lr=rate, weight_decay=0.01)
        for epoch, order in enumerate(orders, 1):
            for start in range(0, len(labels), 32):
                batch = order[start : start + 32]
                optimizer.zero_grad(set_to_none=True)
                loss = torch.nn.functional.cross_entropy(
                    head(features[batch]), targets[batch], weight=weights
                )
                loss.backward()
                optimizer.step()
            states[f"lr={rate:g}/epoch={epoch}"] = head_state(head)
    return states


def select_trials(
    validation: Validation,
    scores: dict[str, FloatArray],
    reviewer: FloatArray,
    baseline_threshold: float,
    margins: Sequence[float],
) -> tuple[list[Trial], Trial, list[dict[str, Any]]]:
    """Select the head, bilingual cutoff and optional review band exclusively on validation."""
    single = {name: Policy(validation.threshold(values)) for name, values in scores.items()}
    head = min(
        (name for name in scores if name != "base"),
        key=lambda name: validation.rank(single[name], scores[name], reviewer),
    )
    trials = [
        Trial("baseline_A", "base", Policy(baseline_threshold)),
        Trial("threshold_only", "base", single["base"]),
        Trial("fine_tuned", head, single[head]),
    ]
    cascade = validation.cascade(scores[head], reviewer, single[head].threshold, margins)
    if cascade is not None:
        trials.append(Trial("two_stage", head, cascade))
    chosen = min(
        trials[1:], key=lambda trial: validation.rank(trial.policy, scores[trial.head], reviewer)
    )
    all_trials = [
        *(Trial(name, name, point) for name, point in single.items() if name != "base"),
        *trials,
    ]
    rows: list[dict[str, Any]] = []
    for trial in all_trials:
        recall, fpr = validation.measures(trial.policy.blocks(scores[trial.head], reviewer))
        rows.append({
            "variant": trial.name, "head": trial.head, **asdict(trial.policy),
            "recall": recall[0], "recall_en": recall[1], "recall_vi": recall[2],
            "fpr": fpr[0], "fpr_en": fpr[1], "fpr_vi": fpr[2],
            "review_fraction": float(trial.policy.reviewed(scores[trial.head]).mean()),
        })
    return trials, chosen, rows


def test_metrics(
    panel: str,
    records: Sequence[SourceRecord],
    trials: Sequence[Trial],
    scores: dict[str, FloatArray],
    reviewer: FloatArray,
) -> list[dict[str, Metric]]:
    """Score a frozen panel with the chosen cutoffs without re-tuning any policy."""
    rows: list[dict[str, Metric]] = []
    for trial in trials:
        primary = scores[trial.head]
        binary = trial.policy.margin > 0
        values = trial.policy.blocks(primary, reviewer).astype(float) if binary else primary
        grouped_rows = grouped([
            Scored(row.sample.label, float(value), row.sample.source, row.language)
            for row, value in zip(records, values, strict=True)
        ], 0.5 if binary else trial.policy.threshold)
        for row in grouped_rows:
            if binary:
                row.update(threshold=trial.policy.threshold, roc_auc=None)
            rows.append({"panel": panel, "variant": trial.name, **row})
    return rows


def promotion(
    rows: Sequence[dict[str, Metric]], chosen: str, tolerance: float
) -> list[dict[str, Any]]:
    """Check all, English and Vietnamese against A on both test panels before changing defaults."""
    indexed = {(r["panel"], r["variant"], r["group_by"], r["group"]): r for r in rows}
    checks = []
    for panel in ("new_test", "e09"):
        for group_by, group in (("all", "all"), ("lang", "en"), ("lang", "vi")):
            before = indexed[panel, "baseline_A", group_by, group]
            after = indexed[panel, chosen, group_by, group]
            for key, delta in (("recall", 0.0), ("fpr", tolerance)):
                old, new = before[key], after[key]
                checks.append({
                    "panel": panel, "group": group, "metric": key, "baseline": old,
                    "candidate": new,
                    "passed": isinstance(old, float) and isinstance(new, float)
                    and ((new >= old) if key == "recall" else (new <= old + delta)),
                })
    return checks


def require_data_evidence(panels: Panels) -> None:
    """Tie this run to the already-generated and hashed data preflight."""
    path = OUTPUT / "data.metadata.json"
    meta = json.loads(path.read_bytes())
    if meta["split_digest"] != split_digest(panels.splits()):
        raise ValueError("Current split membership differs from the data preflight")


def run() -> None:
    """Fit a CPU-feasible head/reviewer and save reproducible, aggregate-only evidence."""
    if RUN.exists():
        raise FileExistsError(f"Hardening run already exists at {RUN}")
    config = settings()
    panels, rng, audit = build(config)
    require_data_evidence(panels)
    base = json.loads((BASE / "metadata.json").read_bytes())
    torch_backend().set_num_threads(config["threads"])
    detector = load_checkpoint(BASE)
    if not isinstance(detector, NeuralDetector):
        raise TypeError("Expected the fitted XLM-RoBERTa A detector")
    head = detector.model.classifier.out_proj
    print(f"Extracting frozen train features: {len(panels.train)}", flush=True)
    x = extract_features(detector, panels.train, layer=head)
    print(f"Extracting frozen validation features: {len(panels.validation)}", flush=True)
    val = extract_features(detector, panels.validation, layer=head)
    heads = fit_heads(head, x, [row.sample.label for row in panels.train], rng, config)
    reviewer, _ = train_sparse(
        [row.sample for row in panels.train], [row.sample for row in panels.validation],
        rng.generator, kind="logreg"
    )
    validation = Validation(panels.validation, config["validation_max_fpr"])
    trials, chosen, tuning = select_trials(
        validation,
        {name: head_scores(state, val) for name, state in heads.items()},
        np.asarray(reviewer.score_batch([row.sample.text for row in panels.validation])),
        base["threshold"], config["review_margins"],
    )
    with TemporaryDirectory(dir=OUTPUT, prefix=".candidate-") as directory:
        stage = Path(directory) / "run"
        validation_file = stage / "validation_trials.csv"
        locked_file = stage / "validation_lock.json"
        write_csv(validation_file, tuning)
        write_json(locked_file, {
            "selected": asdict(chosen), "trials": [asdict(trial) for trial in trials],
            "data_metadata_sha256": sha256(OUTPUT / "data.metadata.json"),
            "validation_trials_sha256": sha256(validation_file),
        })
        print(f"Locked on validation: {chosen.name} ({chosen.head})", flush=True)
        rows: list[dict[str, Metric]] = []
        for panel, records in (("new_test", panels.new_test), ("e09", panels.e09)):
            print(f"Scoring frozen {panel}: {len(records)}", flush=True)
            matrix = extract_features(detector, records, layer=head)
            rows.extend(test_metrics(
                panel, records, trials,
                {name: head_scores(heads[name], matrix) for name in {r.head for r in trials}},
                np.asarray(reviewer.score_batch([row.sample.text for row in records])),
            ))
        checks = promotion(rows, chosen.name, config["test_fpr_tolerance"])
        passed = all(item["passed"] for item in checks)
        write_csv(stage / "test_metrics.csv", rows)
        write_json(stage / "test_gate.json", {"passed": passed, "checks": checks})

        config["baseline_metadata_sha256"] = sha256(BASE / "metadata.json")
        metadata = provenance(config, rng.seed, panels.splits(), {"threads": config["threads"]})
        metadata["data_exclusions"] = audit
        metadata["validation_lock_sha256"] = sha256(locked_file)
        checkpoint_meta = {
            **metadata, "threshold": chosen.policy.threshold, "threshold_partition": "validation",
            "passed_test_gate": passed, "release_status": "research_checkpoint",
        }
        set_head(head, heads[chosen.head])
        detector.settings = {**detector.settings, "head_schedule": chosen.head}
        save_checkpoint(detector, stage / "primary", checkpoint_meta)
        save_checkpoint(reviewer, stage / "reviewer", {
            **checkpoint_meta,
            "threshold": chosen.policy.reviewer_threshold,
            "passed_test_gate": False,
        })
        if chosen.policy.margin:
            write_json(stage / "cascade.json", {
                "primary_kind": "xlm-roberta-base",
                "primary_metadata_sha256": sha256(stage / "primary/metadata.json"),
                "reviewer_kind": "logreg",
                "reviewer_checkpoint": (RUN / "reviewer").as_posix(),
                "reviewer_metadata_sha256": sha256(stage / "reviewer/metadata.json"),
                "margin": chosen.policy.margin,
                "reviewer_threshold": chosen.policy.reviewer_threshold,
            })
        stage.rename(RUN)
    write_metadata(RUN / "metadata.json", metadata, [
        RUN / name for name in (
            "validation_trials.csv", "validation_lock.json", "test_metrics.csv", "test_gate.json",
            "primary/metadata.json", "reviewer/metadata.json",
        )
    ] + ([RUN / "cascade.json"] if chosen.policy.margin else []))
    print(f"Completed: {chosen.name} | held-out gate: {passed}", flush=True)


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    run()
