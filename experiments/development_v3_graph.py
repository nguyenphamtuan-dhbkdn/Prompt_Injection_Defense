"""Exact cosine graph and connected components for development leakage cleanup."""

from collections import defaultdict
from collections.abc import Iterator, Sequence

import numpy as np
from scipy.sparse import csr_matrix  # type: ignore[import-untyped]


class Components:
    """Join rows linked by similarity or stable source groups using union by size."""

    def __init__(self, length: int) -> None:
        """Start with one component per input row."""
        self.parent = list(range(length))
        self.sizes = [1] * length

    def root(self, index: int) -> int:
        """Find the representative and shorten the visited path."""
        while self.parent[index] != index:
            self.parent[index] = self.parent[self.parent[index]]
            index = self.parent[index]
        return index

    def join(self, left: int, right: int) -> None:
        """Merge two components, keeping the larger one as the representative."""
        a, b = self.root(left), self.root(right)
        if a == b:
            return
        if self.sizes[a] < self.sizes[b]:
            a, b = b, a
        self.parent[b] = a
        self.sizes[a] += self.sizes[b]


def similar_pairs(
    vectors: csr_matrix, identities: Sequence[str], cutoff: float, develop_count: int
) -> Iterator[tuple[int, int]]:
    """Find each development-incident duplicate or cosine edge in the undirected graph.

    Vectors are L2-normalized or zero. For each development row, keep its largest
    weights until the tail has norm < cutoff. Cauchy–Schwarz bounds the tail dot
    product against any row by that norm. Score only pairs whose prefix-plus-tail
    bound can clear the cutoff, using the full vectors for the final strict test.
    """
    identical: dict[str, list[int]] = defaultdict(list)
    for index, text in enumerate(identities):
        for left in identical[text]:
            yield left, index
        if index < develop_count:
            identical[text].append(index)

    prefix = vectors[:develop_count].copy()
    tail = np.zeros(develop_count)
    target = 1.0 - (cutoff * 0.85) ** 2
    for i in range(develop_count):
        start, end = prefix.indptr[i : i + 2]
        weights = prefix.data[start:end]
        largest = np.argsort(-weights, kind="stable")
        energy = np.cumsum(weights[largest] ** 2)
        keep = min(len(weights), int(np.searchsorted(energy, target)) + 1)
        removed = largest[keep:]
        tail[i] = np.linalg.norm(weights[removed])
        weights[removed] = 0
    prefix.eliminate_zeros()
    transposed = vectors.T.tocsr()
    for start in range(0, develop_count, 128):
        partial = (prefix[start : start + 128] @ transposed).tocoo()
        row_indices = start + partial.row
        col_indices = partial.col
        candidates = (row_indices < col_indices) & (
            partial.data + tail[row_indices] >= cutoff - 1e-12
        )
        rows, cols = row_indices[candidates], col_indices[candidates]
        scores = np.asarray(vectors[rows].multiply(vectors[cols]).sum(axis=1)).ravel()
        matches = scores > cutoff
        for a, b in zip(rows[matches], cols[matches], strict=True):
            if identities[a] != identities[b]:
                yield int(a), int(b)
