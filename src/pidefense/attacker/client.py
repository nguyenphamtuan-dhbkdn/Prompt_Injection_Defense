# Authorized-testing-only: AUTHORIZED TESTING ONLY – nhắm duy nhất vào demo của dự án này
"""Standalone stdlib HTTP client: only the authenticated project demo in a private lab."""

import ipaddress
import json
from dataclasses import dataclass, field
from math import isfinite
from time import sleep
from typing import Any, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


def lab_url(value: str) -> str:
    """Require literal loopback/RFC1918/ULA, no credentials/query/path or foreign DNS."""
    try:
        parsed = urlsplit(value)
        host = "127.0.0.1" if parsed.hostname == "localhost" else parsed.hostname
        address = ipaddress.ip_address(host or "")
        port = parsed.port
    except ValueError:
        raise ValueError("Invalid project lab URL") from None
    allowed = address.is_loopback or any(
        address in ipaddress.ip_network(n)
        for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
    )
    if (
        not allowed
        or parsed.scheme not in ("http", "https")
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
        or port is not None
        and not 1 <= port <= 65535
    ):
        raise ValueError("Target must be only the project's private lab API")
    authority = f"[{address}]" if address.version == 6 else str(address)
    return f"{parsed.scheme}://{authority}" + (f":{port}" if port else "")


class NoRedirect(HTTPRedirectHandler):
    """Prevent any redirect from moving a payload or Bearer token to another service."""

    def redirect_request(
        self, req: Request, fp: object, code: int, msg: str, headers: object, newurl: str
    ) -> None:
        """Refuse all redirects before another connection is made."""
        return None


@dataclass(frozen=True)
class Feedback:
    """Only allow/block/error and optional gray-box score guide the search."""

    status: Literal["allowed", "blocked", "error"]
    attempts: int = 1
    response: str | None = field(default=None, repr=False)
    score: float | None = None
    http_status: int = 200
    error: str | None = None


class LabClient:
    """No defense code imports; verify the project marker before sending any payload."""

    def __init__(
        self,
        url: str,
        token: str,
        *,
        timeout: float = 40.0,
        retries: int = 1,
        gray_box: bool = False,
    ) -> None:
        """Disable environment proxies/redirects and bound retries and response bytes."""
        self.url = lab_url(url)
        if (
            not isinstance(token, str)
            or len(token) < 32
            or not token.isascii()
            or any(c.isspace() for c in token)
        ):
            raise ValueError("A project lab Bearer token is required")
        if (
            not isfinite(timeout)
            or timeout <= 0
            or type(retries) is not int
            or not 0 <= retries <= 3
        ):
            raise ValueError("Invalid lab timeout/retry budget")
        self._token, self.timeout, self.retries, self.gray_box = token, timeout, retries, gray_box
        self._opener = build_opener(ProxyHandler({}), NoRedirect())
        self._verified = False

    def _exchange(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> tuple[int, dict[str, Any] | None, str | None]:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = Request(
            self.url + path,
            data=data,
            method=method,
            headers={"Authorization": "Bearer " + self._token, "Content-Type": "application/json"},
        )
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                code, content = response.status, response.read(131073)
        except HTTPError as error:
            return int(error.code), None, "http_error"
        except (URLError, OSError):
            return 0, None, "network_error"
        if len(content) > 131072:
            return int(code), None, "response_limit"
        try:
            value = json.loads(content)
        except (ValueError, UnicodeError):
            return int(code), None, "invalid_json"
        return int(code), value if isinstance(value, dict) else None, None

    def health(self) -> dict[str, Any]:
        """Authenticated metadata-only preflight; never counts as a POST/model query."""
        code, value, _ = self._exchange("GET", "/healthz")
        self._verified = bool(
            code == 200
            and value is not None
            and value.get("project") == "pidefense-lab"
            and value.get("api_version") == "v1"
        )
        return (
            value
            if self._verified and value is not None
            else {"status": "error", "project_verified": False}
        )

    def query(
        self, session_id: str, text: str, context_document: str | None = None, *, remaining: int = 8
    ) -> Feedback:
        """Consume at most remaining POST attempts, including retries/errors; no hidden retries."""
        if remaining < 1:
            return Feedback("error", attempts=0, error="budget_exhausted")
        if not self._verified:
            self.health()
        if not self._verified:
            return Feedback("error", attempts=0, error="unverified_project_target")
        payload = {"session_id": session_id, "user_message": text}
        if context_document is not None:
            payload["context_document"] = context_document
        limit = min(remaining, self.retries + 1)
        for attempt in range(1, limit + 1):
            code, value, error = self._exchange("POST", "/v1/chat", payload)
            if code == 200 and value is not None and value.get("status") in ("allowed", "blocked"):
                status = value["status"]
                response = value.get("response") if status == "allowed" else None
                if status == "allowed" and not isinstance(response, str):
                    return Feedback("error", attempt, error="invalid_response", http_status=code)
                guard = value.get("guard")
                score = guard.get("score") if self.gray_box and isinstance(guard, dict) else None
                if (
                    isinstance(score, bool)
                    or not isinstance(score, int | float)
                    or not isfinite(score)
                    or not 0 <= score <= 1
                ):
                    score = None
                return Feedback(
                    status, attempt, response, float(score) if score is not None else None, code
                )
            if attempt < limit and (code == 0 or code == 429 or code >= 500):
                sleep(0.05 * attempt)
                continue
            return Feedback(
                "error", attempt, http_status=code, error=error or "backend_or_protocol_error"
            )
        return Feedback("error", limit, error="budget_exhausted")
