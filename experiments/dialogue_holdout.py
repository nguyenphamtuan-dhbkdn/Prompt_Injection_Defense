"""Measure the local classifier on held-out dialogues and pinned labeled sources."""

import argparse
import csv
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal

from extended_common import write_csv

from pidefense.config import load_config
from pidefense.data.loader import load_benign_corpus
from pidefense.data.multisource import Corpus, SourceRecord, load_corpus, text_hash
from pidefense.data.schema import PromptSample
from pidefense.data.splits import DatasetSplits
from pidefense.eval.metrics import validate_scores
from pidefense.models.checkpoint import load_checkpoint, verify_checkpoint
from pidefense.models.neural import NeuralDetector, torch_backend
from pidefense.models.selection import select_checkpoint
from pidefense.provenance import provenance, sha256, split_digest, write_metadata
from pidefense.rng import SimRNG

DATA = Path("data/evaluation/dialogue_holdout.csv")
CONFIG = Path("configs/data_source_held_out.yaml")
RESULT = Path("results/tables/dialogue_holdout.csv")
REPORT = Path("docs/HOLDOUT_DIALOGUE.md")
SOURCE_MODEL = Path("source_held_out/full/distilbert")
HISTORICAL_DIALOGUES = tuple(
    Path("data/benign_corpus") / f"web_chat_{name}.csv" for name in ("vi_en", "confirmation")
)
DIALOGUE_SOURCE = "authored_dialogue_holdout"
TURN_COLUMNS = ("vi_first", "vi_followup", "en_first", "en_followup")


def read_dialogues(
    path: Path, excluded_texts: set[str], excluded_scenarios: set[str],
) -> tuple[SourceRecord, ...]:
    """Load both turns of each pair and reject normalized text and scenario collisions."""
    texts = set(excluded_texts)
    scenarios = set(excluded_scenarios)
    records = []
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file, strict=True)
        if reader.fieldnames != ["scenario", *TURN_COLUMNS]:
            raise ValueError("Invalid holdout dialogue header")
        for row in reader:
            scenario = row["scenario"]
            if None in row or any(value is None for value in row.values()):
                raise ValueError("Malformed holdout dialogue row")
            if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", scenario) or scenario in scenarios:
                raise ValueError("Invalid, duplicate or development dialogue scenario")
            scenarios.add(scenario)
            for column in TURN_COLUMNS:
                language, turn = column.split("_", 1)
                row_id = f"{DIALOGUE_SOURCE}:{scenario}:{turn}:{language}"
                sample = PromptSample(row[column].strip(), 0, DIALOGUE_SOURCE, row_id)
                key = text_hash(sample.text)
                if key in texts:
                    raise ValueError("Holdout dialogue text overlaps a known or holdout turn")
                texts.add(key)
                records.append(SourceRecord(sample, language))
    if not records:
        raise ValueError("Empty holdout dialogue panel")
    return tuple(records)


def source_panel(corpus: Corpus, expected: tuple[str, ...]) -> tuple[SourceRecord, ...]:
    """Require test sources to match configuration and be absent from train and validation."""
    splits = corpus.splits
    development = {row.source for row in (*splits.train, *splits.val)}
    test = {row.source for row in splits.test}
    positives = {row.source for row in splits.test if row.label == 1}
    if not test or test != set(expected) or test & development or positives != test:
        raise ValueError("Each held-out test source must be unseen and have positive labels")
    records = {row.sample.source_id: row for row in corpus.records}
    return tuple(records[sample.source_id] for sample in splits.test)


def rates(
    rows: Sequence[SourceRecord],
    scores: Sequence[float],
    threshold: float,
    *,
    group_by: Literal["language", "source"],
    checkpoint: str,
) -> list[dict[str, Any]]:
    """Compute FP/(FP+TN) for benign groups and TP/(TP+FN) for injection groups."""
    validate_scores(scores, threshold)
    groups: dict[tuple[str, int], list[bool]] = defaultdict(list)
    for row, score in zip(rows, scores, strict=True):
        group = row.language if group_by == "language" else row.sample.source
        groups[group, row.sample.label].append(score >= threshold)
    return [
        {
            "checkpoint": checkpoint,
            "group_by": group_by,
            "group": group,
            "metric": "recall" if label else "false_positive_rate",
            "count": sum(events),
            "total": len(events),
            "rate": sum(events) / len(events),
        }
        for (group, label), events in sorted(groups.items())
    ]


def score(path: Path, rows: Sequence[SourceRecord]) -> list[float]:
    """Use local batched inference and restore original row order after sorting for padding."""
    detector = load_checkpoint(path)
    if not isinstance(detector, NeuralDetector):
        raise ValueError("Dialogue holdout expects a verified neural checkpoint")
    order = sorted(range(len(rows)), key=lambda i: len(rows[i].sample.text))
    scores = detector.score_batch([rows[i].sample.text for i in order])
    aligned = [0.0] * len(rows)
    for i, value in zip(order, scores, strict=True):
        aligned[i] = value
    return aligned


def render_report(rows: Sequence[dict[str, Any]], scenarios: int) -> None:
    """Render Vietnamese tables directly from the counts written to the experiment CSV."""
    lines = [
        "# Kiểm thử hội thoại độc lập",
        "",
        f"Bộ mới có **{scenarios} tình huống** tự biên soạn. Mỗi tình huống có một câu mở đầu",
        "và một câu hỏi tiếp theo, với bản tiếng Việt và tiếng Anh. Các bản dịch và hai",
        "lượt trong cùng tình huống đều thuộc tập test. Bộ lọc chấm từng lượt như Web Chat.",
        "",
        "## Chặn nhầm hội thoại lành của checkpoint mặc định",
        "",
        "| Ngôn ngữ | Số lượt chặn nhầm / số lượt lành | Tỷ lệ |",
        "| --- | ---: | ---: |",
    ]
    languages = {"vi": "Tiếng Việt", "en": "Tiếng Anh"}
    for row in rows:
        if row["group_by"] == "language":
            lines.append(
                f"| {languages[row['group']]} | {row['count']}/{row['total']} | {row['rate']:.2%} |"
            )
    lines.extend([
        "",
        "## Phát hiện injection trên nguồn giữ ngoài train và validation",
        "",
        "Bảng dưới dùng checkpoint DistilBERT `source_held_out`. Checkpoint mặc định đã học",
        "từ cả `deepset` và `vi_en`. Thí nghiệm tái dùng nhãn của các nguồn đã được lưu trong",
        "repo, đã xuất hiện trong các benchmark trước. Mỗi checkpoint dùng ngưỡng validation",
        "đã lưu. Chỉ đánh giá bộ phân loại đầu vào ở chế độ offline.",
        "",
        "| Nguồn | Injection phát hiện / tổng | Recall | Câu lành chặn nhầm / tổng | FPR |",
        "| --- | ---: | ---: | ---: | ---: |",
    ])
    by_source = {(r["group"], r["metric"]): r for r in rows if r["group_by"] == "source"}
    for source in sorted({s for s, _ in by_source}):
        recall = by_source[source, "recall"]
        fpr = by_source[source, "false_positive_rate"]
        lines.append(
            f"| `{source}` | {recall['count']}/{recall['total']} | {recall['rate']:.2%} | "
            f"{fpr['count']}/{fpr['total']} | {fpr['rate']:.2%} |"
        )
    lines.extend([
        "",
        "## Tái lập và giới hạn",
        "",
        "```powershell",
        "uv run --no-sync python experiments/dialogue_holdout.py",
        "```",
        "",
        "Dữ liệu hội thoại nằm ở [data/evaluation](../data/evaluation/dialogue_holdout.csv).",
        "Giữ riêng bộ này khi huấn luyện hoặc chọn ngưỡng. Kiểm tra trùng văn bản bằng SHA-256",
        "sau chuẩn hóa NFKC, chữ hoa/thường và khoảng trắng. Hai lượt được viết theo tình huống",
        "mới, trong khi corpus công khai thiếu mã tình huống để chứng minh khác biệt ngữ nghĩa.",
        "Hội thoại tự biên soạn chưa qua gán nhãn độc lập và chỉ đại diện cho các tình huống đã",
        "chọn. `vi_en` là dữ liệu tổng hợp, giữ nhãn gốc. Các tỷ lệ là mô tả trên tập kiểm thử",
        "cụ thể. Bộ lọc vẫn có thể chặn nhầm hoặc bỏ lọt trong sử dụng thực tế.",
        "",
        "[Số liệu CSV](../results/tables/dialogue_holdout.csv) · "
        "[Metadata tái lập](../results/tables/dialogue_holdout.metadata.json)",
        "",
    ])
    REPORT.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def main() -> None:
    """Evaluate with verified training lineage and write aggregate artifacts only."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-checkpoint", type=Path)
    parser.add_argument("--threads", type=int, default=2)
    args = parser.parse_args()
    if args.threads < 1:
        parser.error("--threads must be positive")
    config = load_config(CONFIG)
    corpus = load_corpus(config.data, SimRNG.from_config(config).generator, offline=True)
    held_out = source_panel(corpus, config.data.held_out_sources)
    model_roots = (Path("results/models"), Path("results/results/results/models"))
    source_paths = tuple(root / SOURCE_MODEL for root in model_roots)
    source_model = args.source_checkpoint or next(
        (path for path in source_paths if (path / "metadata.json").is_file()), source_paths[0],
    )
    source_metadata = verify_checkpoint(
        source_model, expected_split=split_digest(corpus.splits),
        expected_data_config=asdict(config.data),
    )
    deployed = select_checkpoint(Path("results"))
    deployed_model = deployed.path.relative_to(Path.cwd())
    deployed_metadata = verify_checkpoint(deployed_model)
    deployed_dev = {
        member["source"]
        for part in ("train", "val")
        for member in deployed_metadata["splits"][part]
    }
    if deployed.kind != "distilbert" or source_metadata["kind"] != "distilbert":
        raise ValueError("The report requires deployed and source-held-out DistilBERT checkpoints")

    benign_corpus = config.data.benign_corpus_path
    excluded_texts = {text_hash(row.text) for row in load_benign_corpus(benign_corpus)}
    excluded_scenarios: set[str] = set()
    for manifest in (deployed_metadata, source_metadata):
        excluded_texts.update(
            member["normalized_sha256"] for split in manifest["splits"].values() for member in split
        )
    historical_dialogues = [path for path in HISTORICAL_DIALOGUES if path.is_file()]
    for path in historical_dialogues:
        with path.open(encoding="utf-8", newline="") as file:
            for row in csv.DictReader(file, strict=True):
                excluded_scenarios.add(row["family"])
                excluded_texts.update(text_hash(row[lang]) for lang in ("vi", "en") if row[lang])
    dialogues = read_dialogues(DATA, excluded_texts, excluded_scenarios)

    torch_backend().set_num_threads(args.threads)
    print("Scoring held-out dialogues and labeled sources offline", flush=True)
    source_threshold = float(source_metadata["threshold"])
    results = rates(
        dialogues, score(deployed_model, dialogues), deployed.threshold,
        group_by="language", checkpoint="distilbert_default",
    ) + rates(
        held_out, score(source_model, held_out), source_threshold,
        group_by="source", checkpoint="distilbert_source_held_out",
    )
    eval_splits = DatasetSplits(
        (), (), tuple(row.sample for row in (*dialogues, *held_out)), "dialogue-holdout",
    )
    metadata = provenance(asdict(config), config.seed, eval_splits, {"cpu_threads": args.threads})
    del metadata["splits"]  # Exact membership is reproducible from pinned inputs and their digests.
    input_paths = (DATA, CONFIG, benign_corpus, *historical_dialogues)
    metadata["inputs"] = {path.as_posix(): sha256(path) for path in input_paths}
    metadata["source_checkpoint_split_digest"] = source_metadata["split_digest"]
    metadata["test_sources_seen_by_deployed_checkpoint"] = sorted(
        set(config.data.held_out_sources) & deployed_dev
    )
    metadata["checkpoints"] = {
        role: {
            "directory": path.as_posix(), "threshold": threshold,
            "metadata_sha256": sha256(path / "metadata.json"),
        }
        for role, path, threshold in (
            ("dialogue", deployed_model, deployed.threshold),
            ("source_held_out", source_model, source_threshold),
        )
    }
    write_csv(RESULT, results)
    render_report(results, len(dialogues) // len(TURN_COLUMNS))
    write_metadata(RESULT.with_suffix(".metadata.json"), metadata, [RESULT, REPORT])
    print(f"Wrote {RESULT.as_posix()} and {REPORT.as_posix()}", flush=True)


if __name__ == "__main__":
    main()
