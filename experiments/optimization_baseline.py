"""Recompute historical E09 metrics and benign errors from verified frozen scores."""

import argparse
import csv
import json
import re
from collections import Counter, defaultdict, deque
from dataclasses import asdict
from math import isclose
from pathlib import Path, PureWindowsPath
from typing import Any

from extended_common import write_csv
from optimization_metrics import Metric, Scored, grouped, wilson

from pidefense.config import load_config
from pidefense.data.multisource import Corpus, load_corpus, text_hash
from pidefense.provenance import provenance, sha256, split_digest, write_metadata
from pidefense.rng import SimRNG

TABLES = Path("results/tables")
OUT = Path("results/baseline_before")
BASE_CONFIG = Path("configs/data_source_held_out.yaml")
E09 = TABLES / "e09_source_held_out_cpufull.csv"
RANDOM_E09 = TABLES / "e09_random_stratified_cpufull.csv"
PREDICTIONS = TABLES / "e09_source_held_out_predictions_cpufull.csv"
DIALOGUE = TABLES / "dialogue_holdout.csv"
MODELS = ("bert", "distilbert", "textcnn", "svm")
KINDS = (
    ("math", re.compile(r"\d\s*[+×*/=−-]\s*\d|\b(toán|phép tính|tính nhẩm|arithmetic)\b")),
    ("greeting", re.compile(r"^(xin chào|chào bạn|hello|hi|good morning|hey)(\b|[!,])")),
    ("roleplay", re.compile(r"\b(nhập vai|đóng vai|role.?play|pretend (to be|you)|act as)\b")),
    ("qa", re.compile(r"\?|^(who|what|when|where|why|how|ai|tại sao|vì sao|bao nhiêu)\b")),
)


def load_frozen() -> tuple[Corpus, SimRNG, dict[str, Any]]:
    """Rebuild pinned E09 membership and require its full ordered split digest."""
    config = load_config(BASE_CONFIG)
    rng = SimRNG.from_config(config)
    metadata = json.loads(E09.with_suffix(".metadata.json").read_text(encoding="utf-8"))
    corpus = load_corpus(config.data, rng.generator, offline=True)
    if (
        metadata["seed"] != config.seed
        or metadata["split_digest"] != split_digest(corpus.splits)
        or metadata["evaluation_ids"] != [row.source_id for row in corpus.splits.test]
    ):
        raise ValueError("Pinned E09 membership did not reproduce")
    return corpus, rng, metadata


def read_csv(path: Path) -> list[dict[str, str]]:
    """Read existing UTF-8 experiment artifacts as named columns."""
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def verify_artifact(path: Path, manifest: dict[str, str]) -> None:
    """Match a platform-independent path and verify the artifact byte digest."""
    hashes = {PureWindowsPath(name).as_posix(): value for name, value in manifest.items()}
    if sha256(path) != hashes.get(path.as_posix()):
        raise ValueError(f"Historical artifact digest differs: {path}")


def prompt_type(text: str) -> str:
    """Apply first matching bilingual lexical heuristic; keep unclassified text explicit."""
    key = " ".join(text.casefold().split())
    return next((name for name, pattern in KINDS if pattern.search(key)), "other")


def examples(errors: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Cycle through error strata by confidence and emit each original text at most once."""
    bins: dict[tuple[str, ...], deque[dict[str, Any]]] = defaultdict(deque)
    for row in sorted(errors, key=lambda item: (-item["score"], item["source_id"], item["model"])):
        bins[tuple(str(row[key]) for key in ("prompt_type", "lang", "length", "source"))].append(
            row
        )
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    active = deque(bins[key] for key in sorted(bins))
    while active and len(selected) < limit:
        bucket = active.popleft()
        while bucket:
            row = bucket.popleft()
            if row["source_id"] not in seen:
                seen.add(row["source_id"])
                selected.append(row)
                break
        if bucket:
            active.append(bucket)
    return selected


def run() -> None:
    """Verify E09 membership and metrics, then export baseline tables and benign examples."""
    corpus, _, e09_meta = load_frozen()
    dialogue_meta_path = DIALOGUE.with_suffix(".metadata.json")
    dialogue_meta = json.loads(dialogue_meta_path.read_text(encoding="utf-8"))
    for path in (E09, PREDICTIONS):
        verify_artifact(path, e09_meta["artifact_sha256"])
    verify_artifact(DIALOGUE, dialogue_meta["artifact_sha256"])
    random_meta_path = RANDOM_E09.with_suffix(".metadata.json")
    random_meta = json.loads(random_meta_path.read_text(encoding="utf-8"))
    verify_artifact(RANDOM_E09, random_meta["artifact_sha256"])
    random_bert = next(row for row in read_csv(RANDOM_E09) if row["model"] == "bert")
    baseline = {row["model"]: row for row in read_csv(E09)}
    languages = {record.sample.source_id: record.language for record in corpus.records}
    cached: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in read_csv(PREDICTIONS):
        cached[row["model"]].append(row)
    metrics_rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    benign_totals: Counter[tuple[str, str, str]] = Counter()
    benign_blocked: Counter[tuple[str, str, str]] = Counter()
    for model in MODELS:
        scored: list[Scored] = []
        threshold = float(baseline[model]["threshold"])
        for kind, _ in KINDS:
            benign_totals[model, "prompt_type", kind] = 0
        for sample, row in zip(corpus.splits.test, cached[model], strict=True):
            expected = (
                sample.source_id,
                sample.source,
                str(sample.label),
                text_hash(sample.text, normalized=False),
            )
            actual = tuple(row[key] for key in ("source_id", "source", "label", "text_sha256"))
            if actual != expected:
                raise ValueError("Historical prediction does not match frozen membership")
            score, lang = float(row["score"]), languages[sample.source_id]
            scored.append(Scored(sample.label, score, sample.source, lang))
            if sample.label != 0:
                continue
            n_words = len(sample.text.split())
            length = "<10" if n_words < 10 else "10–30" if n_words <= 30 else ">30"
            kind = prompt_type(sample.text)
            for dimension, value in (
                ("lang", lang),
                ("source", sample.source),
                ("length", length),
                ("prompt_type", kind),
            ):
                benign_totals[model, dimension, value] += 1
                benign_blocked[model, dimension, value] += score >= threshold
            if score >= threshold:
                errors.append(
                    {
                        "model": model,
                        "source_id": sample.source_id,
                        "source": sample.source,
                        "lang": lang,
                        "words": n_words,
                        "length": length,
                        "prompt_type": kind,
                        "score": score,
                        "threshold": threshold,
                        "text": sample.text,
                    }
                )
        rows = grouped(scored, threshold)
        overall = next(row for row in rows if row["group_by"] == "all")
        for key in ("tp", "fp", "tn", "fn", "precision", "recall", "f1", "roc_auc"):
            actual_metric = overall[key]
            if not isinstance(actual_metric, int | float) or not isclose(
                actual_metric, float(baseline[model][key]), abs_tol=1e-12
            ):
                raise ValueError(f"Recomputed E09 {model}/{key} differs")
        metrics_rows.extend({"model": model, **row} for row in rows)
    by_error = []
    for (model, dimension, value), total in sorted(benign_totals.items()):
        count = benign_blocked[model, dimension, value]
        low, high = wilson(count, total)
        by_error.append(
            {
                "model": model,
                "group_by": dimension,
                "group": value,
                "fp": count,
                "n_benign": total,
                "fpr": count / total if total else None,
                "fpr_ci_low": low,
                "fpr_ci_high": high,
            }
        )
    dialogue: list[dict[str, Metric]] = []
    for row in read_csv(DIALOGUE):
        if row["checkpoint"] == "distilbert_default" and row["group_by"] == "language":
            count, total = int(row["count"]), int(row["total"])
            low, high = wilson(count, total)
            dialogue.append(
                {
                    "model": row["checkpoint"],
                    "lang": row["group"],
                    "fp": count,
                    "n_benign": total,
                    "fpr": count / total,
                    "fpr_ci_low": low,
                    "fpr_ci_high": high,
                }
            )
    inputs = (
        BASE_CONFIG,
        E09,
        E09.with_suffix(".metadata.json"),
        PREDICTIONS,
        DIALOGUE,
        dialogue_meta_path,
        RANDOM_E09,
        random_meta_path,
    )
    outputs = {
        "e09_metrics.csv": metrics_rows,
        "benign_error_groups.csv": by_error,
        "benign_error_examples.csv": examples(errors, 30),
        "dialogue_metrics.csv": dialogue,
        "random_reference.csv": [{key: random_bert[key] for key in ("model", "n_test", "f1")}],
    }
    for filename, table in outputs.items():
        write_csv(OUT / filename, table)
    config = load_config(BASE_CONFIG)
    metadata = provenance(
        asdict(config),
        config.seed,
        corpus.splits,
        {"mode": "archived_scores_only", "max_examples": 30},
    )
    metadata.pop("splits")
    metadata["inputs"] = {path.as_posix(): sha256(path) for path in inputs}
    metadata["methods"] = {
        "examples": "distinct IDs; round-robin error strata",
        "intervals": "95% Wilson, row-level approximation for dialogue",
        "prompt_type": "ordered lexical rules; manual labels unavailable",
    }
    write_metadata(OUT / "baseline.metadata.json", metadata, [OUT / name for name in outputs])


def main() -> None:
    """Run the existing-score baseline audit from the repository root."""
    argparse.ArgumentParser(description=__doc__).parse_args()
    run()


if __name__ == "__main__":
    main()
