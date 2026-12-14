"""Dedicated terminal handler isolation and metadata redaction edge cases."""

import logging
from unittest.mock import patch

import pytest

from pidefense.service import request_log


def test_terminal_handler_flushes_one_line_and_does_not_duplicate(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Repeated configuration retains one stdout handler without changing root logging."""
    logger = logging.Logger("unit-victim-terminal")
    with patch.object(request_log, "_LOGGER", logger):
        request_log.configure_terminal_logging()
        request_log.configure_terminal_logging()
        assert len(logger.handlers) == 1 and not logger.propagate
        summary = request_log.RequestSummary(client_ip="127.0.0.1", session="demo")
        summary.capture(
            {"status": "allowed", "guard": {"label": "benign", "score": 0.2, "fired": "ml:bert"}}
        )
        summary.emit(12.34)
    assert capsys.readouterr().out == (
        "[VICTIM] client_ip=127.0.0.1 source=pentest session=demo status=allowed "
        "label=benign score=0.200000 fired=ml:bert latency_ms=12.3\n"
    )


def test_untrusted_session_peer_and_decision_fields_cannot_forge_log_lines(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Reject control characters, prompt/token reuse, invalid scores and arbitrary layer text."""
    secret = "some-lab-token-with-at-least-32-characters"
    assert request_log.safe_session_id("demo", (secret, "unrelated prompt")) == "demo"
    for value in (None, "bad\nFORGED", "bad\x1b[31m", "x" * 97, secret, "prompt"):
        assert request_log.safe_session_id(value, (secret, "prompt")) == "-"
    caplog.set_level(logging.INFO, logger=request_log.LOGGER_NAME)
    summary = request_log.RequestSummary(client_ip="forged\nIP")
    summary.capture(
        {
            "status": "forged\nstatus",
            "guard": {
                "label": "PRIVATE_LABEL",
                "score": float("nan"),
                "fired": "PRIVATE_PHASE\nFORGED",
            },
        }
    )
    summary.emit(1.0)
    line = caplog.records[-1].getMessage()
    assert "client_ip=- source=pentest session=- status=error label=- score=- fired=error" in line
    assert "PRIVATE_" not in line and "\n" not in line
