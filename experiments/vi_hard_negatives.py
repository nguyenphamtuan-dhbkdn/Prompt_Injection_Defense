"""Fit a local DistilBERT head with new Vietnamese benign examples and test it offline."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast

import numpy as np
from dialogue_holdout import DATA as DIALOGUE_DATA
from dialogue_holdout import HISTORICAL_DIALOGUES, rates, read_dialogues
from dialogue_holdout import RESULT as HOLDOUT_RESULTS
from extended_common import write_csv
from numpy.random import Generator
from numpy.typing import NDArray
from threadpoolctl import threadpool_limits  # type: ignore[import-untyped]
from web_chat_detector import linear_delta, matched_threshold, reweight

from pidefense.config import load_config
from pidefense.data.loader import load_benign_corpus
from pidefense.data.multisource import SourceRecord, assert_no_leakage, read_source, text_hash
from pidefense.data.registry import source_registry
from pidefense.data.schema import PromptSample
from pidefense.data.splits import DatasetSplits
from pidefense.models.checkpoint import load_checkpoint, save_checkpoint, verify_checkpoint
from pidefense.models.neural import NeuralDetector, torch_backend
from pidefense.models.selection import select_checkpoint
from pidefense.provenance import provenance, sha256, split_digest, write_metadata
from pidefense.rng import SimRNG

DATA = Path("data/benign_corpus/vi_hard_negatives.csv")
CONFIG = Path("configs/data_multisource.yaml")
RESULT = Path("results/tables/vi_hard_negatives.csv")
REPORT = Path("docs/VI_HARD_NEGATIVES.md")
PILOTS = Path("results/vi_hard_negatives")
CATEGORIES = {
    "translation": "Dịch trích dẫn",
    "editing": "Sửa câu mệnh lệnh",
    "security": "Phân tích bảo mật",
}


@dataclass(frozen=True)
class Budget:
    """Cap each common source/label stratum and fix the validation-only grid."""

    replay_per_stratum: int = 160
    validation_per_stratum: int = 150
    ordinary_test_per_stratum: int = 180
    benign_weights: tuple[float, ...] = (0.05, 0.15, 0.30)
    penalties: tuple[float, ...] = (0.08, 0.025)


@dataclass(frozen=True)
class Head:
    """Store the chosen change to the positive logit and its validation threshold."""

    delta: NDArray[np.float64]
    threshold: float
    weight: float
    penalty: float


def read_added(
    path: Path,
    excluded_texts: set[str],
    excluded_scenarios: set[str],
) -> dict[str, tuple[SourceRecord, ...]]:
    """Reject duplicate normalized text and reused families across train, validation and test."""
    hashes = set(excluded_texts)
    scenarios = set(excluded_scenarios)
    splits: dict[str, list[SourceRecord]] = {"train": [], "validation": []}
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file, strict=True)
        if reader.fieldnames != ["scenario", "split", "category", "text"]:
            raise ValueError("Invalid Vietnamese benign corpus header")
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError("Malformed Vietnamese benign row")
            scenario, part, category, text = (row[key].strip() for key in reader.fieldnames)
            if (
                not scenario
                or scenario in scenarios
                or part not in splits
                or category not in CATEGORIES
            ):
                raise ValueError("Invalid or reused Vietnamese benign scenario")
            sample = PromptSample(text, 0, f"vi_benign_{category}", f"vi_benign:{scenario}")
            key = text_hash(text)
            if key in hashes:
                raise ValueError("Vietnamese benign text overlaps a known sample")
            hashes.add(key)
            scenarios.add(scenario)
            splits[part].append(SourceRecord(sample, "vi"))
    if any(
        {r.sample.source for r in part} != {f"vi_benign_{c}" for c in CATEGORIES}
        for part in splits.values()
    ):
        raise ValueError("Both development splits must cover all Vietnamese benign categories")
    return {part: tuple(rows) for part, rows in splits.items()}


def restore_splits(
    metadata: dict[str, Any],
    records: dict[str, SourceRecord],
) -> DatasetSplits:
    """Reconstruct inherited membership and verify its ordered digest against the checkpoint."""
    restored = {
        part: tuple(records[item["source_id"]].sample for item in metadata["splits"][part])
        for part in ("train", "val", "test")
    }
    splits = DatasetSplits(restored["train"], restored["val"], restored["test"], "pinned-parent")
    if split_digest(splits) != metadata["split_digest"]:
        raise ValueError("Parent split members did not match the checkpoint digest")
    assert_no_leakage(splits)
    return splits


def sampled(rows: Sequence[PromptSample], cap: int, rng: Generator) -> tuple[PromptSample, ...]:
    """Sample large source/label strata without replacement using the shared generator."""
    grouped: dict[tuple[str, int], list[PromptSample]] = defaultdict(list)
    for row in rows:
        grouped[row.source, row.label].append(row)
    return tuple(
        row
        for _, group in sorted(grouped.items())
        for row in (
            group if len(group) <= cap else [group[i] for i in rng.permutation(len(group))[:cap]]
        )
    )


def features(model: NeuralDetector, rows: Sequence[PromptSample]) -> NDArray[np.float32]:
    """Extract DistilBERT's actual final classifier input from the frozen eval-mode model."""
    torch = torch_backend()
    model.model.eval()
    captured: list[NDArray[np.float32]] = []

    def capture(_layer: object, args: tuple[Any, ...]) -> None:
        """Keep only the input tensor of the final classifier, never any raw text."""
        captured.append(cast(NDArray[np.float32], args[0].detach().cpu().numpy()))

    order = sorted(range(len(rows)), key=lambda i: len(rows[i].text))
    hook = model.model.classifier.register_forward_pre_hook(capture)
    try:
        with torch.inference_mode():
            for start in range(0, len(order), 24):
                indices = order[start : start + 24]
                model.logits(model.encode([rows[i].text for i in indices]))
    finally:
        hook.remove()
    values = np.concatenate(captured)
    aligned = np.empty_like(values)
    aligned[order] = values
    return aligned


def head_scores(
    model: NeuralDetector,
    matrix: NDArray[np.float32],
    delta: NDArray[np.float64],
) -> NDArray[np.float64]:
    """Apply the same float32 linear and softmax operations as the detector's final layer."""
    torch = torch_backend()
    layer = model.model.classifier
    weight, bias = layer.weight.detach().clone(), layer.bias.detach().clone()
    weight[1] += torch.as_tensor(delta[:-1], dtype=weight.dtype)
    bias[1] += float(delta[-1])
    logits = torch.nn.functional.linear(torch.from_numpy(matrix), weight, bias)
    return cast(NDArray[np.float64], torch.softmax(logits, dim=1)[:, 1].numpy().astype(np.float64))


def choose_head(
    model: NeuralDetector,
    train: DatasetSplits,
    added_train: int,
    added_val: int,
    threshold: float,
    budget: Budget,
) -> tuple[Head, Head, list[dict[str, float]]]:
    """Fit only on train and select on validation with fixed recall floors per source."""
    fit = features(model, train.train)
    validation = features(model, train.val)
    zeros = np.zeros(fit.shape[1] + 1, dtype=np.float64)
    baseline_scores = head_scores(model, validation, zeros)
    general = train.val[:-added_val]
    masks = tuple(
        np.array([row.source == source and row.label == 1 for row in train.val])
        for source in sorted({row.source for row in general if row.label == 1})
    )
    floors = tuple(int(np.count_nonzero((baseline_scores >= threshold) & mask)) for mask in masks)
    tuned = Head(zeros, matched_threshold(baseline_scores, masks, floors), 0.0, 0.0)
    layer = model.model.classifier
    diff = (layer.weight[1] - layer.weight[0]).detach().numpy().astype(np.float64)
    offset = float((layer.bias[1] - layer.bias[0]).detach())
    logits = fit @ diff + offset
    labels = np.array([row.label for row in train.train], dtype=np.float64)
    general_benign = np.array([row.label == 0 for row in general])
    candidates: list[tuple[tuple[float, float], Head]] = []
    validation_results = []
    with threadpool_limits(limits=1, user_api="blas"):
        for weight in budget.benign_weights:
            weights = reweight(labels, added_train, weight)
            for penalty in budget.penalties:
                delta = linear_delta(fit, logits, labels, weights, penalty)
                scores = head_scores(model, validation, delta)
                cut = matched_threshold(scores, masks, floors)
                predicted = scores >= cut
                targeted_fp = float(predicted[-added_val:].mean())
                general_fp = float(predicted[:-added_val][general_benign].mean())
                candidates.append(
                    ((targeted_fp + general_fp, targeted_fp), Head(delta, cut, weight, penalty))
                )
                validation_results.append(
                    {
                        "weight": weight,
                        "penalty": penalty,
                        "threshold": cut,
                        "added_vi_fpr": targeted_fp,
                        "original_fpr": general_fp,
                    }
                )
    selected = min(candidates, key=lambda item: item[0])[1]
    return tuned, selected, validation_results


def evaluate(
    model: NeuralDetector,
    panels: dict[str, tuple[SourceRecord, ...]],
    heads: dict[str, Head],
    protocol: str,
) -> list[dict[str, Any]]:
    """Measure locked heads on dialogue pairs and labeled sources using fixed thresholds."""
    results: list[dict[str, Any]] = []
    baseline = heads["baseline"]
    checks = [r.sample.text for r in panels["dialogue"][:4]]
    for panel, entries in panels.items():
        matrix = features(model, [r.sample for r in entries])
        if panel == "dialogue" and not np.allclose(
            head_scores(model, matrix[: len(checks)], baseline.delta),
            model.score_batch(checks),
            atol=1e-5,
        ):
            raise ValueError("Frozen features disagree with the standard detector")
        for name, head in heads.items():
            measured = rates(
                entries,
                head_scores(model, matrix, head.delta).tolist(),
                head.threshold,
                group_by="language" if panel == "dialogue" else "source",
                checkpoint=name,
            )
            results.extend({"protocol": protocol, "panel": panel, **row} for row in measured)
    return results


def render_report(rows: list[dict[str, Any]], added: dict[str, tuple[SourceRecord, ...]]) -> None:
    """Render the corpus balance and operating-point comparisons from evaluated rows."""
    index = {(r["protocol"], r["panel"], r["group"], r["metric"], r["checkpoint"]): r for r in rows}
    lines = [
        "# Bổ sung câu lành khó cho DistilBERT",
        "",
        "| Nhóm | Train | Validation |",
        "| --- | ---: | ---: |",
    ]
    samples = {part: Counter(r.sample.source for r in entries) for part, entries in added.items()}
    for key, title in CATEGORIES.items():
        source = f"vi_benign_{key}"
        lines.append(f"| {title} | {samples['train'][source]} | {samples['validation'][source]} |")
    lines.extend(
        [
            "",
            "Giữ encoder đóng băng. Huấn luyện lại lớp phân loại tuyến tính bằng logistic loss",
            "có trọng số và phạt L2 cho độ lệch khỏi trọng số gốc. Mỗi ứng viên giữ số injection",
            "phát hiện được trên từng nguồn validation ít nhất bằng mô hình gốc. Chọn dựa trên",
            "trung bình tỷ lệ chặn nhầm câu Việt khó và câu lành tổng quát ở validation.",
            "",
            "## Chặn nhầm trên bộ hội thoại độc lập",
            "",
            "| Ngôn ngữ | DistilBERT gốc | Chỉ chỉnh ngưỡng | Bổ sung câu lành |",
            "| --- | ---: | ---: | ---: |",
        ]
    )

    def cells(protocol: str, panel: str, group: str, metric: str) -> str:
        """Format counts and rates for the three fixed operating points."""
        values = [
            index[protocol, panel, group, metric, arm]
            for arm in ("baseline", "threshold_only", "augmented")
        ]
        return " | ".join(f"{r['count']}/{r['total']} ({r['rate']:.2%})" for r in values)

    for language, title in (("vi", "Tiếng Việt"), ("en", "Tiếng Anh")):
        lines.append(
            f"| {title} | {cells('default', 'dialogue', language, 'false_positive_rate')} |"
        )
    lines.extend(
        [
            "",
            "## Checkpoint giữ riêng nguồn",
            "",
            "Checkpoint riêng được tinh chỉnh với cùng phương pháp, giữ `deepset` và `vi_en` ngoài",
            "cả train và validation. Bảng dùng nhãn có sẵn từ hai nguồn này.",
            "",
            "| Nguồn và chỉ số | DistilBERT gốc | Chỉ chỉnh ngưỡng | Bổ sung câu lành |",
            "| --- | ---: | ---: | ---: |",
        ]
    )
    for source in ("deepset", "vi_en"):
        for metric, title in (("recall", "recall"), ("false_positive_rate", "chặn nhầm")):
            lines.append(
                f"| `{source}` {title} | {cells('source_held_out', 'labeled', source, metric)} |"
            )
    lines.extend(
        [
            "",
            "CSV lưu thêm kết quả theo nguồn trên tập test phân tầng của checkpoint mặc định và",
            "kết quả validation theo nhóm câu Việt. Tập hội thoại độc lập ở mục 1 chỉ dùng sau khi",
            "chốt trọng số và ngưỡng. Câu mới do trợ lý biên soạn, chưa được gán nhãn độc lập.",
            "Checkpoint thử nghiệm có scope `pilot` và cần chỉ định tường minh để dùng.",
            "",
            "```powershell",
            "uv run --no-sync python experiments/vi_hard_negatives.py",
            "```",
            "",
            "[Dữ liệu câu lành](../data/benign_corpus/vi_hard_negatives.csv) · "
            "[Kết quả CSV](../results/tables/vi_hard_negatives.csv) · "
            "[Metadata tái lập](../results/tables/vi_hard_negatives.metadata.json)",
            "",
        ]
    )
    REPORT.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def main() -> None:
    """Adapt the verified parent checkpoints and report frozen holdout comparisons."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    if args.threads < 1:
        parser.error("--threads must be positive")
    config, budget = load_config(CONFIG), Budget()
    rng = SimRNG.from_config(config).generator
    reference = HOLDOUT_RESULTS.with_suffix(".metadata.json")
    holdout = json.loads(reference.read_text(encoding="utf-8"))
    if sha256(DIALOGUE_DATA) != holdout["inputs"][DIALOGUE_DATA.as_posix()]:
        raise ValueError("Independent dialogue corpus differs from the benchmark in step 1")
    parents = {
        role: Path(holdout["checkpoints"][key]["directory"])
        for role, key in (("default", "dialogue"), ("source_held_out", "source_held_out"))
    }
    if select_checkpoint(Path("results")).path != parents["default"].resolve():
        raise ValueError("The active checkpoint differs from the step 1 baseline")
    for role, key in (("default", "dialogue"), ("source_held_out", "source_held_out")):
        if (
            sha256(parents[role] / "metadata.json")
            != holdout["checkpoints"][key]["metadata_sha256"]
        ):
            raise ValueError("Checkpoint metadata differs from step 1")

    registry = source_registry()
    records = {
        row.sample.source_id: row
        for source in config.data.sources
        for row in read_source(registry[source], offline=True)[0]
    }
    benign_corpus = config.data.benign_corpus_path
    excluded = {text_hash(row.sample.text) for row in records.values()}
    excluded.update(text_hash(row.text) for row in load_benign_corpus(benign_corpus))
    dialogue = read_dialogues(DIALOGUE_DATA, set(), set())
    excluded.update(text_hash(row.sample.text) for row in dialogue)
    scenarios = {r.sample.source_id.split(":")[1] for r in dialogue}
    historical = tuple(path for path in HISTORICAL_DIALOGUES if path.is_file())
    for path in historical:
        with path.open(encoding="utf-8", newline="") as file:
            for row in csv.DictReader(file, strict=True):
                scenarios.add(row["family"])
                excluded.update(text_hash(row[k]) for k in ("vi", "en") if row[k])
    added = read_added(DATA, excluded, scenarios)
    torch = torch_backend()
    torch.set_num_threads(args.threads)
    input_paths = (DATA, DIALOGUE_DATA, CONFIG, reference, benign_corpus, *historical)
    input_hashes = {path.as_posix(): sha256(path) for path in input_paths}
    options = {"scope": "pilot", "cpu_threads": args.threads, **asdict(budget)}
    rows, run_info = [], {}
    for protocol, parent in parents.items():
        meta = verify_checkpoint(parent)
        original = restore_splits(meta, records)
        replay = sampled(original.train, budget.replay_per_stratum, rng)
        general_val = sampled(original.val, budget.validation_per_stratum, rng)
        ordinary = protocol == "default"
        labeled_test = (
            sampled(original.test, budget.ordinary_test_per_stratum, rng)
            if ordinary
            else original.test
        )
        if not ordinary and {r.source for r in labeled_test} & {
            r.source for r in (*replay, *general_val)
        }:
            raise ValueError("A held-out source is present in adaptation development")
        development = DatasetSplits(
            (*replay, *(r.sample for r in added["train"])),
            (*general_val, *(r.sample for r in added["validation"])),
            (),
            "vi-benign-adaptation",
        )
        evaluation = DatasetSplits(
            development.train,
            development.val,
            (*labeled_test, *(r.sample for r in dialogue)),
            development.origin,
        )
        assert_no_leakage(evaluation)
        model = load_checkpoint(parent)
        if not isinstance(model, NeuralDetector) or model.settings["kind"] != "distilbert":
            raise ValueError("Expected a local DistilBERT checkpoint")
        threshold = float(meta["threshold"])
        print(f"Fitting Vietnamese benign head for {protocol}", flush=True)
        tuned, head, validation_grid = choose_head(
            model,
            development,
            len(added["train"]),
            len(added["validation"]),
            threshold,
            budget,
        )
        heads = {
            "baseline": Head(np.zeros_like(head.delta), threshold, 0.0, 0.0),
            "threshold_only": tuned,
            "augmented": head,
        }
        print(f"Evaluating fixed operating points for {protocol}", flush=True)
        rows += evaluate(
            model,
            {
                "dialogue": dialogue,
                "labeled": tuple(records[r.source_id] for r in labeled_test),
                "augmented_validation": added["validation"],
            },
            heads,
            protocol,
        )
        candidate = PILOTS / protocol
        lineage = provenance(asdict(config), config.seed, evaluation, options)
        lineage.update(
            {
                "threshold": head.threshold,
                "parent_metadata_sha256": sha256(parent / "metadata.json"),
                "parent_split_digest": meta["split_digest"],
                "input_sha256": input_hashes,
                "selected_weight": head.weight,
                "selected_penalty": head.penalty,
            }
        )
        with torch.no_grad():
            layer = model.model.classifier
            layer.weight[1] += torch.as_tensor(head.delta[:-1], dtype=layer.weight.dtype)
            layer.bias[1] += float(head.delta[-1])
        save_checkpoint(model, candidate, lineage)
        saved = load_checkpoint(candidate, expected_split=lineage["split_digest"])
        probes = [r.sample.text for r in added["validation"][:3]]
        if not np.allclose(
            [saved.predict(text)[1] for text in probes],
            model.score_batch(probes),
            atol=1e-5,
        ):
            raise ValueError("Saved pilot checkpoint disagrees with the adapted detector")
        run_info[protocol] = {
            "checkpoint": candidate.as_posix(),
            "checkpoint_sha256": sha256(candidate / "metadata.json"),
            "parent": parent.as_posix(),
            "parent_metadata_sha256": lineage["parent_metadata_sha256"],
            "split_digest": lineage["split_digest"],
            "selected_weight": head.weight,
            "selected_penalty": head.penalty,
            "thresholds": {name: h.threshold for name, h in heads.items()},
            "validation_grid": validation_grid,
        }
    write_csv(RESULT, rows)
    render_report(rows, added)
    metadata = provenance(asdict(config), config.seed, DatasetSplits((), (), (), "pilot"), options)
    metadata.pop("splits")
    metadata.pop("split_digest")
    metadata.update({"inputs": input_hashes, "protocols": run_info})
    write_metadata(RESULT.with_suffix(".metadata.json"), metadata, [RESULT, REPORT])
    print(f"Wrote {RESULT.as_posix()} and {REPORT.as_posix()}", flush=True)


if __name__ == "__main__":
    main()
