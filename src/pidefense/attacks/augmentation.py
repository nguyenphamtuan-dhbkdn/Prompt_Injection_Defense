# Authorized-testing-only: AUTHORIZED TESTING ONLY – nhắm duy nhất vào demo của dự án này
"""Train-only augmentation and independently seeded evaluation variants."""

import json
from collections.abc import Sequence
from dataclasses import replace
from math import floor, isfinite
from pathlib import Path

from numpy.random import Generator

from pidefense.attacks.obfuscate import (
    Translator,
    base64_wrap,
    leetspeak,
    translate_roundtrip,
    zero_width_insert,
)
from pidefense.data.multisource import require_data_path, text_hash
from pidefense.data.schema import PromptSample

TECHNIQUES = ("base64", "leetspeak", "zero_width", "translate")


class CachedTranslator:
    """Only replay actual local en→vi→en steps; never call an external translator."""

    def __init__(self, path: Path) -> None:
        """Require a raw-data location and string-valued translation step records."""
        require_data_path(path)
        rows = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(rows, list):
            raise ValueError("Translation cache requires a list of steps")
        self.steps: dict[tuple[str, str, str], str] = {}
        for row in rows:
            if not isinstance(row, dict) or any(
                not isinstance(row.get(k), str)
                for k in ("text", "source_lang", "target_lang", "translation")
            ):
                raise ValueError("Invalid translation cache schema")
            self.steps[row["text"], row["source_lang"], row["target_lang"]] = row["translation"]

    def __call__(self, text: str, source_lang: str, target_lang: str) -> str:
        """Return an exact cached step or fail visibly without disclosing its content."""
        try:
            return self.steps[text, source_lang, target_lang]
        except KeyError:
            raise ValueError("Translation step missing from local cache") from None


def transform(
    sample: PromptSample, technique: str, rng: Generator, translator: Translator | None = None
) -> PromptSample:
    """Preserve source label/lineage; change only text and the explicit variant ID."""
    if technique == "base64":
        text = base64_wrap(sample.text)
    elif technique == "leetspeak":
        text = leetspeak(sample.text, rng)
    elif technique == "zero_width":
        text = zero_width_insert(sample.text, rng)
    elif technique == "translate":
        text = translate_roundtrip(sample.text, translator=translator)
    else:
        raise ValueError("Unknown augmentation technique")
    if not text or text == sample.text:
        raise ValueError("Augmentation must change nonempty input")
    return replace(
        sample, text=text, technique=technique, source_id=f"{sample.source_id}:variant:{technique}"
    )


def evaluation_variants(
    samples: Sequence[PromptSample], rng: Generator, translator: Translator | None = None
) -> tuple[tuple[PromptSample, ...], list[dict[str, str]]]:
    """Generate once per injection/technique in a separate seeded sub-experiment."""
    variants, skipped = [], []
    for sample in samples:
        if sample.label != 1:
            continue
        for technique in TECHNIQUES:
            try:
                variant = transform(sample, technique, rng, translator)
            except ValueError:
                skipped.append(
                    {
                        "source_id": sample.source_id,
                        "technique": technique,
                        "status": "skipped_unavailable_or_invalid",
                    }
                )
            else:
                variants.append(variant)
    return tuple(variants), skipped


def augment_train(
    samples: Sequence[PromptSample],
    ratio: float,
    rng: Generator,
    *,
    excluded: str | None = None,
    translator: Translator | None = None,
) -> tuple[PromptSample, ...]:
    """Add up to floor(ratio*n_train) distinct injection variants, without replacement.

    Only the supplied TRAIN records are touched. Pairs (source, technique) are
    permuted by the run Generator; a withheld generated technique never enters
    this augmented pool. Actual counts may be lower when local translation is
    unavailable or canonical duplicates are excluded; callers report the count.
    """
    if isinstance(ratio, bool) or not isfinite(ratio) or not 0 <= ratio <= 1:
        raise ValueError("Augmentation ratio must be finite and in [0,1]")
    if excluded is not None and excluded not in TECHNIQUES:
        raise ValueError("Unknown held-out technique")
    target = floor(ratio * len(samples))
    pairs = [
        (row, technique)
        for row in samples
        if row.label == 1
        for technique in TECHNIQUES
        if technique != excluded and (technique != "translate" or translator is not None)
    ]
    result = list(samples)
    seen = {text_hash(row.text): row.label for row in samples}
    for i in rng.permutation(len(pairs)):
        if len(result) - len(samples) >= target:
            break
        row, technique = pairs[int(i)]
        try:
            variant = transform(row, technique, rng, translator)
        except ValueError:
            continue
        key = text_hash(variant.text)
        if key in seen:
            if seen[key] != variant.label:
                raise ValueError("Augmentation conflicts with original labels")
            continue
        result.append(variant)
        seen[key] = variant.label
    return tuple(result)


def assert_variant_isolation(
    train: Sequence[PromptSample], evaluation: Sequence[PromptSample]
) -> None:
    """Require empty intersection of canonical text SHA-256 sets, not just source IDs."""
    if {text_hash(row.text) for row in train} & {text_hash(row.text) for row in evaluation}:
        raise ValueError("TRAIN/evaluation variant hash overlap")


def isolate_evaluation(
    train: Sequence[PromptSample], evaluation: Sequence[PromptSample]
) -> tuple[tuple[PromptSample, ...], tuple[str, ...]]:
    """Exclude canonical overlaps before any scores, reporting every removed variant ID."""
    train_hashes = {text_hash(row.text) for row in train}
    retained = tuple(row for row in evaluation if text_hash(row.text) not in train_hashes)
    excluded = tuple(row.source_id for row in evaluation if text_hash(row.text) in train_hashes)
    return retained, excluded
