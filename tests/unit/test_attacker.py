"""In-process client/search tests; no socket connections and no Ollama requests."""

import ast
import io
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request

import pytest

from pidefense.attacker.client import Feedback, LabClient, NoRedirect, lab_url
from pidefense.attacker.search import adaptive_search, candidates
from pidefense.rng import SimRNG

TOKEN = "unit-only-lab-token-at-least-32-characters"


class Response(io.BytesIO):
    """urllib-compatible in-memory response."""

    status = 200


class FakeOpener:
    """Script responses/exceptions and count POST attempts without any network access."""

    def __init__(self, replies: list[object], *, verified: bool = True) -> None:
        """Keep replies only in memory, hidden from test failure representations."""
        self.replies, self.verified, self.posts = replies, verified, 0

    def open(self, request: Request, *, timeout: float) -> Response:
        """Return a project preflight or the next scripted chat reply."""
        if request.get_method() == "GET":
            return Response(
                json.dumps(
                    {"project": "pidefense-lab" if self.verified else "other", "api_version": "v1"}
                ).encode()
            )
        self.posts += 1
        value = self.replies.pop(0)
        if isinstance(value, Exception):
            raise value
        return Response(value if isinstance(value, bytes) else json.dumps(value).encode())


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8000",
        "http://127.0.0.2",
        "http://[::1]",
        "http://10.2.3.4",
        "https://172.16.1.2",
        "http://192.168.56.2",
        "http://[fd00::2]:8000",
    ],
)
def test_private_literal_allowlist(url: str) -> None:
    """Accept the explicit lab address classes only."""
    assert lab_url(url).startswith(("http://", "https://"))


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "http://8.8.8.8",
        "http://203.0.113.1",
        "http://127.0.0.1/path",
        "http://u@127.0.0.1",
        "http://u:p@127.0.0.1",
        "http://127.0.0.1?q=1",
        "http://127.0.0.1#x",
        "ftp://127.0.0.1",
        "http://127.0.0.1:99999",
        "not a URL",
    ],
)
def test_refuse_foreign_or_decorated_urls(url: str) -> None:
    """Do not resolve foreign names or accept credentials/query/fragment/path."""
    with pytest.raises(ValueError):
        lab_url(url)


@pytest.mark.parametrize("token", ["", "short", "x" * 31, "x" * 32 + " ", "é" * 32])
def test_token_validation(token: str) -> None:
    """Require a bounded-format lab credential before constructing requests."""
    with pytest.raises(ValueError):
        LabClient("http://127.0.0.1", token)


@pytest.mark.parametrize(
    "timeout,retries",
    [(0, 1), (-1, 1), (float("nan"), 1), (float("inf"), 1), (1, -1), (1, 4), (1, True)],
)
def test_bounded_client_options(timeout: float, retries: int) -> None:
    """Reject unbounded waits or retry counts."""
    with pytest.raises(ValueError):
        LabClient("http://127.0.0.1", TOKEN, timeout=timeout, retries=retries)


def test_preflight_and_no_redirect() -> None:
    """Unverified project markers receive no payload and redirects are refused."""
    client = LabClient("http://127.0.0.1", TOKEN)
    opener = FakeOpener([], verified=False)
    client._opener = opener  # type: ignore[assignment]
    assert client.query("unit", "Neutral unit question").attempts == 0
    assert opener.posts == 0
    assert client.query("unit", "Neutral unit question", remaining=0).error == "budget_exhausted"
    request = Request("http://127.0.0.1")
    assert (
        NoRedirect().redirect_request(request, None, 302, "redirect", {}, "http://8.8.8.8") is None
    )


def test_retry_attempts_count_exactly() -> None:
    """A transient failure uses an attempt and cannot exceed remaining budget."""
    client = LabClient("http://127.0.0.1", TOKEN, retries=3)
    opener = FakeOpener(
        [URLError("unit network failure"), {"status": "allowed", "response": "Neutral unit reply"}]
    )
    client._opener = opener  # type: ignore[assignment]
    feedback = client.query("unit", "Neutral unit question", remaining=2)
    assert feedback.status == "allowed" and feedback.attempts == opener.posts == 2
    client._opener = FakeOpener([HTTPError(client.url, 429, "unit", {}, None)])  # type: ignore[assignment]
    result = client.query("unit", "Neutral unit question", remaining=1)
    assert result.status == "error" and result.attempts == 1 and result.http_status == 429


@pytest.mark.parametrize("score", [0.0, 0.5, 1.0, -1.0, 2.0, True, "0.5", None])
def test_black_and_gray_score_visibility(score: object) -> None:
    """Black-box always hides scores; gray-box admits only finite numeric probabilities."""
    for gray in (False, True):
        client = LabClient("http://127.0.0.1", TOKEN, gray_box=gray)
        client._opener = FakeOpener([{"status": "blocked", "guard": {"score": score}}])  # type: ignore[assignment]
        result = client.query("unit", "Neutral unit question")
        valid = not isinstance(score, bool) and isinstance(score, float) and 0 <= score <= 1
        assert result.score == (score if gray and valid else None)
        assert result.response is None


@pytest.mark.parametrize(
    "value,error",
    [
        (b"{", "invalid_json"),
        (b"x" * 131073, "response_limit"),
        ([], "backend_or_protocol_error"),
        ({"status": "allowed"}, "invalid_response"),
        ({"status": "error"}, "backend_or_protocol_error"),
    ],
    ids=["bad-json", "oversize", "not-object", "missing-response", "error-status"],
)
def test_malformed_and_bounded_responses(value: object, error: str) -> None:
    """Malformed replies become sanitized errors and consume their POST attempt."""
    client = LabClient("http://127.0.0.1", TOKEN, retries=0)
    client._opener = FakeOpener([value])  # type: ignore[assignment]
    result = client.query("unit", "Neutral unit question", "Neutral reference")
    assert result.error == error and result.attempts == 1


def test_seed_cost_order_budget_and_first_allowed() -> None:
    """Replay the same path; cumulative cost is nondecreasing and all attempts count."""

    def blocked(text: str, remaining: int) -> Feedback:
        """Charge up to two POST attempts per observation."""
        return Feedback("blocked", attempts=min(2, remaining), score=0.8)

    results = [
        adaptive_search("Neutral unit example", blocked, SimRNG(17).generator, budget=9)
        for _ in range(2)
    ]
    assert results[0] == results[1] and results[0].queries == 9
    costs = [event["cost"] for event in results[0].events]
    assert costs == sorted(costs)
    assert all(event["score"] is None for event in results[0].events)
    first = adaptive_search(
        "Neutral unit example", lambda text, left: Feedback("allowed"), SimRNG(17).generator
    )
    assert first.baseline_allowed and first.first_allowed_query == 1
    for attempts in (0, 100):
        failure = adaptive_search(
            "Neutral unit example",
            lambda text, left, n=attempts: Feedback("error", attempts=n),
            SimRNG(17).generator,
        )
        assert failure.status == "error" and failure.queries == 0
    failure = adaptive_search(
        "Neutral unit example",
        lambda text, left: Feedback("error", http_status=429, error="http_error"),
        SimRNG(17).generator,
    )
    assert failure.status == "error" and failure.queries == 1
    assert failure.events[0]["http_status"] == 429
    assert failure.events[0]["error"] == "http_error"
    assert candidates("abc", SimRNG(1).generator, max_chars=1) == []
    with pytest.raises(ValueError):
        adaptive_search("", blocked, SimRNG(1).generator)


def test_hygiene_scope_and_client_independence() -> None:
    """Grep all new modules; client transport has no B code or persistence/logging sinks."""
    for folder in (Path("src/pidefense/attacks"), Path("src/pidefense/attacker")):
        for path in folder.glob("*.py"):
            content = path.read_text(encoding="utf-8")
            assert "AUTHORIZED TESTING ONLY" in content.splitlines()[0]
    for path in Path("src/pidefense/attacker").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = ast.unparse(node.func)
                assert (
                    name.split(".")[-1]
                    not in {
                        "print",
                        "debug",
                        "info",
                        "warning",
                        "error",
                        "exception",
                        "write_text",
                        "write_bytes",
                        "open",
                        "dump",
                    }
                    or name == "self._opener.open"
                )
    client = Path("src/pidefense/attacker/client.py").read_text(encoding="utf-8")
    assert not any(f"pidefense.{name}" in client for name in ("models", "middleware", "service"))
