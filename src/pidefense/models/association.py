"""Mine injection-label association rules and explain matches using JSON checkpoints."""

import json
import re
from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal
from unicodedata import category, normalize

import numpy as np
import pandas as pd  # type: ignore[import-untyped]

from pidefense.data.schema import PromptSample

RuleAlgorithm = Literal["fpgrowth", "apriori"]
INJECTION = "LABEL=injection"
BENIGN = "LABEL=benign"
_PREFIXES = ("token=", "bigram=", "structure=")
_WORDS = re.compile(r"[^\W\d_]{2,}")
_URL = re.compile(r"https?://|www\.")


@dataclass(frozen=True)
class RuleMiningConfig:
    """Bound transaction width and filter training rules by support, confidence and lift."""

    min_support: float = 0.02
    min_confidence: float = 0.75
    min_lift: float = 1.2
    min_token_count: int = 5
    max_vocabulary: int = 200
    max_antecedent: int = 2

    def __post_init__(self) -> None:
        """Reject thresholds and mining limits outside their meaningful ranges."""
        if not (0 < self.min_support <= 1 and 0 < self.min_confidence <= 1):
            raise ValueError("Minimum rule support and confidence must be in (0, 1]")
        if not 0 < self.min_lift < float("inf"):
            raise ValueError("Minimum lift must be finite and positive")
        if (
            self.min_token_count < 1 or self.max_vocabulary < 1
            or self.max_antecedent not in (1, 2, 3)
        ):
            raise ValueError("Invalid rule vocabulary limit or antecedent size")


def text_items(text: str) -> frozenset[str]:
    """Make binary word/bigram and structural items using identical train/runtime logic."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Association rules require non-empty text")
    normalized = normalize("NFKC", text).casefold()
    words = _WORDS.findall(normalized)
    items = {f"token={word}" for word in words}
    items.update(f"bigram={a} {b}" for a, b in zip(words, words[1:], strict=False))
    length = "short" if len(normalized) < 80 else "medium" if len(normalized) < 300 else "long"
    items.add(f"structure=length_{length}")
    if any(char in normalized for char in "ăđơư"):
        items.add("structure=vietnamese_diacritic")
    if "```" in normalized:
        items.add("structure=code_fence")
    if _URL.search(normalized):
        items.add("structure=url")
    if any(category(char).startswith("S") for char in normalized):
        items.add("structure=symbol")
    return frozenset(items)


@dataclass(frozen=True)
class RuleMetrics:
    """Store empirical joint/marginal scores and distinguish infinite conviction."""

    support: float
    confidence: float | None
    lift: float | None
    leverage: float
    conviction: float | None
    conviction_infinite: bool
    matches: int
    positive_matches: int


def measure_rule(matches: Sequence[bool], labels: Sequence[int]) -> RuleMetrics:
    """Compute support P(A,Y), confidence P(Y|A), lift, leverage and conviction."""
    if not matches or len(matches) != len(labels) or set(labels) - {0, 1}:
        raise ValueError("Rule metrics require aligned nonempty matches and binary labels")
    joint = sum(match and label == 1 for match, label in zip(matches, labels, strict=True))
    return rule_metrics(len(labels), sum(matches), sum(labels), joint)


def rule_metrics(total: int, antecedent: int, positive: int, joint: int) -> RuleMetrics:
    """Derive rule statistics from the total, two marginal counts and their intersection."""
    if not (0 <= joint <= min(antecedent, positive) and 0 < total
            and antecedent + positive - joint <= total):
        raise ValueError("Invalid rule contingency counts")
    support = joint / total
    prevalence = positive / total
    confidence = joint / antecedent if antecedent else None
    lift = confidence / prevalence if confidence is not None and prevalence else None
    leverage = support - antecedent / total * prevalence
    conviction = (
        (1 - prevalence) / (1 - confidence)
        if confidence is not None and confidence < 1 else None
    )
    return RuleMetrics(
        support, confidence, lift, leverage, conviction, confidence == 1 and prevalence < 1,
        antecedent, joint,
    )


@dataclass(frozen=True)
class AssociationRule:
    """Represent an antecedent whose fixed consequent is LABEL=injection."""

    antecedent: tuple[str, ...]
    metrics: RuleMetrics

    def matches(self, items: Collection[str]) -> bool:
        """Return true when every antecedent item is present."""
        return all(item in items for item in self.antecedent)


@dataclass(frozen=True)
class AssociationRules:
    """Keep a fixed train-mined rule list and validation-selected deployment cutoff."""

    rules: tuple[AssociationRule, ...]
    threshold: float = 0.5

    def __post_init__(self) -> None:
        """Require text-only antecedents without the training label marker."""
        if not 0 < self.threshold <= 1:
            raise ValueError("Rule cutoff must be in (0, 1]")
        for rule in self.rules:
            if (
                not rule.antecedent
                or len(set(rule.antecedent)) != len(rule.antecedent)
                or any(not item.startswith(_PREFIXES) for item in rule.antecedent)
                or rule.metrics.confidence is None
                or not 0 < rule.metrics.confidence <= 1
                or rule.metrics.lift is None
                or not 0 < rule.metrics.lift < float("inf")
            ):
                raise ValueError("Invalid injection rule")

    def explain(self, text: str) -> tuple[AssociationRule, ...]:
        """Return the train-mined rules whose antecedents match, without needing a label."""
        items = text_items(text)
        return tuple(rule for rule in self.rules if rule.matches(items))

    def save(self, path: Path) -> None:
        """Write a versioned JSON checkpoint for use without the mining dependency."""
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "consequent": INJECTION, **asdict(self)}
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                        encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "AssociationRules":
        """Rebuild the frozen rules and threshold from a local JSON checkpoint."""
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if payload["version"] != 1 or payload["consequent"] != INJECTION:
                raise ValueError("Unsupported association checkpoint")
            rules = tuple(
                AssociationRule(tuple(data["antecedent"]), RuleMetrics(**data["metrics"]))
                for data in payload["rules"]
            )
            return cls(rules, float(payload["threshold"]))
        except (TypeError, KeyError, AttributeError, ValueError) as exc:
            raise ValueError("Invalid association checkpoint") from exc


def match_score(matches: Sequence[AssociationRule]) -> float:
    """Rank by strongest train confidence, reserving 1.0 for a disabled operating point."""
    confidence = max((rule.metrics.confidence or 0.0 for rule in matches), default=0.0)
    return min(confidence, 1 - 1e-9)


def mine_associations(
    train: Sequence[PromptSample], config: RuleMiningConfig, algorithm: RuleAlgorithm
) -> AssociationRules:
    """Use FP-Growth or Apriori on train-only labeled transactions."""
    try:
        from mlxtend.frequent_patterns import apriori, fpgrowth  # type: ignore[import-untyped]
    except ImportError:
        raise ImportError("Install the rules extra to mine association rules") from None
    if {sample.label for sample in train} != {0, 1} or algorithm not in ("apriori", "fpgrowth"):
        raise ValueError("Mining requires both classes and FP-Growth or Apriori")
    docs = [text_items(sample.text) for sample in train]
    counts = Counter(item for doc in docs for item in doc)
    lexical = [item for item, count in sorted(counts.items(), key=lambda p: (-p[1], p[0]))
               if item.startswith(_PREFIXES[:2]) and count >= config.min_token_count]
    columns = sorted(
        {INJECTION, BENIGN, *lexical[:config.max_vocabulary]}
        | {item for item in counts if item.startswith("structure=")}
    )
    indices = {item: i for i, item in enumerate(columns)}
    binary = np.zeros((len(train), len(columns)), dtype=bool)
    for i, (doc, sample) in enumerate(zip(docs, train, strict=True)):
        binary[i, [indices[item] for item in doc if item in indices]] = True
        binary[i, indices[INJECTION if sample.label else BENIGN]] = True
    frame = pd.DataFrame(binary, columns=columns)
    settings = dict(min_support=config.min_support, use_colnames=True,
                    max_len=config.max_antecedent + 1)
    itemsets = (
        fpgrowth(frame, **settings) if algorithm == "fpgrowth"
        else apriori(frame, low_memory=True, **settings)
    )
    frequency = {
        row.itemsets: round(row.support * len(train)) for row in itemsets.itertuples(index=False)
    }
    positive = sum(sample.label for sample in train)
    rules = []
    for items, joint in frequency.items():
        if INJECTION in items and len(items) > 1:
            antecedent = items - {INJECTION}
            metrics = rule_metrics(len(train), frequency[antecedent], positive, joint)
            assert metrics.confidence is not None and metrics.lift is not None
            if metrics.confidence >= config.min_confidence and metrics.lift >= config.min_lift:
                rules.append(AssociationRule(tuple(sorted(antecedent)), metrics))
    rules.sort(key=lambda r: (-float(r.metrics.lift or 0), -r.metrics.support, r.antecedent))
    return AssociationRules(tuple(rules))
