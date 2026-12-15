"""Prevent threshold policies from hiding a language's false positives in pooled results."""

from importlib import import_module
from pathlib import Path

import numpy as np
import pytest

from pidefense.data.multisource import SourceRecord
from pidefense.data.schema import Label, PromptSample


def test_bilingual_caps_apply_to_reviewed_decisions(monkeypatch: pytest.MonkeyPatch) -> None:
    """One Vietnamese false positive fits the pooled cap but exceeds its language cap."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    module = import_module("hardening_policy")
    labels: tuple[Label, ...] = (0, 0, 1, 0, 0, 1)
    rows = [
        SourceRecord(PromptSample(f"Example {index}", label, "fixture", str(index)),
                     "en" if index < 3 else "vi")
        for index, label in enumerate(labels)
    ]
    primary = np.array([0.12, 0.17, 0.9, 0.6, 0.43, 0.95])
    reviewer = np.array([0.08, 0.19, 0.8, 0.7, 0.1, 0.9])
    validation = module.Validation(rows, 0.25)
    cutoff = validation.threshold(primary)
    assert cutoff > 0.6
    policy = module.Policy(cutoff)
    recall, fpr = validation.measures(policy.blocks(primary, reviewer))
    assert recall == (1.0, 1.0, 1.0)
    assert fpr == (0.0, 0.0, 0.0)
    assert validation.rank(module.Policy(cutoff, 0.2, 0.5), primary, reviewer)[0] == float("inf")
