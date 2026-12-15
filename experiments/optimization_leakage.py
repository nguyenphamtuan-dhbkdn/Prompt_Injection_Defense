"""Exact cross-partition Jaccard audit over canonical character trigrams."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from fractions import Fraction

from pidefense.data.schema import PromptSample, text_identity


@dataclass(frozen=True)
class Audit:
    """Keep disjoint match categories and IDs eligible for removal on the left only."""

    exact: int = 0
    normalized_only: int = 0
    high_similarity_only: int = 0
    left_ids: frozenset[str] = field(default_factory=frozenset)


class LeakageChecker:
    """Index rare-first gram prefixes to find every pair above the exact Jaccard cutoff."""

    def __init__(self, rows: Iterable[PromptSample], cutoff: float) -> None:
        """Canonicalize NFKC/case/whitespace, then count each boundary trigram once per row."""
        self.cutoff = Fraction(str(cutoff))
        if not 0 < self.cutoff < 1:
            raise ValueError("Jaccard cutoff must be between zero and one")
        frequencies: Counter[int] = Counter()
        vocabulary: dict[str, int] = {}
        self.normalized: dict[str, str] = {}
        self.grams: dict[str, set[int]] = {}
        for row in rows:
            key = row.source_id
            if key in self.grams:
                raise ValueError("Duplicate ID across audit partitions")
            self.normalized[key] = text_identity(row.text)
            text = " " + self.normalized[key] + " "
            tokens = {
                vocabulary.setdefault(text[i : i + 3], len(vocabulary))
                for i in range(len(text) - 2)
            }
            self.grams[key] = tokens
            frequencies.update(tokens)
        self.prefixes = {key: self._prefix(grams, frequencies) for key, grams in self.grams.items()}

    def _prefix(self, grams: set[int], frequencies: Counter[int]) -> list[int]:
        """Any pair with Jaccard ≥ t shares a gram in both prefixes of length n−ceil(tn)+1."""
        required_overlap = -(-self.cutoff.numerator * len(grams) // self.cutoff.denominator)
        return sorted(grams, key=lambda gram: (frequencies[gram], gram))[
            : len(grams) - required_overlap + 1
        ]

    def cross(self, left: Sequence[PromptSample], right: Sequence[PromptSample]) -> Audit:
        """Count each pair once, using exact > cutoff intersection/union verification."""
        postings: dict[int, list[PromptSample]] = defaultdict(list)
        for row in right:
            for gram in self.prefixes[row.source_id]:
                postings[gram].append(row)
        exact = normalized_only = high_similarity_only = 0
        matches: set[str] = set()
        for a in left:
            grams = self.grams[a.source_id]
            candidates = {b for gram in self.prefixes[a.source_id] for b in postings.get(gram, ())}
            for b in candidates:
                other = self.grams[b.source_id]
                if (
                    min(len(grams), len(other)) * self.cutoff.denominator
                    <= max(len(grams), len(other)) * self.cutoff.numerator
                ):
                    continue
                common = len(grams & other)
                union = len(grams) + len(other) - common
                if common * self.cutoff.denominator <= union * self.cutoff.numerator:
                    continue
                matches.add(a.source_id)
                if a.text == b.text:
                    exact += 1
                elif self.normalized[a.source_id] == self.normalized[b.source_id]:
                    normalized_only += 1
                else:
                    high_similarity_only += 1
        return Audit(exact, normalized_only, high_similarity_only, frozenset(matches))
