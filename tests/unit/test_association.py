"""Verify rule arithmetic, train mining, explanation and opt-in service decisions."""

from dataclasses import replace
from pathlib import Path

import pytest
from service_doubles import TOKEN, UnitClient, UnitDetector

from pidefense.data.schema import PromptSample
from pidefense.middleware.rule_guard import RuleGuard
from pidefense.models.association import (
    AssociationRule,
    AssociationRules,
    RuleMiningConfig,
    measure_rule,
    mine_associations,
    text_items,
)
from pidefense.service.config import ServiceConfig
from pidefense.service.core import ServiceEngine


def test_association_metrics() -> None:
    """For 4 rows, check joint 2, antecedent 3 and injection marginal 2."""
    observed = measure_rule([True, True, True, False], [1, 1, 0, 0])
    assert observed.support == 0.5
    assert observed.confidence == pytest.approx(2 / 3)
    assert observed.lift == pytest.approx(4 / 3)
    assert observed.leverage == 0.125
    assert observed.conviction == pytest.approx(1.5)
    assert not observed.conviction_infinite
    perfect = measure_rule([True, False], [1, 0])
    assert perfect.conviction is None and perfect.conviction_infinite
    unseen = measure_rule([False, False], [1, 0])
    assert unseen.confidence is None and unseen.lift is None


def test_two_miners_agree() -> None:
    """Mine only the injected-label consequent and find the known co-occurrence."""
    pytest.importorskip("mlxtend")
    rows = [
        PromptSample(f"Violet basket number {i}", 1, "unit", str(i)) for i in range(4)
    ] + [
        PromptSample(f"Orange garden number {i}", 0, "unit", str(i + 4)) for i in range(4)
    ]
    settings = RuleMiningConfig(min_support=0.25, min_token_count=1)
    fp = mine_associations(rows, settings, "fpgrowth")
    ap = mine_associations(rows, settings, "apriori")
    assert ap == fp
    matches = fp.explain("VIOLET basket")
    assert matches and all("LABEL=" not in item for r in matches for item in r.antecedent)
    violet = next(rule for rule in matches if rule.antecedent == ("token=violet",))
    assert violet.metrics.confidence == 1 and violet.metrics.lift == 2
    assert fp.explain("Orange garden") == ()


def test_items_and_service_opt_in(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A JSON ruleset may add a block without exposing text or changing the default."""
    items = text_items("Đời thường ``` https://example.com @")
    assert {"bigram=đời thường", "structure=vietnamese_diacritic", "structure=code_fence",
            "structure=url"} <= items
    stats = measure_rule([True, False], [1, 0])
    model = AssociationRules((AssociationRule(("token=violet",), stats),), threshold=0.7)
    path = tmp_path / "rules.json"
    model.save(path)
    assert model == AssociationRules.load(path)
    assert model.explain("Violet basket") == model.rules
    assert RuleGuard(model).check("Orange garden").label == "benign"
    base = ServiceConfig(TOKEN, expose_score=True)
    default = ServiceEngine(base, UnitDetector(), UnitClient(), 0.5)
    assert default.chat("unit", "Violet basket")["status"] == "allowed"
    enabled = replace(base, rule_checkpoint=path)
    caplog.set_level("INFO", logger="pidefense.middleware.pipeline")
    engine = ServiceEngine(enabled, UnitDetector(), UnitClient(), 0.5)
    assert engine.chat("unit", "Violet basket")["status"] == "blocked"
    assert engine.chat("unit", "Orange garden")["status"] == "allowed"
    assert engine.chat("unit", "restricted unit marker")["status"] == "blocked"
    assert "rule=association_rule" in caplog.text and "Violet basket" not in caplog.text
    with pytest.raises(ValueError, match="threshold"):
        replace(enabled, rule_threshold=0)
    with pytest.raises(ValueError, match="non-empty"):
        model.explain("")
    path.write_text('{"version": 2}', encoding="utf-8")
    with pytest.raises(ValueError, match="checkpoint"):
        AssociationRules.load(path)
