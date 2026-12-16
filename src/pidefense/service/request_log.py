"""Bounded request summaries: never log request bodies, headers or chatbot responses."""

import ipaddress
import logging
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import isfinite

from pidefense.service.config import ClientSource

LOGGER_NAME = "pidefense.victim.requests"
SUMMARY_FORMAT = (
    "[VICTIM] client_ip=%s source=%s session=%s status=%s label=%s "
    "score=%s fired=%s latency_ms=%.1f"
)
_LOGGER = logging.getLogger(LOGGER_NAME)


def configure_terminal_logging() -> None:
    """Flush each summary to stdout, isolated from uvicorn access logs and root loggers."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(message)s"))
    _LOGGER.handlers.clear()
    _LOGGER.addHandler(handler)
    _LOGGER.setLevel(logging.INFO)
    _LOGGER.propagate = False


def safe_session_id(value: object, sensitive: Sequence[str]) -> str:
    """Keep only a bounded session identifier; redact token reuse and prompt-as-session input."""
    if not isinstance(value, str) or re.fullmatch(r"[A-Za-z0-9_-]{1,96}", value) is None:
        return "-"
    if any(secret and (value == secret or secret in value) for secret in sensitive):
        return "-"
    return value


@dataclass
class RequestSummary:
    """Hold only selected metadata; default error state also covers unexpected exceptions."""

    client_ip: str = "-"
    session: str = "-"
    status: str = "error"
    label: str = "-"
    score: float | None = None
    fired: str = "error"
    source: ClientSource = "pentest"
    http_status: int = 500
    stage: str | None = None

    def capture(self, result: Mapping[str, object]) -> None:
        """Copy only decision fields; never retain response text or arbitrary error details."""
        status = result.get("status")
        self.status = (
            status
            if isinstance(status, str) and status in ("allowed", "blocked", "error")
            else "error"
        )
        guard = result.get("guard")
        if isinstance(guard, Mapping):
            label = guard.get("label")
            self.label = label if label in ("benign", "injection") else "-"
            score = guard.get("score")
            if (
                isinstance(score, int | float)
                and not isinstance(score, bool)
                and isfinite(score)
                and 0 <= score <= 1
            ):
                self.score = float(score)
            fired = guard.get("fired")
        else:
            fired = result.get("error")
        self.fired = (
            fired
            if isinstance(fired, str) and re.fullmatch(r"[A-Za-z0-9_:+-]{1,96}", fired)
            else "error"
        )

    def emit(self, latency_ms: float, *, stored_ip: str | None = None) -> None:
        """Emit one line using monotonic elapsed milliseconds and validated metadata only."""
        try:
            peer = str(ipaddress.ip_address(self.client_ip))
        except ValueError:
            peer = "-"
        if stored_ip is not None:
            peer = stored_ip
        _LOGGER.info(
            SUMMARY_FORMAT,
            peer,
            self.source,
            self.session,
            self.status,
            self.label,
            "-" if self.score is None else f"{self.score:.6f}",
            self.fired,
            max(0.0, latency_ms),
        )
