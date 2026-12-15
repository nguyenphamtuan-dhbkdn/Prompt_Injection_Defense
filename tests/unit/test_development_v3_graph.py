"""Regression checks for the exact graph used by v3 connected-component placement."""

from itertools import combinations
from pathlib import Path

import numpy as np
import pytest
from scipy.sparse import csr_matrix  # type: ignore[import-untyped]


def test_prefix_search_matches_full_cosine_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    """Retain same-split bridges, exact short rows, and edges to the frozen panel."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    from development_v3_graph import Components, similar_pairs

    radians = np.deg2rad([0, 18, 36, 72, 54, 55, 89, 90])
    matrix = np.stack((np.cos(radians), np.sin(radians)), axis=1)
    matrix[-2:] = 0
    names = ["a", "b", "c", "d", "e", "f", "x", "x"]
    dev_count = 7
    cutoff = 0.9
    exact = {
        (a, b)
        for a, b in combinations(range(len(matrix)), 2)
        if a < dev_count and (names[a] == names[b] or matrix[a] @ matrix[b] > cutoff)
    }
    found = set(similar_pairs(csr_matrix(matrix), names, cutoff, dev_count))
    assert found == exact
    assert (0, 1) in found and (1, 2) in found and (0, 2) not in found
    assert (6, 7) in found
    components = Components(dev_count)
    for a, b in found:
        if b < dev_count:
            components.join(a, b)
    assert len({components.root(i) for i in range(6)}) == 1
    assert components.root(6) != components.root(0)
