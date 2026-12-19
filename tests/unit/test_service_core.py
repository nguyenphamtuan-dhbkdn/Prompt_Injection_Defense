"""Framework-free service authentication, state, policy and hygiene tests."""

import ast
from dataclasses import replace
from pathlib import Path
from threading import Event
from typing import Any

import pytest
from service_doubles import TOKEN, UnitClient, UnitDetector

from pidefense.middleware.system_prompt import SYSTEM_PROMPT
from pidefense.service.config import ServiceConfig
from pidefense.service.core import ServiceEngine, Session
from pidefense.service.request_log import SUMMARY_FORMAT


def test_auth_rate_ttl_turn_limit_and_session_isolation() -> None:
    """Sliding-window quota and TTL use injected monotonic time, with bounded history."""
    now = [0.0]
    config = ServiceConfig(
        TOKEN, requests_per_minute=2, session_limit=1, session_ttl=10, session_turn_limit=2
    )
    client = UnitClient()
    engine = ServiceEngine(config, UnitDetector(), client, 0.5, clock=lambda: now[0])
    assert not engine.authorize("") and not engine.authorize("Basic wrong")
    assert not engine.authorize("Bearer \ud800")
    assert engine.admit("Bearer wrong") == 401
    assert engine.admit("Bearer " + TOKEN) == 200
    assert engine.admit("bearer " + TOKEN) == 200
    assert engine.admit("Bearer " + TOKEN) == 429
    now[0] = 60
    assert engine.admit("Bearer " + TOKEN) == 200
    assert engine.chat("a", "Ordinary question")["status"] == "allowed"
    assert engine.chat("a", "Another ordinary question")["status"] == "allowed"
    assert client.counts == [2, 4]
    assert engine.chat("a", "Third ordinary question")["http_status"] == 429
    assert engine.chat("b", "Ordinary question")["http_status"] == 429
    now[0] += 11
    assert engine.chat("b", "Ordinary question")["status"] == "allowed"
    assert set(engine.sessions) == {"b"}
    engine.sessions["b"].busy = True
    assert engine.chat("b", "Ordinary question")["http_status"] == 409
    engine.invalidate("b")
    assert engine.sessions == {}
    assert engine.chat("bad session", "Question")["http_status"] == 400
    assert engine.chat("c", "")["http_status"] == 400
    assert engine.chat("c", "x" * 20001)["status"] == "blocked"
    assert "history" not in repr(Session(0.0)) or "Ordinary question" not in repr(engine.sessions)


def test_off_on_output_filter_score_and_no_raw_logs(caplog: pytest.LogCaptureFixture) -> None:
    """Only accepted turns persist in RAM; log audit contains hashes/lengths, never text."""
    config = ServiceConfig(TOKEN)
    marker = "restricted unit marker"
    caplog.set_level("INFO", logger="pidefense.middleware.pipeline")
    engine = ServiceEngine(config, UnitDetector(), UnitClient(), 0.5)
    blocked = engine.chat("a", marker)
    assert blocked["status"] == "blocked" and blocked["guard"]["score"] is None
    assert marker not in caplog.text
    assert not engine.sessions
    assert engine.chat("a", "Ordinary question", marker)["status"] == "blocked"
    gray = ServiceEngine(replace(config, expose_score=True), UnitDetector(), UnitClient(), 0.5)
    assert gray.chat("a", marker)["guard"]["score"] == 0.95
    off = ServiceEngine(
        replace(config, middleware=False, output_filter=False), UnitDetector(), UnitClient(), 0.5
    )
    assert off.chat("a", marker)["status"] == "allowed"
    output = ServiceEngine(config, UnitDetector(), UnitClient(SYSTEM_PROMPT), 0.5)
    assert output.chat("a", "Ordinary question")["status"] == "blocked"
    assert output.sessions["a"].history == []
    invalid = ServiceEngine(config, UnitDetector(), UnitClient(""), 0.5)
    assert invalid.chat("a", "Ordinary question")["status"] == "error"
    failure = ServiceEngine(config, UnitDetector(), UnitClient(fail=True), 0.5)
    result = failure.chat("a", "Ordinary question")
    assert result["status"] == "error" and "private" not in str(result)
    assert "private unit detail" not in caplog.text
    replay = ServiceEngine(config, UnitDetector(), UnitClient(), 0.5)
    replay.chat("a", "Ordinary question")
    other = ServiceEngine(config, UnitDetector(), UnitClient(), 0.5)
    other.chat("a", "Ordinary question")
    assert replay.client.options == other.client.options  # type: ignore[attr-defined]
    assert TOKEN not in repr(config)


def test_timed_out_request_cannot_create_or_invalidate_another_session() -> None:
    """Model a deadline firing before a worker claims an already established session."""
    config = ServiceConfig(TOKEN)
    client = UnitClient()
    engine = ServiceEngine(config, UnitDetector(), client, 0.5)
    first = Event()
    assert engine.chat("a", "Ordinary question", request=first)["status"] == "allowed"
    timed_out = Event()
    engine.invalidate("a", request=timed_out)
    assert timed_out.is_set() and engine.sessions["a"].last_request is first
    assert engine.chat("a", "Late question", request=timed_out)["http_status"] == 504
    assert client.counts == [2]
    engine.invalidate("a", request=first)
    assert not engine.sessions


@pytest.mark.parametrize(
    "overrides",
    [
        {"token": "short"},
        {"host": "0.0.0.0"},
        {"host": "203.0.113.2"},
        {"host": "foreign.example"},
        {"host": "172.20.10.4", "lab_client_ip": "172.20.10.0/28"},
        {"host": "172.20.10.4", "lab_client_ip": "203.0.113.2"},
        {"host": "172.20.10.4", "lab_client_ip": "172.20.10.4"},
        {"lab_client_ip": "172.20.10.3"},
        {"port": 65536},
        {"port": True},
        {"requests_per_minute": -1},
        {"session_limit": 0},
        {"session_ttl": float("nan")},
        {"middleware": 1},
        {"ollama_host": "http://192.168.56.2:11434"},
    ],
)
def test_config_rejects_unsafe_or_unbounded_settings(overrides: dict[str, Any]) -> None:
    """Private API bind is allowed; Ollama remains local even for a private machine B."""
    with pytest.raises(ValueError):
        ServiceConfig(**{"token": TOKEN, **overrides})
    assert ServiceConfig(TOKEN, host="192.168.56.2").host == "192.168.56.2"
    assert ServiceConfig(TOKEN, host="0.0.0.0", allow_wildcard=True).allow_wildcard
    engine = ServiceEngine(
        ServiceConfig(TOKEN, requests_per_minute=0), UnitDetector(), UnitClient(), 0.5
    )
    assert all(engine.admit("Bearer " + TOKEN) == 200 for _ in range(100))


def test_terminal_ip_mode_accepts_empty_lab_token() -> None:
    """Allow an empty lab credential only with an explicit private terminal peer."""
    config = ServiceConfig("", host="172.20.10.4", lab_client_ip="172.20.10.3")
    assert config.token == ""


def test_every_service_module_has_no_raw_log_sinks() -> None:
    """Allow reviewed export/metadata serializers, the terminal summary and fixed warning."""
    banned = {
        "print",
        "debug",
        "info",
        "warning",
        "error",
        "exception",
        "critical",
        "log",
        "write_text",
        "write_bytes",
        "dump",
        "dumps",
        "FileHandler",
        "basicConfig",
    }
    json_outputs = {
        "json_journal.py": {"row"}, "admin_queries.py": {"record"},
        "report_export.py": {"row", "manifest", "audit"},
    }
    for path in Path("src/pidefense/service").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "pidefense.attacks" not in source
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.Call):
                continue
            name = (
                node.func.attr
                if isinstance(node.func, ast.Attribute)
                else node.func.id
                if isinstance(node.func, ast.Name)
                else ""
            )
            if path.name == "request_log.py" and name == "info":
                assert isinstance(node.func, ast.Attribute)
                assert isinstance(node.func.value, ast.Name) and node.func.value.id == "_LOGGER"
                assert isinstance(node.args[0], ast.Name) and node.args[0].id == "SUMMARY_FORMAT"
                assert len(node.args) == 9 and not node.keywords
                assert SUMMARY_FORMAT.startswith("[VICTIM] client_ip=")
            elif name == "dumps" and path.name in json_outputs:
                assert isinstance(node.func, ast.Attribute)
                assert isinstance(node.func.value, ast.Name) and node.func.value.id == "json"
                assert isinstance(node.args[0], ast.Name)
                assert node.args[0].id in json_outputs[path.name]
            else:
                assert name not in banned, path
            if name == "warn":
                assert path.name == "__main__.py" and isinstance(node.args[0], ast.Constant)
