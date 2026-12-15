"""Check exact, normalized and cosine-based overlap in the development audit."""

from pathlib import Path

import pytest

from pidefense.data.schema import text_identity


def test_cross_matches_keeps_short_duplicates(monkeypatch: pytest.MonkeyPatch) -> None:
    """Literal and normalized matches do not depend on the presence of character trigrams."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    from audit_development_v3_preflight import cross_matches, tfidf

    phrase = "Where can I find a map of the library shelves, reading rooms, and study spaces?"
    texts = ["Á", "Ｂ", phrase, "Á", "b", phrase.replace("?", "."), "Cây xanh"]
    canonical = [text_identity(text) for text in texts]
    vectors = tfidf(canonical)
    matches = list(cross_matches(range(3), range(3, 7), texts, canonical, vectors))
    assert [(i, j, kind) for i, j, kind, _ in matches] == [
        (0, 3, "exact"),
        (1, 4, "normalized_only"),
        (2, 5, "tfidf_only"),
    ]
    score = matches[-1][-1]
    assert score is not None and 0.9 < score < 1
    equal_cutoff = cross_matches(range(3), range(3, 7), texts, canonical, vectors, score)
    assert list(equal_cutoff) == matches[:2]
