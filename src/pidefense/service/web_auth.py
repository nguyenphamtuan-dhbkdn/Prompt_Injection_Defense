"""Password verification and bounded browser sessions for the local Web Chat."""

import hmac
import re
from collections import deque
from collections.abc import Mapping
from hashlib import scrypt, sha256
from secrets import token_bytes, token_urlsafe
from threading import BoundedSemaphore, Lock
from time import monotonic

from pidefense.service.config import ServiceConfig, normalize_username, valid_password
from pidefense.service.web_store import Principal, UsernameTaken, WebStore

COOKIE = "pidefense_session"
SESSION_AGE = 8 * 60 * 60


class AuthLimited(Exception):
    """Signal that password work is temporarily over its time or concurrency budget."""


def browser_write(headers: Mapping[str, str]) -> bool:
    """Require a custom AJAX header; cross-origin fetches cannot set it without CORS."""
    return (
        headers.get("x-pi-defense-request") == "web"
        and headers.get("sec-fetch-site") in {None, "same-origin"}
    )


def _derive(password: str, salt: bytes) -> bytes:
    """Derive a 32-byte scrypt verifier with N=32768, r=8 and p=3."""
    return scrypt(password.encode("utf-8"), salt=salt, n=2**15, r=8, p=3,
                  maxmem=64 * 1024 * 1024, dklen=32)


def _session_digest(token: str) -> str | None:
    """Accept only the base64url form produced by token_urlsafe(32)."""
    if re.fullmatch(r"[A-Za-z0-9_-]{43}", token) is None:
        return None
    return sha256(token.encode("ascii")).hexdigest()


class WebAuth:
    """Use environment-backed admin credentials and in-memory session hashes."""

    def __init__(self, config: ServiceConfig, store: WebStore) -> None:
        """Initialize the super admin verifier and bounded per-process state."""
        name = normalize_username(config.super_admin_username or "")
        if name is None or config.super_admin_password is None:
            raise ValueError("Super admin credentials are required")
        if store.password_record(name) is not None:
            raise ValueError("Super admin username is already registered")
        self.store = store
        self.admin = Principal("administrator", "admin", config.requests_per_minute, name)
        self.salt = token_bytes(16)
        self.admin_digest = _derive(config.super_admin_password, self.salt)
        self.sessions: dict[str, tuple[str, float]] = {}
        self.attempts: deque[tuple[float, str]] = deque()
        self.lock = Lock()
        self.workers = BoundedSemaphore(2)

    def _claim(self, client: str) -> None:
        """Allow 12 attempts per client and 40 total in a sliding one-minute window."""
        now = monotonic()
        with self.lock:
            while self.attempts and self.attempts[0][0] <= now - 60:
                self.attempts.popleft()
            if len(self.attempts) >= 40 or sum(ip == client for _, ip in self.attempts) >= 12:
                raise AuthLimited
            if not self.workers.acquire(blocking=False):
                raise AuthLimited
            self.attempts.append((now, client))

    def authenticate(
        self, username: str, password: str, client: str, *, register: bool
    ) -> Principal | None:
        """Register a regular user or verify passwords with constant-time comparison."""
        name = normalize_username(username)
        if name is None or not valid_password(password):
            if register:
                raise ValueError("invalid_credentials")
            return None
        self._claim(client)
        try:
            if register:
                if name == self.admin.username:
                    raise UsernameTaken
                salt = token_bytes(16)
                return self.store.register(name, salt, _derive(password, salt), self.admin.quota)
            if name == self.admin.username:
                return self.admin if hmac.compare_digest(
                    _derive(password, self.salt), self.admin_digest
                ) else None
            record = self.store.password_record(name)
            if record is None:
                _derive(password, self.salt)
                return None
            account, salt, digest = record
            if not hmac.compare_digest(_derive(password, salt), digest):
                return None
            return self.store.account_principal(account)
        finally:
            self.workers.release()

    def issue(self, principal: Principal, previous_token: str) -> str:
        """Rotate the cookie on login and keep at most 1024 active sessions."""
        self.sign_out(previous_token)
        token = token_urlsafe(32)
        digest = sha256(token.encode("ascii")).hexdigest()
        now = monotonic()
        with self.lock:
            self.sessions = {key: row for key, row in self.sessions.items() if row[1] > now}
            if len(self.sessions) >= 1024:
                self.sessions.pop(next(iter(self.sessions)))
            self.sessions[digest] = (principal.id, now + SESSION_AGE)
        return token

    def sign_out(self, token: str) -> None:
        """Invalidate the session before the browser discards its cookie."""
        digest = _session_digest(token)
        if digest is not None:
            with self.lock:
                self.sessions.pop(digest, None)

    def principal(self, token: str) -> Principal | None:
        """Verify the session lifetime and read the latest managed account state."""
        digest = _session_digest(token)
        if digest is None:
            return None
        with self.lock:
            session = self.sessions.get(digest)
            if session is None or session[1] <= monotonic():
                self.sessions.pop(digest, None)
                return None
        account, _ = session
        return self.admin if account == self.admin.id else self.store.account_principal(account)
