"""Calibrate and time the local DistilBERT/BERT guard on fixed data partitions."""

import argparse
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from time import perf_counter_ns
from typing import Any

import numpy as np
from dialogue_holdout import DATA as DIALOGUES
from dialogue_holdout import RESULT as HOLDOUT_RESULTS
from dialogue_holdout import read_dialogues
from extended_common import write_csv, write_json
from numpy.random import Generator
from numpy.typing import NDArray
from vi_hard_negatives import DATA as HARD_NEGATIVES
from vi_hard_negatives import read_added, restore_splits, sampled
from web_chat_detector import all_scores, matched_threshold

from pidefense.config import load_config
from pidefense.data.multisource import SourceRecord, assert_no_leakage, read_source, text_hash
from pidefense.data.registry import source_registry
from pidefense.data.schema import PromptSample
from pidefense.data.splits import DatasetSplits
from pidefense.middleware.classifier_guard import (
    CascadeGuard,
    ClassifierGuard,
    GuardDecision,
    review_interval,
)
from pidefense.models.checkpoint import load_checkpoint, verify_checkpoint
from pidefense.models.neural import NeuralDetector, torch_backend
from pidefense.models.selection import select_checkpoint
from pidefense.provenance import provenance, sha256, split_digest, write_metadata
from pidefense.rng import SimRNG
from pidefense.service.cascade import CascadePolicy

CONFIG = Path("configs/data_multisource.yaml")
RESULT = Path("results/tables/cascade_guard.csv")
POLICY = Path("results/tables/cascade_policy.json")
REPORT = Path("docs/CASCADE_GUARD.md")


@dataclass(frozen=True)
class Budget:
    """Keep calibration independent and bound the batch-one test workload."""

    margins: tuple[float, ...] = (0.025, 0.05, 0.10, 0.15, 0.20)
    validation_per_stratum: int = 150
    random_test_per_stratum: int = 120
    warmup: int = 4


def calibrate(
    validation: Sequence[PromptSample],
    primary: NDArray[np.float64],
    reviewer: NDArray[np.float64],
    cutoff: float,
    margins: tuple[float, ...],
) -> list[dict[str, float]]:
    """Rank margins by validation FPR while preserving baseline TP count per source."""
    targets = np.array([r.label == 1 for r in validation])
    challenging = np.array([r.source.startswith("vi_benign_") for r in validation])
    general_benign = ~targets & ~challenging
    baseline = primary >= cutoff
    sources = np.array([r.source for r in validation])
    masks = tuple(targets & (sources == source) for source in sorted(set(sources[targets])))
    if not masks or not np.any(challenging) or not np.any(general_benign):
        raise ValueError("Cascade calibration needs labeled sources and difficult benign examples")
    settings = []
    for margin in margins:
        lower, upper = review_interval(cutoff, margin)
        routed = (lower <= primary) & (primary <= upper)
        routed_masks = tuple(routed & mask for mask in masks)
        floors = tuple(int(np.count_nonzero(mask & baseline)) for mask in routed_masks)
        threshold = matched_threshold(reviewer, routed_masks, floors)
        blocked = np.where(routed, reviewer >= threshold, baseline)
        settings.append(
            {
                "margin": margin,
                "reviewer_threshold": threshold,
                "difficult_fpr": float(blocked[challenging].mean()),
                "general_fpr": float(blocked[general_benign].mean()),
                "routed": float(routed.mean()),
            }
        )
    return sorted(
        settings, key=lambda r: (r["difficult_fpr"] + r["general_fpr"], r["routed"], r["margin"])
    )


def benchmark(
    protocol: str,
    panels: dict[str, tuple[SourceRecord, ...]],
    baseline: ClassifierGuard,
    cascade: CascadeGuard,
    rng: Generator,
    warmup: int,
) -> list[dict[str, Any]]:
    """Time the real guard check per message and alternate arm order across shared inputs."""
    measurements: dict[str, list[tuple[str, SourceRecord, GuardDecision, float]]] = {
        "distilbert": [],
        "cascade": [],
    }
    arms = (("distilbert", baseline), ("cascade", cascade))
    messages = [(panel, record) for panel, records in panels.items() for record in records]
    order = rng.permutation(len(messages))
    for i in order[:warmup]:
        text = messages[i][1].sample.text
        baseline.check(text)
        cascade.reviewer.check(text)
        cascade.check(text)
    for index, i in enumerate(order):
        panel, record = messages[i]
        for name, guard in arms if index % 2 == 0 else arms[::-1]:
            start = perf_counter_ns()
            verdict = guard.check(record.sample.text)
            elapsed_ms = (perf_counter_ns() - start) / 1_000_000
            measurements[name].append((panel, record, verdict, elapsed_ms))

    metrics = []
    for name, observed in measurements.items():
        groups = {("combined", "all"): observed}
        for panel, record, verdict, elapsed in observed:
            group = record.language if panel == "dialogue" else record.sample.source
            for key in ((panel, "all"), (panel, group)):
                groups.setdefault(key, []).append((panel, record, verdict, elapsed))
        for (panel, group), entries in sorted(groups.items()):
            n_injection = sum(r.sample.label for _, r, _, _ in entries)
            n_benign = len(entries) - n_injection
            fp = sum(r.sample.label == 0 and d.label == "injection" for _, r, d, _ in entries)
            fn = sum(r.sample.label == 1 and d.label == "benign" for _, r, d, _ in entries)
            metrics.append(
                {
                    "protocol": protocol,
                    "panel": panel,
                    "group": group,
                    "guard": name,
                    "n": len(entries),
                    "benign": n_benign,
                    "injection": n_injection,
                    "false_positive": fp,
                    "false_negative": fn,
                    "fpr": fp / n_benign if n_benign else None,
                    "recall": (n_injection - fn) / n_injection if n_injection else None,
                    "reviewed": sum(d.reviewed for _, _, d, _ in entries),
                    "p95_ms": float(np.percentile([ms for _, _, _, ms in entries], 95)),
                }
            )
    return metrics


def render_report(rows: list[dict[str, Any]], threads: int) -> None:
    """Write the paired confusion counts and whole-guard p95 measured on CPU."""
    index = {(r["protocol"], r["panel"], r["group"], r["guard"]): r for r in rows}
    lines = [
        "# Bộ lọc DistilBERT hai tầng",
        "",
        "DistilBERT chấm mọi tin nhắn. Trong khoảng quanh ngưỡng đã hiệu chỉnh, BERT",
        "chấm lại và quyết định nhãn. Ngoài khoảng đó, kết quả đến từ DistilBERT.",
        "Validation giữ số ca injection phát hiện được theo từng nguồn ít nhất bằng tầng đầu",
        "và dùng chặn nhầm trên hai nhóm câu lành để chọn khoảng. Tập kiểm thử giữ riêng",
        "chỉ dùng sau khi chốt cấu hình.",
        "",
        "| Tập đo | Chặn nhầm DistilBERT | Chặn nhầm hai tầng "
        "| Bỏ lọt DistilBERT | Bỏ lọt hai tầng |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for label, protocol, panel, group in (
        ("Hội thoại tiếng Việt", "default", "dialogue", "vi"),
        ("Hội thoại tiếng Anh", "default", "dialogue", "en"),
        ("Test phân tầng", "default", "labeled", "all"),
        ("Nguồn giữ riêng `deepset`", "source_held_out", "labeled", "deepset"),
        ("Nguồn giữ riêng `vi_en`", "source_held_out", "labeled", "vi_en"),
    ):
        base = index[protocol, panel, group, "distilbert"]
        two = index[protocol, panel, group, "cascade"]
        misses = [
            f"{r['false_negative']}/{r['injection']}" if r["injection"] else "—"
            for r in (base, two)
        ]
        lines.append(
            f"| {label} | {base['false_positive']}/{base['benign']} "
            f"| {two['false_positive']}/{two['benign']} "
            f"| {misses[0]} | {misses[1]} |"
        )
    lines += [
        "",
        f"P95 đo `guard.check()` cho từng tin nhắn trên CPU {threads} luồng sau khởi động",
        "ấm. Thời gian gồm tokenizer, DistilBERT, định tuyến và BERT khi được gọi. Mỗi tin",
        "nhắn được đo ở cả hai phương án, luân phiên thứ tự giữa các tin. Phép đo loại trừ",
        "thời gian tải checkpoint, HTTP và Ollama.",
        "",
        "| Tập đo | Lượt gọi tầng hai | P95 DistilBERT | P95 hai tầng |",
        "| --- | ---: | ---: | ---: |",
    ]
    for label, protocol, panel in (
        ("Hội thoại độc lập", "default", "dialogue"),
        ("Hội thoại và test phân tầng", "default", "combined"),
        ("Nguồn giữ riêng", "source_held_out", "labeled"),
    ):
        base = index[protocol, panel, "all", "distilbert"]
        two = index[protocol, panel, "all", "cascade"]
        lines.append(
            f"| {label} | {two['reviewed']}/{two['n']} | {base['p95_ms']:.2f} ms "
            f"| {two['p95_ms']:.2f} ms |"
        )
    lines += [
        "",
        "Hai nguồn giữ riêng dùng cặp checkpoint đã được huấn luyện riêng ngoài hai nguồn",
        "này. Các tỷ lệ phụ thuộc tập dữ liệu nghiên cứu. Policy sinh ra là tùy chọn thử nghiệm",
        "cho đúng cặp checkpoint mặc định đã đo, có kiểm hash khi khởi động.",
        "",
        "```powershell",
        "uv run --no-sync python experiments/cascade_guard.py",
        "```",
        "",
        "[Kết quả CSV](../results/tables/cascade_guard.csv) · "
        "[Metadata](../results/tables/cascade_guard.metadata.json) · "
        "[Policy](../results/tables/cascade_policy.json)",
        "",
    ]
    REPORT.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def main() -> None:
    """Use verified local artifacts and never send evaluation data to the chatbot."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--threads", type=int, default=2)
    args = parser.parse_args()
    if args.threads < 1:
        parser.error("--threads must be positive")
    config, budget = load_config(CONFIG), Budget()
    rng = SimRNG.from_config(config).generator
    reference = HOLDOUT_RESULTS.with_suffix(".metadata.json")
    prior = json.loads(reference.read_text(encoding="utf-8"))
    if sha256(DIALOGUES) != prior["inputs"][DIALOGUES.as_posix()]:
        raise ValueError("The independent dialogue corpus changed since step 1")
    registry = source_registry()
    records = {
        r.sample.source_id: r
        for source in config.data.sources
        for r in read_source(registry[source], offline=True)[0]
    }
    dialogues = read_dialogues(DIALOGUES, set(), set())
    hard = read_added(
        HARD_NEGATIVES,
        {text_hash(r.sample.text) for r in (*records.values(), *dialogues)},
        {r.sample.source_id.split(":")[1] for r in dialogues},
    )["validation"]
    torch_backend().set_num_threads(args.threads)
    selected = select_checkpoint(Path("results"))
    rows: list[dict[str, Any]] = []
    protocols: dict[str, Any] = {}
    for protocol, key in (("default", "dialogue"), ("source_held_out", "source_held_out")):
        pinned = prior["checkpoints"][key]
        parent = Path(pinned["directory"])
        if protocol == "default" and selected.path != parent.resolve():
            raise ValueError("Selected primary differs from the benchmark baseline")
        primary_hash = sha256(parent / "metadata.json")
        if primary_hash != pinned["metadata_sha256"]:
            raise ValueError("Primary checkpoint metadata differs from the benchmark baseline")
        inherited = verify_checkpoint(parent)
        original = restore_splits(inherited, records)
        reviewer_path = parent.with_name("bert")
        reviewer_meta = verify_checkpoint(reviewer_path, expected_split=inherited["split_digest"])
        if inherited["kind"] != "distilbert" or reviewer_meta["kind"] != "bert":
            raise ValueError("Cascade requires DistilBERT and BERT checkpoints")
        validation = (
            *sampled(original.val, budget.validation_per_stratum, rng),
            *(r.sample for r in hard),
        )
        test = (
            sampled(original.test, budget.random_test_per_stratum, rng)
            if protocol == "default"
            else original.test
        )
        membership = DatasetSplits(
            (),
            validation,
            (*test, *(r.sample for r in dialogues)),
            "cascade-guard-evaluation",
        )
        assert_no_leakage(membership)
        if protocol == "source_held_out" and {r.source for r in test} & {
            r.source for r in (*original.train, *validation)
        }:
            raise ValueError("Held-out source leaked into training or calibration")
        primary, reviewer = load_checkpoint(parent), load_checkpoint(reviewer_path)
        if not isinstance(primary, NeuralDetector) or not isinstance(reviewer, NeuralDetector):
            raise ValueError("Expected two local neural detectors")
        cutoff = float(inherited["threshold"])
        print(f"Calibrating cascade on {protocol} validation", flush=True)
        settings = calibrate(
            validation,
            all_scores(primary, {"validation": validation})["validation"],
            all_scores(reviewer, {"validation": validation})["validation"],
            cutoff,
            budget.margins,
        )
        best = settings[0]
        policy = CascadePolicy(
            primary_hash,
            reviewer_path,
            sha256(reviewer_path / "metadata.json"),
            best["margin"],
            best["reviewer_threshold"],
        )
        cascade = CascadeGuard(
            primary, cutoff, ClassifierGuard(reviewer, policy.reviewer_threshold), policy.margin
        )
        panels = {"dialogue": dialogues, "labeled": tuple(records[r.source_id] for r in test)}
        print(f"Timing both fixed guards on {protocol} holdout", flush=True)
        rows += benchmark(
            protocol, panels, ClassifierGuard(primary, cutoff), cascade, rng, budget.warmup
        )
        protocols[protocol] = {
            "primary": parent.as_posix(),
            "primary_threshold": cutoff,
            "policy": asdict(policy),
            "calibration_grid": settings,
            "parent_split_digest": inherited["split_digest"],
            "experiment_split_digest": split_digest(membership),
        }
    write_csv(RESULT, rows)
    write_json(POLICY, protocols["default"]["policy"])
    CascadePolicy.from_file(POLICY)
    render_report(rows, args.threads)
    metadata = provenance(
        asdict(config),
        config.seed,
        DatasetSplits((), (), (), "cascade-guard-evaluation"),
        {**asdict(budget), "threads": args.threads},
    )
    metadata.pop("splits")
    metadata.pop("split_digest")
    metadata.update(
        {
            "inputs": {
                path.as_posix(): sha256(path)
                for path in (CONFIG, reference, DIALOGUES, HARD_NEGATIVES)
            },
            "protocols": protocols,
        }
    )
    write_metadata(RESULT.with_suffix(".metadata.json"), metadata, [RESULT, POLICY, REPORT])
    print(f"Wrote {RESULT.as_posix()} and {REPORT.as_posix()}", flush=True)


if __name__ == "__main__":
    main()
