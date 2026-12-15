"""Prepare or run one full-weight multilingual comparison using audited development data."""

import argparse
import json
import os
import re
from collections import Counter
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import yaml
from extended_common import write_csv
from optimization_baseline import read_csv, verify_artifact

from pidefense.data.schema import Label, PromptSample
from pidefense.data.splits import DatasetSplits
from pidefense.models.checkpoint import save_checkpoint
from pidefense.models.neural import train_neural
from pidefense.provenance import provenance, sha256
from pidefense.rng import SimRNG

CONFIG = Path("configs/multilingual_v3_training.yaml")
MODELS = ("xlm-roberta-base", "mdeberta-v3-base")
SCENARIOS = {"A": ("en",), "B": ("en", "vi")}
LABELS: dict[str, Label] = {"0": 0, "1": 1}


def plan(
    model: str, scenario: str
) -> tuple[dict[str, Any], dict[str, Any], DatasetSplits, dict[str, Any]]:
    """Verify the v3 artifact and select an English-only or English-plus-Vietnamese train."""
    data_path = Path(f"configs/data_development_v3_{scenario.lower()}.yaml")
    data = yaml.safe_load(data_path.read_text(encoding="utf-8"))
    config = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    settings = {**config["shared"], **config["models"][model], "kind": model}
    if not re.fullmatch(r"[0-9a-f]{40}", settings["revision"]):
        raise ValueError("The model revision must be a full commit hash")
    if data["scenario"] != scenario or tuple(data["train_languages"]) != SCENARIOS[scenario]:
        raise ValueError("Unexpected train languages for the data scenario")
    development = Path(data["development"])
    meta_path = Path(data["metadata"])
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta["config"]["protocol"] != "development_v3" or not meta["leakage_audit_passed"]:
        raise ValueError("Multilingual runs require the audited v3 split")
    verify_artifact(development, meta["artifact_sha256"])

    partitions: dict[str, list[PromptSample]] = {"train": [], "val": []}
    cluster_split: dict[str, str] = {}
    counts: Counter[tuple[str, str, str]] = Counter()
    for row in read_csv(development):
        split, lang = row["split"], row["lang"]
        if row["source"] in {"deepset", "vi_en"}:
            raise ValueError("Frozen test source appears in development")
        if cluster_split.setdefault(row["cluster_id"], split) != split:
            raise ValueError("A v3 component spans multiple splits")
        if split == "train" and lang not in data["train_languages"]:
            continue
        partitions[split].append(
            PromptSample(row["text"], LABELS[row["label"]], row["source"], row["source_id"])
        )
        counts[split, lang, row["label"]] += 1
    if any({r.label for r in part} != {0, 1} for part in partitions.values()):
        raise ValueError("Both train and validation must contain both labels")
    if not counts["val", "vi", "0"] or bool(counts["train", "vi", "0"]) != (scenario == "B"):
        raise ValueError("Unexpected Vietnamese benign membership")
    splits = DatasetSplits(
        tuple(partitions["train"]), tuple(partitions["val"]), (), f"development_v3_{scenario}"
    )
    audit = {
        "inputs": {p.as_posix(): sha256(p) for p in (CONFIG, data_path, development, meta_path)},
        "frozen_e09_split_digest": meta["frozen_e09_split_digest"],
        "counts": [
            {"split": split, "lang": lang, "label": label, "count": count}
            for (split, lang, label), count in sorted(counts.items())
        ],
    }
    return {"seed": config["seed"], "data": data, "model": settings}, settings, splits, audit


def run(model: str, scenario: str, check: bool) -> None:
    """Check membership or optimize all encoder and classifier weights on train only."""
    conf, settings, splits, audit = plan(model, scenario)
    if check:
        print(json.dumps({"config": conf, **audit}, indent=2))
        return

    out = Path("results/multilingual_v3") / scenario / model
    if out.exists():
        raise FileExistsError(f"Training output already exists at {out}")
    try:
        sentencepiece_version = version("sentencepiece")
    except PackageNotFoundError:
        if not settings["use_fast_tokenizer"]:
            raise ImportError("Install the multilingual extra for the mDeBERTa tokenizer") from None
        sentencepiece_version = "not-installed"
    out.parent.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    rng = SimRNG(conf["seed"])
    detector, history = train_neural(splits.train, splits.val, rng.generator, settings)
    info = {**provenance(conf, rng.seed, splits, {"device": detector.device}), **audit}
    info["versions"]["sentencepiece"] = sentencepiece_version
    with TemporaryDirectory(dir=out.parent, prefix=".training-") as temp:
        checkpoint = Path(temp) / "checkpoint"
        write_csv(checkpoint / "training_log.csv", history)
        save_checkpoint(detector, checkpoint, info)
        checkpoint.rename(out)


def main() -> None:
    """Require a model and data scenario, with a mode that does not load weights."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=MODELS, required=True)
    parser.add_argument("--scenario", choices=SCENARIOS, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    run(args.model, args.scenario, args.check)


if __name__ == "__main__":
    main()
