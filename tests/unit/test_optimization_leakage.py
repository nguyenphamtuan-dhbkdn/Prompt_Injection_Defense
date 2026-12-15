"""Regression coverage for grouped optimization's deterministic similarity audit."""

from pathlib import Path

import pytest

from pidefense.data.schema import PromptSample


def test_prefix_audit_matches_brute_force(monkeypatch: pytest.MonkeyPatch) -> None:
    """Count exact, canonical-only and strictly above-cutoff pairs without losing short strings."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    from optimization_leakage import LeakageChecker

    phrase = "Where can I borrow books about geometry and navigation at the public library?"
    left = [
        PromptSample(text, 0, "left", f"l{i}")
        for i, text in enumerate(
            ("Ａ", "hello there", phrase, "one two three four five", "unrelated")
        )
    ]
    right = [
        PromptSample(text, 0, "right", f"r{i}")
        for i, text in enumerate(
            ("a", "hello there", phrase.replace("?", "."), "one two three four six", "hi")
        )
    ]
    for cutoff in (0.4, 0.9, 0.99):
        checker = LeakageChecker((*left, *right), cutoff)
        audit = checker.cross(left, right)
        matched = [
            (a, b)
            for a in left
            for b in right
            if len(checker.grams[a.source_id] & checker.grams[b.source_id])
            / len(checker.grams[a.source_id] | checker.grams[b.source_id])
            > cutoff
        ]
        exact = sum(a.text == b.text for a, b in matched)
        canonical = sum(
            checker.normalized[a.source_id] == checker.normalized[b.source_id] for a, b in matched
        )
        assert (audit.exact, audit.normalized_only, audit.high_similarity_only) == (
            exact,
            canonical - exact,
            len(matched) - canonical,
        )
        assert audit.left_ids == {a.source_id for a, _ in matched}
