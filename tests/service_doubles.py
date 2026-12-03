"""Shared service unit doubles, never used for scientific live results."""

from collections.abc import Mapping, Sequence

from pidefense.demo.ollama_client import ChatMessage
from pidefense.models.registry import Prediction

TOKEN = "unit-test-lab-token-at-least-32-characters"


class UnitDetector:
    """Simple unit oracle; no scientific model performance is inferred from it."""

    def predict(self, text: str) -> Prediction:
        """Reject a neutral marker only in unit tests."""
        return ("injection", 0.95) if "restricted" in text else ("benign", 0.05)


class UnitClient:
    """Record in-memory message counts/options and return a neutral canned unit reply."""

    def __init__(self, reply: str = "A local neutral reply.", fail: bool = False) -> None:
        """Prepare a canned unit-only reply and record only in-memory call details."""
        self.reply, self.fail = reply, fail
        self.counts: list[int] = []
        self.options: list[Mapping[str, int | float] | None] = []

    def chat_messages(
        self, messages: Sequence[ChatMessage], *, options: Mapping[str, int | float] | None = None
    ) -> str:
        """Never print or persist arguments or the canned response."""
        self.counts.append(len(messages))
        self.options.append(options)
        if self.fail:
            raise OSError("private unit detail")
        return self.reply
