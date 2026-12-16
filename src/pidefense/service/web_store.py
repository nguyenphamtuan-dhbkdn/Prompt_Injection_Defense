"""Persist managed Web Chat accounts and redacted operational events in SQLite."""

import hmac
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from secrets import token_hex, token_urlsafe
from time import time
from typing import Any, Literal

from pidefense.service.config import ServiceConfig

Role = Literal["user", "reviewer", "admin"]
REASONS = {"ordinary_question", "quoted_material", "other"}
OUTCOMES = {"false_positive", "correct_block", "inconclusive"}
DAY = 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL,
    token_sha256 TEXT NOT NULL UNIQUE, quota INTEGER NOT NULL,
    created INTEGER NOT NULL, revoked INTEGER
);
CREATE TABLE IF NOT EXISTS web_passwords (
    username TEXT PRIMARY KEY,
    account_id TEXT NOT NULL UNIQUE REFERENCES accounts(id) ON DELETE CASCADE,
    salt BLOB NOT NULL, digest BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL, created INTEGER NOT NULL,
    status TEXT NOT NULL, http_status INTEGER NOT NULL, stage TEXT,
    latency_ms REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS web_events_date ON events(created);
CREATE TABLE IF NOT EXISTS reports (
    event_id TEXT PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
    reason TEXT NOT NULL, created INTEGER NOT NULL, outcome TEXT, reviewed INTEGER,
    reviewer TEXT
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS admin_audit (
    id INTEGER PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL,
    target TEXT NOT NULL, created INTEGER NOT NULL
);
"""


@dataclass(frozen=True)
class Principal:
    """Use a server-assigned account ID for ownership and quota enforcement."""

    id: str
    role: Role
    quota: int
    username: str | None = None


class UsernameTaken(ValueError):
    """Signal that a normalized username cannot be registered twice."""


class WebStore:
    """Use short transactions and keep chat content and credentials out of persisted events."""

    def __init__(self, path: Path) -> None:
        """Initialize the local store and prune expired operational metadata."""
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(SCHEMA)
            self.prune(db, int(time()))

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Open a per-operation connection with rollback on failure and cascading deletes."""
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def prune(db: sqlite3.Connection, now: int) -> None:
        """Keep thirty days of reports, chat metadata and administrative actions."""
        cutoff = now - 30 * DAY
        db.execute("DELETE FROM events WHERE created < ?", (cutoff,))
        db.execute("DELETE FROM admin_audit WHERE created < ?", (cutoff,))

    def principal(self, header: str, config: ServiceConfig) -> Principal | None:
        """Resolve a scoped bearer token in the configured Web Chat access mode."""
        parts = header.split()
        if (
            len(parts) != 2 or parts[0].casefold() != "bearer"
            or len(parts[1]) < 32 or not parts[1].isascii()
        ):
            return None
        token = parts[1]
        digest = sha256(token.encode("ascii")).hexdigest()
        if config.web_admin_token is None:
            legacy = config.web_token
            if legacy is not None and hmac.compare_digest(token, legacy):
                return Principal(f"legacy-{digest[:32]}", "user", config.requests_per_minute)
            return None
        if hmac.compare_digest(token, config.web_admin_token):
            return Principal("administrator", "admin", config.requests_per_minute)
        with self.connect() as db:
            row = db.execute(
                "SELECT id, role, quota FROM accounts WHERE token_sha256=? AND revoked IS NULL",
                (digest,),
            ).fetchone()
        if row is None or row["role"] not in ("user", "reviewer"):
            return None
        return Principal(row["id"], row["role"], row["quota"])

    def register(
        self, username: str, salt: bytes, digest: bytes, quota: int
    ) -> Principal:
        """Atomically create a regular account and store its salted password digest."""
        account = token_hex(16)
        with self.connect() as db:
            db.execute(
                "INSERT INTO accounts(id,name,role,token_sha256,quota,created) VALUES(?,?,?,?,?,?)",
                (account, username, "user", f"password:{account}", quota, int(time())),
            )
            inserted = db.execute(
                "INSERT INTO web_passwords VALUES(?,?,?,?) ON CONFLICT(username) DO NOTHING",
                (username, account, salt, digest),
            ).rowcount
            if not inserted:
                raise UsernameTaken
        return Principal(account, "user", quota, username)

    def password_record(self, username: str) -> tuple[str, bytes, bytes] | None:
        """Look up the account ID and password verification material by username."""
        with self.connect() as db:
            row = db.execute(
                "SELECT account_id,salt,digest FROM web_passwords WHERE username=?", (username,)
            ).fetchone()
        return (row["account_id"], row["salt"], row["digest"]) if row is not None else None

    def account_principal(self, account: str) -> Principal | None:
        """Resolve each session against the latest role, quota and revocation state."""
        with self.connect() as db:
            row = db.execute(
                "SELECT username,role,quota FROM accounts JOIN web_passwords "
                "ON accounts.id=account_id WHERE accounts.id=? AND revoked IS NULL", (account,)
            ).fetchone()
        if row is None or row["role"] not in {"user", "reviewer"}:
            return None
        return Principal(account, row["role"], row["quota"], row["username"])

    def change_role(self, actor: str, account: str, role: str) -> bool:
        """Set the role of an active password account within the allowed member roles."""
        if role not in {"user", "reviewer"}:
            raise ValueError("invalid_account_options")
        with self.connect() as db:
            changed = db.execute(
                "UPDATE accounts SET role=? WHERE id=? AND revoked IS NULL "
                "AND id IN (SELECT account_id FROM web_passwords)", (role, account),
            ).rowcount
            if changed:
                self.audit(db, actor, "account_role_changed", account, int(time()))
        return bool(changed)

    @staticmethod
    def audit(db: sqlite3.Connection, actor: str, action: str, target: str, now: int) -> None:
        """Record account or configuration changes without user-supplied text."""
        db.execute(
            "INSERT INTO admin_audit(actor,action,target,created) VALUES(?,?,?,?)",
            (actor, action, target, now),
        )

    def create_account(
        self, actor: str, name: str, role: str, quota: int
    ) -> dict[str, Any]:
        """Issue one high-entropy token and persist only its SHA-256 digest."""
        if not re.fullmatch(r"[\w .-]{1,48}", name) or not name.strip():
            raise ValueError("invalid_account_name")
        if role not in {"user", "reviewer"}:
            raise ValueError("invalid_account_options")
        self.validate_quota(quota)
        account, token, now = token_hex(16), token_urlsafe(32), int(time())
        digest = sha256(token.encode("ascii")).hexdigest()
        with self.connect() as db:
            db.execute(
                "INSERT INTO accounts(id,name,role,token_sha256,quota,created) VALUES(?,?,?,?,?,?)",
                (account, name.strip(), role, digest, quota, now),
            )
            self.audit(db, actor, "account_created", account, now)
        return {"id": account, "name": name.strip(), "role": role, "quota": quota, "token": token}

    @staticmethod
    def validate_quota(quota: int) -> None:
        """Require a positive, bounded per-minute account quota."""
        if type(quota) is not int or not 1 <= quota <= 10000:
            raise ValueError("invalid_account_quota")

    def change_quota(self, actor: str, account: str, quota: int) -> bool:
        """Update the quota for future requests by an active individual account."""
        self.validate_quota(quota)
        now = int(time())
        with self.connect() as db:
            changed = db.execute(
                "UPDATE accounts SET quota=? WHERE id=? AND revoked IS NULL", (quota, account)
            ).rowcount
            if changed:
                self.audit(db, actor, "account_quota_changed", account, now)
        return bool(changed)

    def revoke(self, actor: str, account: str) -> bool:
        """Revoke an active member atomically and keep its identifier for audit records."""
        now = int(time())
        with self.connect() as db:
            changed = db.execute(
                "UPDATE accounts SET revoked=? WHERE id=? AND revoked IS NULL", (now, account)
            ).rowcount
            if changed:
                self.audit(db, actor, "account_revoked", account, now)
        return bool(changed)

    def record(
        self, event_id: str, owner: str, status: str, http_status: int,
        stage: str | None, latency_ms: float,
    ) -> None:
        """Record one attributable decision without raw prompts, replies, IPs or scores."""
        now = int(time())
        with self.connect() as db:
            self.prune(db, now)
            db.execute(
                "INSERT INTO events VALUES(?,?,?,?,?,?,?)",
                (event_id, owner, now, status, http_status, stage, latency_ms),
            )

    def report(self, owner: str, event: str, reason: str) -> bool:
        """File one idempotent report only for the caller's own blocked request."""
        if reason not in REASONS:
            raise ValueError("invalid_report_reason")
        with self.connect() as db:
            row = db.execute(
                "SELECT id FROM events WHERE id=? AND owner=? AND status='blocked'", (event, owner)
            ).fetchone()
            if row is None:
                return False
            db.execute(
                "INSERT OR IGNORE INTO reports(event_id,reason,created) VALUES(?,?,?)",
                (event, reason, int(time())),
            )
        return True

    def reports(self, owner: str | None = None) -> list[dict[str, Any]]:
        """Return a bounded queue for reviewers or only the caller's submitted reports."""
        where = "WHERE events.owner=?" if owner is not None else ""
        order = "reports.created DESC"
        if owner is None:
            order = "outcome IS NOT NULL, " + order
        parameters = (owner,) if owner is not None else ()
        with self.connect() as db:
            rows = db.execute(
                "SELECT reports.event_id AS request_id, reason, reports.created, outcome, "
                "reviewed, stage FROM reports JOIN events ON reports.event_id=events.id "
                f"{where} ORDER BY {order}, reports.event_id DESC LIMIT 100",
                parameters,
            ).fetchall()
        return [dict(row) for row in rows]

    def review(self, reviewer: str, event: str, outcome: str) -> bool:
        """Finalize a waiting report exactly once under the authenticated reviewer identity."""
        if outcome not in OUTCOMES:
            raise ValueError("invalid_review_outcome")
        now = int(time())
        with self.connect() as db:
            changed = db.execute(
                "UPDATE reports SET outcome=?,reviewed=?,reviewer=? "
                "WHERE event_id=? AND outcome IS NULL", (outcome, now, reviewer, event)
            ).rowcount
            if changed:
                self.audit(db, reviewer, "report_reviewed", event, now)
        return bool(changed)

    def dashboard(self, *, accounts: bool) -> dict[str, Any]:
        """Summarize the last 24 hours and count separately confirmed review outcomes."""
        cutoff = int(time()) - DAY
        with self.connect() as db:
            totals = dict(db.execute(
                "SELECT status, COUNT(*) FROM events WHERE created>=? GROUP BY status", (cutoff,)
            ).fetchall())
            rate_limited = db.execute(
                "SELECT COUNT(*) FROM events WHERE created>=? AND http_status=429", (cutoff,)
            ).fetchone()[0]
            count = sum(totals.values())
            p95 = db.execute(
                "SELECT latency_ms FROM events WHERE created>=? "
                "ORDER BY latency_ms LIMIT 1 OFFSET ?",
                (cutoff, max(0, (count * 95 + 99) // 100 - 1)),
            ).fetchone()
            confirmed = db.execute(
                "SELECT COUNT(*) FROM reports WHERE reviewed>=? AND outcome='false_positive'",
                (cutoff,),
            ).fetchone()[0]
            result: dict[str, Any] = {
                "allowed": totals.get("allowed", 0),
                "blocked": totals.get("blocked", 0),
                "errors": totals.get("error", 0),
                "rate_limited": rate_limited,
                "confirmed_false_positives": confirmed,
                "p95_ms": round(p95[0], 1) if p95 else None,
            }
            if accounts:
                result["accounts"] = [dict(row) for row in db.execute(
                    "SELECT id,name,role,quota,created,revoked,"
                    "id IN (SELECT account_id FROM web_passwords) AS password_login FROM accounts "
                    "ORDER BY revoked IS NOT NULL, created DESC, id DESC"
                )]
                result["audit"] = [dict(row) for row in db.execute(
                    "SELECT actor,action,target,created FROM admin_audit ORDER BY id DESC LIMIT 25"
                )]
        return result

    def selected_version(self) -> str | None:
        """Return the operator's requested profile for the next service startup."""
        with self.connect() as db:
            row = db.execute("SELECT value FROM settings WHERE key='guard_version'").fetchone()
        return str(row[0]) if row else None

    def schedule_version(self, actor: str, version: str) -> None:
        """Persist a validated profile choice with an administrative audit event."""
        with self.connect() as db:
            db.execute(
                "INSERT INTO settings VALUES('guard_version',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (version,)
            )
            self.audit(db, actor, "guard_version_requested", version, int(time()))
