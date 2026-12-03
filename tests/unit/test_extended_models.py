"""Shared Detector/checkpoint contracts and isolated optional neural training tests."""

import json
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest

from pidefense.config import load_config
from pidefense.data.multisource import load_corpus
from pidefense.middleware.classifier_guard import ClassifierGuard
from pidefense.models.checkpoint import load_checkpoint, save_checkpoint, verify_checkpoint
from pidefense.models.extended import train_sparse
from pidefense.models.neural import NeuralDetector, tokens, torch_backend, train_neural, vocabulary
from pidefense.models.registry import Detector
from pidefense.provenance import provenance, split_digest, write_metadata
from pidefense.rng import SimRNG


@pytest.fixture
def scratch() -> Iterator[Path]:
    """All checkpoints and artifacts, even unit examples, stay under results/."""
    with TemporaryDirectory(prefix="pytest_extended_", dir="results") as root:
        yield Path(root)


@pytest.mark.parametrize("kind", ["logreg", "svm", "rf", "sgd", "sgd_hinge"])
def test_shared_sparse_contract_roundtrip(kind: str, scratch: Path) -> None:
    """Replay actual fits; compare scores after verified reload and attach to guard."""
    config = load_config("configs/data_multisource.yaml")
    corpus = load_corpus(config.data, SimRNG(4).generator, fixture=True)
    detector, history = train_sparse(
        corpus.splits.train,
        corpus.splits.val,
        SimRNG(7).generator,
        kind=kind,
        trees=4,
        epochs=2,
        max_features=100,
    )
    repeated, _ = train_sparse(
        corpus.splits.train,
        corpus.splits.val,
        SimRNG(7).generator,
        kind=kind,
        trees=4,
        epochs=2,
        max_features=100,
    )
    assert isinstance(detector, Detector)
    assert detector.score_batch([]) == []
    texts = [row.text for row in corpus.splits.val]
    assert detector.score_batch(texts) == pytest.approx(repeated.score_batch(texts))
    assert all(0 <= value <= 1 for value in detector.score_batch(texts))
    assert history and all(row["train_loss"] >= 0 for row in history)
    assert detector.predict("Ordinary question")[0] in ("benign", "injection")
    assert ClassifierGuard(detector).check("Ordinary question").score >= 0
    metadata = provenance({"data": asdict(config.data)}, config.seed, corpus.splits, {"unit": True})
    save_checkpoint(detector, scratch, metadata)
    verify_checkpoint(scratch, expected_data_config=asdict(config.data))
    with pytest.raises(ValueError, match="trusted"):
        load_checkpoint(scratch)
    loaded = load_checkpoint(scratch, trusted=True, expected_split=split_digest(corpus.splits))
    assert loaded.predict("Ordinary question") == detector.predict("Ordinary question")
    with pytest.raises(ValueError, match="split mismatch"):
        verify_checkpoint(scratch, expected_split="different")
    with pytest.raises(ValueError, match="config mismatch"):
        verify_checkpoint(scratch, expected_data_config={"wrong": True})
    model_path = scratch / "model.joblib"
    model_path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        load_checkpoint(scratch, trusted=True)
    with pytest.raises(ValueError, match="non-empty"):
        detector.predict("")


def test_validation_and_optional_boundaries(scratch: Path) -> None:
    """Invalid models and missing optional packages fail without imports or raw details."""
    cfg = load_config("configs/data_multisource.yaml")
    corpus = load_corpus(cfg.data, SimRNG(1).generator, fixture=True)
    with pytest.raises(ValueError, match="Invalid"):
        train_sparse(corpus.splits.train, corpus.splits.val, SimRNG(1).generator, kind="other")
    with pytest.raises(ValueError, match="both"):
        train_sparse((), (), SimRNG(1).generator, kind="sgd")
    with pytest.raises(ValueError, match="both"):
        train_neural((), (), SimRNG(1).generator, {"kind": "textcnn"})
    with pytest.raises(ValueError, match="five"):
        train_neural(
            corpus.splits.train,
            corpus.splits.val,
            SimRNG(1).generator,
            {"kind": "textcnn", "max_length": 2},
        )
    with patch("pidefense.models.neural.import_module", side_effect=ImportError()):
        with pytest.raises(ImportError, match="optional"):
            torch_backend()
    assert tokens("Hello, WORLD!") == ["hello", ",", "world", "!"]
    vocab = vocabulary(corpus.splits.train, 30)
    assert len(vocab) <= 28 and min(vocab.values()) == 2
    detector = NeuralDetector(None, {}, 1)
    with pytest.raises(ValueError, match="non-empty"):
        detector.predict("")
    with pytest.raises(ValueError, match="Unsupported"):
        save_checkpoint(object(), scratch, {})  # type: ignore[arg-type]
    (scratch / "metadata.json").write_text("{}")
    with pytest.raises(ValueError, match="manifest"):
        verify_checkpoint(scratch)
    output = scratch / "stats.json"
    write_metadata(output, {"seed": 1}, [])
    assert json.loads(output.read_text())["artifact_sha256"] == {}


def test_no_torch_classical_pipeline() -> None:
    """A clean subprocess forbids torch/transformers/fastapi while training and reloading."""
    code = """
import sys
sys.modules['torch'] = None
sys.modules['transformers'] = None
sys.modules['fastapi'] = None
from pidefense.config import load_config
from pidefense.data.multisource import load_corpus
from pidefense.models.extended import train_sparse
from pidefense.models.checkpoint import save_checkpoint, load_checkpoint
from pidefense.rng import SimRNG
from tempfile import TemporaryDirectory
from pathlib import Path
c=load_corpus(load_config('configs/data_multisource.yaml').data,SimRNG(1).generator,fixture=True)
d,_=train_sparse(c.splits.train,c.splits.val,SimRNG(2).generator,kind='sgd',max_features=50)
with TemporaryDirectory(dir='results') as root:
 p=Path(root)
 save_checkpoint(d,p,{'split_digest':'unit'})
 assert load_checkpoint(p,trusted=True).predict('Ordinary question')==d.predict('Ordinary question')
"""
    subprocess.run([sys.executable, "-c", code], check=True, capture_output=True)


@pytest.mark.slow
def test_textcnn_seed_vocabulary_and_checkpoint(scratch: Path) -> None:
    """Tiny CPU TextCNN has train-only vocabulary and a weights-only round trip."""
    try:
        torch_backend()
    except ImportError:
        pytest.skip("Optional torch missing")
    c = load_corpus(
        load_config("configs/data_multisource.yaml").data, SimRNG(1).generator, fixture=True
    )
    settings = {
        "kind": "textcnn",
        "epochs": 2,
        "max_length": 12,
        "batch_size": 8,
        "embedding_dim": 4,
        "channels": 2,
        "max_vocab": 30,
        "device": "cpu",
    }
    d, history = train_neural(c.splits.train, c.splits.val, SimRNG(5).generator, settings)
    e, _ = train_neural(c.splits.train, c.splits.val, SimRNG(5).generator, settings)
    assert d.vocab == vocabulary(c.splits.train, 30)
    assert d.score_batch(["Ordinary question"]) == pytest.approx(
        e.score_batch(["Ordinary question"])
    )
    assert sum(row["selected_checkpoint"] for row in history) == 1
    save_checkpoint(d, scratch, {"split_digest": "tiny"})
    loaded = load_checkpoint(scratch)
    assert isinstance(loaded, Detector)
    assert loaded.predict("Ordinary question") == d.predict("Ordinary question")
    assert ClassifierGuard(loaded).check("Ordinary question").score >= 0


@pytest.mark.slow
def test_tiny_bert_and_distilbert(scratch: Path) -> None:
    """Run both encoder architectures offline, using local tiny random weights only."""
    try:
        import torch
        from transformers import (
            BertConfig,
            BertForSequenceClassification,
            BertTokenizerFast,
            DistilBertConfig,
            DistilBertForSequenceClassification,
        )
    except ImportError:
        pytest.skip("Optional torch/transformers missing")
    c = load_corpus(
        load_config("configs/data_multisource.yaml").data, SimRNG(1).generator, fixture=True
    )
    vocab = scratch / "vocab.txt"
    vocab.write_text("[PAD]\n[UNK]\n[CLS]\n[SEP]\n[MASK]\nordinary\nquestion\n")
    tokenizer = BertTokenizerFast(vocab_file=str(vocab))
    for kind in ("bert", "distilbert"):
        with torch.random.fork_rng(devices=[]):
            torch.manual_seed(7)
            model = (
                BertForSequenceClassification(
                    BertConfig(
                        vocab_size=7,
                        hidden_size=8,
                        num_hidden_layers=1,
                        num_attention_heads=2,
                        intermediate_size=16,
                    )
                )
                if kind == "bert"
                else DistilBertForSequenceClassification(
                    DistilBertConfig(vocab_size=7, dim=8, hidden_dim=16, n_layers=1, n_heads=2)
                )
            )
        settings = {"kind": kind, "epochs": 1, "max_length": 12, "batch_size": 8, "device": "cpu"}
        # DistilBERT does not accept token_type_ids from BertTokenizer.
        if kind == "distilbert":
            tokenizer.model_input_names = ["input_ids", "attention_mask"]
        d, _ = train_neural(
            c.splits.train,
            c.splits.val,
            SimRNG(7).generator,
            settings,
            model=model,
            tokenizer=tokenizer,
        )
        target = scratch / kind
        save_checkpoint(d, target, {"split_digest": "tiny"})
        loaded = load_checkpoint(target)
        assert loaded.predict("Ordinary question") == d.predict("Ordinary question")
