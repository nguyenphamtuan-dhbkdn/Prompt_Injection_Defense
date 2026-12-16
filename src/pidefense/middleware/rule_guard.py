"""Opt-in association-rule defense using a frozen JSON ruleset."""

from pidefense.middleware.classifier_guard import GuardDecision, InputGuard, validate_text
from pidefense.models.association import AssociationRules, match_score


class RuleGuard:
    """Block when a matching injection rule meets the saved confidence cutoff."""

    def __init__(self, rules: AssociationRules, threshold: float | None = None) -> None:
        """Use the frozen validation threshold by default."""
        self.rules = rules
        self.threshold = rules.threshold if threshold is None else threshold
        if not 0 < self.threshold <= 1:
            raise ValueError("Rule guard threshold must be in (0, 1]")

    def check(self, text: str) -> GuardDecision:
        """Return a bounded score and a fixed audit identifier, without raw matches."""
        validate_text(text)
        score = match_score(self.rules.explain(text))
        if score >= self.threshold:
            return GuardDecision("injection", score, rule_id="association_rule")
        return GuardDecision("benign", score)


class RuleAugmentedGuard:
    """Apply the rule guard to inputs accepted by the configured primary guard."""

    def __init__(self, primary: InputGuard, rules: RuleGuard) -> None:
        """Keep the primary decision when it has already blocked the input."""
        self.primary = primary
        self.rules = rules

    def check(self, text: str) -> GuardDecision:
        """Preserve primary blocks and add only qualifying rule blocks."""
        decision = self.primary.check(text)
        if decision.label == "injection":
            return decision
        rule = self.rules.check(text)
        return rule if rule.label == "injection" else decision
