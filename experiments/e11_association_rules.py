"""Mine train-only label rules and assess rule guards on frozen local validation and test."""

import argparse
import json
import re
from collections import defaultdict
from dataclasses import asdict, replace
from importlib.metadata import version
from math import nextafter
from pathlib import Path
from time import perf_counter
from typing import Any

from extended_common import subset, write_csv
from threadpoolctl import threadpool_limits  # type: ignore[import-untyped]

from pidefense.config import Config, load_config
from pidefense.data.multisource import load_corpus
from pidefense.data.schema import PromptSample
from pidefense.eval.comparison import summary
from pidefense.eval.metrics import false_positive_rate
from pidefense.eval.operating import select_threshold
from pidefense.middleware.anomaly_guard import or_score
from pidefense.models.association import (
    INJECTION,
    AssociationRules,
    RuleAlgorithm,
    RuleMiningConfig,
    match_score,
    mine_associations,
    rule_metrics,
    text_items,
)
from pidefense.models.classical import train_logreg
from pidefense.provenance import provenance, write_metadata
from pidefense.rng import SimRNG

ALGORITHMS: tuple[RuleAlgorithm, ...] = ("fpgrowth", "apriori")
METRICS = ("precision", "recall", "f1", "fpr", "tp", "tn", "fp", "fn")
RULE_FIELDS = (
    "algorithm", "antecedent", "consequent", "rank_lift", "rank_confidence", "deployable",
    "classifier_false_negatives_matched", "classifier_false_positives_matched",
    *(f"{split}_{key}" for split in ("train", "validation", "test") for key in (
        "support", "confidence", "lift", "leverage", "conviction", "conviction_infinite",
        "matches", "positive_matches",
    )),
)


def _postings(rows: tuple[PromptSample, ...]) -> dict[str, set[int]]:
    index: dict[str, set[int]] = defaultdict(set)
    for i, row in enumerate(rows):
        for item in text_items(row.text):
            index[item].add(i)
    return index


def _cover(items: tuple[str, ...], index: dict[str, set[int]]) -> set[int]:
    return set.intersection(*(index.get(item, set()) for item in items))


def _rule_rows(
    algorithms: dict[str, AssociationRules],
    frozen: AssociationRules,
    val: tuple[PromptSample, ...],
    test: tuple[PromptSample, ...],
    classifier_scores: list[float],
    threshold: float,
) -> list[dict[str, Any]]:
    val_index, test_index = _postings(val), _postings(test)
    val_pos = {i for i, row in enumerate(val) if row.label}
    test_pos = {i for i, row in enumerate(test) if row.label}
    classifier_pos = {i for i, score in enumerate(classifier_scores) if score >= threshold}
    false_negatives, false_positives = test_pos - classifier_pos, classifier_pos - test_pos
    deployable = {
        rule.antecedent for rule in frozen.rules if match_score([rule]) >= frozen.threshold
    }
    rows = []
    for name, rules in algorithms.items():
        by_confidence = sorted(
            rules.rules,
            key=lambda r: (-(r.metrics.confidence or 0), -(r.metrics.lift or 0), r.antecedent),
        )
        confidence_rank = {rule.antecedent: i for i, rule in enumerate(by_confidence, 1)}
        for rank, rule in enumerate(rules.rules, 1):
            val_rows = _cover(rule.antecedent, val_index)
            test_rows = _cover(rule.antecedent, test_index)
            observed = {
                "train": rule.metrics,
                "validation": rule_metrics(len(val), len(val_rows), len(val_pos),
                                           len(val_rows & val_pos)),
                "test": rule_metrics(len(test), len(test_rows), len(test_pos),
                                     len(test_rows & test_pos)),
            }
            rows.append(dict(
                algorithm=name, antecedent=json.dumps(rule.antecedent, ensure_ascii=False),
                consequent=INJECTION, rank_lift=rank,
                rank_confidence=confidence_rank[rule.antecedent],
                deployable=name == "fpgrowth" and rule.antecedent in deployable,
                classifier_false_negatives_matched=len(test_rows & false_negatives),
                classifier_false_positives_matched=len(test_rows & false_positives),
                **{f"{split}_{key}": value for split, scores in observed.items()
                   for key, value in asdict(scores).items()},
            ))
    return rows


def run(
    config: Config,
    settings: RuleMiningConfig,
    output: Path,
    tag: str,
    *,
    fixture: bool = False,
    train_limit: int = 4000,
    max_fpr: float = 0.05,
    top: int = 20,
    max_rules: int = 200,
) -> None:
    """Evaluate the fixed rule checkpoint, classifier and their OR on the same test IDs."""
    if (not re.fullmatch(r"[a-zA-Z0-9_-]+", tag) or train_limit < 0
            or min(top, max_rules) < 1 or not 0 <= max_fpr <= 1):
        raise ValueError("Invalid rule experiment tag, budget or cutoff")
    stem = output / "tables" / f"e11_rules_{tag}"
    reports = {name: stem.with_name(f"{stem.name}_{name}.csv")
               for name in ("metrics", "mining", "heldout", "top")}
    checkpoint = stem.with_suffix(".rules.json")
    metadata_path = stem.with_suffix(".metadata.json")
    if any(path.exists() for path in (*reports.values(), checkpoint, metadata_path)):
        raise FileExistsError("Association experiment output already exists; choose a new tag")
    rng = SimRNG(config.seed).generator
    splits = load_corpus(config.data, rng, offline=True, fixture=fixture).splits
    train = subset(splits.train, train_limit, rng)
    algorithms = {}
    timings = {}
    with threadpool_limits(limits=2):
        for algorithm in ALGORITHMS:
            start = perf_counter()
            algorithms[algorithm] = mine_associations(train, settings, algorithm)
            timings[algorithm] = perf_counter() - start
        baseline = train_logreg(train, rng)
        val_text = [row.text for row in splits.val]
        val_labels = [row.label for row in splits.val]
        baseline_cutoff = select_threshold(val_labels, baseline.score_batch(val_text), max_fpr)
        candidate = AssociationRules(algorithms["fpgrowth"].rules[:max_rules])
        val_scores = [match_score(candidate.explain(text)) for text in val_text]
        rule_cutoff = select_threshold(val_labels, val_scores, max_fpr).threshold
        frozen = replace(candidate, threshold=max(nextafter(0.0, 1.0), rule_cutoff))
        test_text = [row.text for row in splits.test]
        classifier = baseline.score_batch(test_text)
    labels = [row.label for row in splits.test]
    rules = [match_score(frozen.explain(text)) for text in test_text]
    combined = [or_score(a, b, baseline_cutoff.threshold, frozen.threshold)
                for a, b in zip(classifier, rules, strict=True)]
    scores = []
    for name, predictions, cutoff in (
        ("classifier_logreg", classifier, baseline_cutoff.threshold),
        ("rule_guard", rules, frozen.threshold),
        ("classifier_or_rules", combined, 0.5),
    ):
        stats = summary(labels, predictions, cutoff)
        stats["fpr"] = false_positive_rate(
            [s for y, s in zip(labels, predictions, strict=True) if not y], cutoff,
        )
        new_blocks = [
            label for label, prior, score in zip(labels, classifier, predictions, strict=True)
            if prior < baseline_cutoff.threshold and score >= cutoff
        ]
        scores.append(dict(
            model=name, threshold=cutoff, n_test=len(labels),
            false_positives_added=new_blocks.count(0),
            false_negatives_recovered=new_blocks.count(1),
            **{key: stats[key] for key in METRICS},
        ))
    for row in scores:
        row["fpr_delta_vs_classifier"] = row["fpr"] - scores[0]["fpr"]
    details = _rule_rows(algorithms, frozen, splits.val, splits.test, classifier,
                         baseline_cutoff.threshold)
    agreement = algorithms["fpgrowth"].rules == algorithms["apriori"].rules
    mining = [dict(algorithm=name, rules=len(ruleset.rules), seconds=timings[name],
                   same_rules_and_train_metrics=agreement) for name, ruleset in algorithms.items()]
    write_csv(reports["metrics"], scores)
    write_csv(reports["mining"], mining)
    for name, rows in (
        ("heldout", details),
        ("top", [row for row in details if min(row["rank_lift"], row["rank_confidence"]) <= top]),
    ):
        if rows:
            write_csv(reports[name], rows)
        else:
            reports[name].write_text(",".join(RULE_FIELDS) + "\n", encoding="utf-8")
    frozen.save(checkpoint)
    metadata = provenance(
        asdict(config), config.seed, replace(splits, train=train),
        {
            **asdict(settings), "train_limit": train_limit, "train_used": len(train),
            "top": top, "max_deployment_rules": max_rules, "max_validation_fpr": max_fpr,
            "threshold_rationale": (
                "Support filters rare conjunctions; confidence favors injection-dominant matches; "
                "lift compares confidence to train injection prevalence. Validation alone fixes "
                "the score cutoff and the test set does not select rules."
            ),
            "validation_rule_fpr": false_positive_rate(
                [s for y, s in zip(val_labels, val_scores, strict=True) if not y], frozen.threshold
            ),
            "validation_classifier_fpr": baseline_cutoff.fpr,
        },
    )
    metadata.pop("splits")
    metadata["versions"]["mlxtend"] = version("mlxtend")
    write_metadata(metadata_path, metadata, [*reports.values(), checkpoint])


def main() -> None:
    """Run FP-Growth and Apriori offline with a bounded CPU vocabulary."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-config", type=Path, default=Path("configs/data_multisource.yaml"))
    parser.add_argument("--output", type=Path, default=Path("results"))
    parser.add_argument("--tag", default="cpu")
    parser.add_argument("--fixture", action="store_true")
    parser.add_argument("--train-limit", type=int, default=4000)
    parser.add_argument("--max-fpr", type=float, default=0.05)
    parser.add_argument("--min-support", type=float, default=0.02)
    parser.add_argument("--min-confidence", type=float, default=0.75)
    parser.add_argument("--min-lift", type=float, default=1.2)
    parser.add_argument("--min-token-count", type=int, default=5)
    parser.add_argument("--max-vocabulary", type=int, default=200)
    parser.add_argument("--max-antecedent", type=int, default=2)
    parser.add_argument("--top", type=int, default=20)
    parser.add_argument("--max-rules", type=int, default=200)
    args = parser.parse_args()
    settings = RuleMiningConfig(
        args.min_support, args.min_confidence, args.min_lift, args.min_token_count,
        args.max_vocabulary, args.max_antecedent,
    )
    run(load_config(args.data_config), settings, args.output, args.tag, fixture=args.fixture,
        train_limit=args.train_limit, max_fpr=args.max_fpr, top=args.top, max_rules=args.max_rules)


if __name__ == "__main__":
    main()
