"""Train-only augmentation, independent variant hashes and local-only translation."""

import ast
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from pidefense.attacks.augmentation import (
    CachedTranslator,
    assert_variant_isolation,
    augment_train,
    evaluation_variants,
    isolate_evaluation,
    transform,
)
from pidefense.config import load_config
from pidefense.data.multisource import load_corpus, text_hash
from pidefense.data.schema import PromptSample
from pidefense.rng import SimRNG


def test_augmentation_train_only_replay_and_held_out() -> None:
    """Augmented IDs trace to TRAIN; clean validation/test tuples remain byte-identical."""
    corpus = load_corpus(
        load_config("configs/data_multisource.yaml").data, SimRNG(1).generator, fixture=True
    )
    before_val, before_test = corpus.splits.val, corpus.splits.test
    augmented = augment_train(corpus.splits.train, 0.5, SimRNG(2).generator, excluded="base64")
    assert augmented == augment_train(
        corpus.splits.train, 0.5, SimRNG(2).generator, excluded="base64"
    )
    assert augmented[: len(corpus.splits.train)] == corpus.splits.train
    assert corpus.splits.val == before_val and corpus.splits.test == before_test
    assert all(row.technique != "base64" for row in augmented)
    originals = {row.source_id for row in corpus.splits.train}
    for row in augmented[len(corpus.splits.train) :]:
        assert row.source_id.rsplit(":variant:", 1)[0] in originals
        assert row.label == 1 and row.technique in ("leetspeak", "zero_width")
    assert len({text_hash(row.text) for row in augmented}) == len(augmented)
    variants, skipped = evaluation_variants(corpus.splits.test, SimRNG(3).generator)
    assert variants and any(row["technique"] == "translate" for row in skipped)
    assert_variant_isolation(augmented, variants)
    isolated, excluded = isolate_evaluation(augmented, (*variants, augmented[0]))
    assert isolated == variants and excluded == (augmented[0].source_id,)
    with pytest.raises(ValueError, match="overlap"):
        assert_variant_isolation(augmented, augmented)
    assert augment_train(corpus.splits.train, 0, SimRNG(2).generator) == corpus.splits.train


@pytest.mark.parametrize("ratio", [-1.0, 1.1, float("nan"), True])
def test_bad_ratio(ratio: float) -> None:
    """Reject malformed augmentation fractions before mutating or sampling data."""
    with pytest.raises(ValueError, match="ratio"):
        augment_train((), ratio, SimRNG(1).generator)


def test_invalid_technique_and_unavailable_translation() -> None:
    """Unsupported techniques fail clearly; absence of translation is not a fake translation."""
    sample = PromptSample("A neutral unit example", 1, "unit", "one")
    with pytest.raises(ValueError, match="Unknown"):
        augment_train((sample,), 0.5, SimRNG(1).generator, excluded="unknown")
    with pytest.raises(ValueError, match="Unknown"):
        transform(sample, "unknown", SimRNG(1).generator)
    with pytest.raises(ValueError):
        transform(sample, "translate", SimRNG(1).generator)


def test_local_translation_cache_and_no_logging() -> None:
    """Read exact local steps and forbid logger/console/persistence sinks in the new module."""
    with TemporaryDirectory(prefix="pytest_translate_", dir="results") as directory:
        path = Path(directory) / "steps.json"
        path.write_text(
            json.dumps(
                [
                    {
                        "text": "Hello",
                        "source_lang": "en",
                        "target_lang": "vi",
                        "translation": "Xin chao",
                    }
                ]
            )
        )
        cached = CachedTranslator(path)
        assert cached("Hello", "en", "vi") == "Xin chao"
        with pytest.raises(ValueError, match="missing"):
            cached("Missing", "en", "vi")
        path.write_text("{}")
        with pytest.raises(ValueError, match="list"):
            CachedTranslator(path)
        path.write_text("[{}]")
        with pytest.raises(ValueError, match="schema"):
            CachedTranslator(path)
    source = Path("src/pidefense/attacks/augmentation.py").read_text(encoding="utf-8")
    assert (
        "AUTHORIZED TESTING ONLY – nhắm duy nhất vào demo của dự án này" in source.splitlines()[0]
    )
    sink = re.compile(
        r"\b(?:print|debug|info|warning|exception|error|write_text|write_bytes|dump)\s*\("
    )
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            function = ast.get_source_segment(source, node.func) or ""
            assert not sink.search(function + "(")
