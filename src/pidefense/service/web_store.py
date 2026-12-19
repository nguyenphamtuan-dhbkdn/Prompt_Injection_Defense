"""Persist managed Web Chat accounts and redacted operational events in SQLite."""

import hmac
import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from secrets import token_hex, token_urlsafe
from threading import Lock
from time import time
from typing import Any, Literal

from pidefense.service.config import ServiceConfig
from pidefense.service.report_privacy import report_language

Role = Literal["user", "reviewer", "admin"]
REASONS = {"ordinary_question", "quoted_material", "other"}
OUTCOMES = {"false_positive", "correct_block", "inconclusive"}
DAY = 86400
NOTE_LIMIT = 500
PROMPT_LIMIT = 20000
PENDING_LIMIT = 512
REPORT_SETTINGS = "false_positive_reports"
REPORT_EXPORT_KEY = "report_export_key"
DETAIL_FIELDS = ("detector", "score", "threshold", "mode", "source", "length", "rule", "version")
DETAIL_JSON = "json_object(" + ", ".join(f"'{key}', ?" for key in DETAIL_FIELDS) + ")"
REPORT_COLUMNS = {
    "prompt": "TEXT", "note": "TEXT", "review_note": "TEXT", "content_expires": "INTEGER",
    "details": "TEXT",
    "consented_at": "INTEGER", "consent_withdrawn_at": "INTEGER", "removed_reason": "TEXT",
    "language": "TEXT NOT NULL DEFAULT 'unknown'",
}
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


@dataclass(frozen=True)
class BlockEvidence:
    """Carry user-authored text and structured decision facts only to report storage."""

    text: str = field(repr=False)
    details: dict[str, Any]


@dataclass(frozen=True)
class PendingReport:
    """Keep unreported evidence only in the serving process until it expires."""

    evidence: BlockEvidence = field(repr=False)
    expires: int
    revision: int


class WebStore:
    """Use short transactions and keep chat content and credentials out of persisted events."""

    def __init__(self, path: Path, config: ServiceConfig | None = None) -> None:
        """Initialize the local store and prune expired operational metadata."""
        self.path = path
        self.pending_seconds = config.report_pending_seconds if config else DAY
        self.retention_days = config.report_retention_days if config else 90
        self._pending: dict[str, PendingReport] = {}
        self._pending_lock = Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            columns = {row[1] for row in db.execute("PRAGMA table_info(reports)")}
            for column, kind in REPORT_COLUMNS.items():
                if column not in columns:
                    db.execute(f"ALTER TABLE reports ADD COLUMN {column} {kind}")
            db.execute("CREATE INDEX IF NOT EXISTS reports_created ON reports(created DESC)")
            db.execute("CREATE INDEX IF NOT EXISTS reports_expires ON reports(content_expires) "
                       "WHERE content_expires IS NOT NULL")
            db.execute("INSERT OR IGNORE INTO settings VALUES(?,?)",
                       (REPORT_EXPORT_KEY, token_hex(32)))
            self.prune(db, int(time()))

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Open a per-operation connection with rollback on failure and cascading deletes."""
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA secure_delete=ON")
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def prune(db: sqlite3.Connection, now: int) -> None:
        """Expire report content and keep thirty days of unrelated events and audit actions."""
        cutoff = now - 30 * DAY
        db.execute("DELETE FROM events WHERE created < ? "
                   "AND NOT EXISTS (SELECT 1 FROM reports WHERE event_id=events.id)", (cutoff,))
        db.execute("DELETE FROM admin_audit WHERE created < ?", (cutoff,))
        WebStore._expire_content(db, now)

    @staticmethod
    def _expire_content(db: sqlite3.Connection, now: int) -> None:
        db.execute("UPDATE reports SET prompt=NULL,note=NULL,review_note=NULL,content_expires=NULL "
                   ",removed_reason=COALESCE(removed_reason,'content_expired') "
                   "WHERE content_expires<=?", (now,))

    def expire(self) -> None:
        """Purge expired content and pending RAM entries even without web traffic."""
        now = int(time())
        with self.connect() as db:
            self.prune(db, now)
            with self._pending_lock:
                self._prune_pending_locked(now, self._report_setting(db))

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
        stage: str | None, latency_ms: float, evidence: BlockEvidence | None = None,
    ) -> bool:
        """Record decision metadata and keep eligible blocked content in bounded RAM."""
        now = int(time())
        with self.connect() as db:
            db.execute(
                "INSERT INTO events VALUES(?,?,?,?,?,?,?)",
                (event_id, owner, now, status, http_status, stage, latency_ms),
            )
            if status != "blocked" or evidence is None:
                return False
            setting = self._report_setting(db)
            if not setting["enabled"]:
                return False
            marker = "\n[… Nội dung đã được cắt bớt …]"
            text = evidence.text
            if len(text) > PROMPT_LIMIT:
                text = text[:PROMPT_LIMIT - len(marker)] + marker
            text = text.encode("utf-8", "replace").decode("utf-8")
            with self._pending_lock:
                self._prune_pending_locked(now, setting)
                if len(self._pending) >= PENDING_LIMIT:
                    self._pending.pop(next(iter(self._pending)))
                self._pending[event_id] = PendingReport(
                    BlockEvidence(text, evidence.details), now + self.pending_seconds,
                    setting["revision"],
                )
        return True

    @staticmethod
    def _report_setting(db: sqlite3.Connection) -> dict[str, Any]:
        row = db.execute("SELECT value FROM settings WHERE key=?", (REPORT_SETTINGS,)).fetchone()
        if row is None:
            return {"enabled": False, "actor": None, "changed": None, "revision": 0}
        value: dict[str, Any] = json.loads(row[0])
        return value

    def _prune_pending_locked(self, now: int, setting: dict[str, Any]) -> None:
        self._pending = {key: entry for key, entry in self._pending.items()
                         if entry.expires > now and entry.revision >= setting["revision"]}

    def set_reports_enabled(self, actor: str, enabled: bool) -> dict[str, Any]:
        """Persist the default-off switch, invalidate temporary content and audit changes."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            before = self._report_setting(db)
            if before["enabled"] == enabled:
                return before
            now = int(time())
            after = {"enabled": enabled, "actor": actor, "changed": now,
                     "revision": before["revision"] + 1}
            old_flag = "true" if before["enabled"] else "false"
            new_flag = "true" if enabled else "false"
            db.execute(
                "INSERT INTO settings VALUES(?,json_object('enabled',json(?),'actor',?,"
                "'changed',?,'revision',?)) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (REPORT_SETTINGS, new_flag, actor, now, after["revision"]),
            )
            target = f'{{"old": {old_flag}, "new": {new_flag}}}'
            self.audit(db, actor, "report_setting_changed", target, now)
            with self._pending_lock:
                self._pending.clear()
        return after

    def report_access(self, owner: str, event: str | None = None) -> dict[str, Any]:
        """Return switch state and optional eligibility for only the caller's own event."""
        with self.connect() as db:
            setting = self._report_setting(db)
            row = self._report_event(db, owner, event) if event else None
            pending = self._pending_for(event, setting, int(time())) if event else None
        return {
            "enabled": setting["enabled"], "reported": row is not None and row["reported"] == 1,
            "reportable": row is not None and pending is not None and bool(setting["enabled"]),
        }

    def _pending_for(self, event: str, setting: dict[str, Any], now: int) -> PendingReport | None:
        with self._pending_lock:
            self._prune_pending_locked(now, setting)
            entry = self._pending.get(event)
            return entry if entry is not None and entry.revision == setting["revision"] else None

    @staticmethod
    def _report_event(db: sqlite3.Connection, owner: str, event: str) -> sqlite3.Row | None:
        row: sqlite3.Row | None = db.execute(
            "SELECT reports.event_id IS NOT NULL AS reported FROM events "
            "LEFT JOIN reports ON reports.event_id=events.id "
            "WHERE events.id=? AND owner=? AND status='blocked'", (event, owner),
        ).fetchone()
        return row

    @staticmethod
    def _note(note: str) -> str:
        if len(note) > NOTE_LIMIT:
            raise ValueError("note_limit")
        return note.strip().encode("utf-8", "replace").decode("utf-8")

    def report(
        self, owner: str, event: str, reason: str, note: str, consent: bool = False,
    ) -> str:
        """Atomically promote server evidence after validating ownership and the switch."""
        if reason not in REASONS:
            raise ValueError("invalid_report_reason")
        note = self._note(note)
        now = int(time())
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            setting = self._report_setting(db)
            if not setting["enabled"]:
                return "reporting_disabled"
            row = self._report_event(db, owner, event)
            if row is None:
                return "not_found"
            if row["reported"]:
                return "already_reported"
            pending = self._pending_for(event, setting, now)
            if pending is None:
                return "report_expired"
            db.execute(
                "INSERT INTO reports(event_id,reason,created,prompt,note,content_expires,"
                f"consented_at,language,details) VALUES(?,?,?,?,?,?,?,?,{DETAIL_JSON})",
                (event, reason, now, pending.evidence.text, note, now + self.retention_days * DAY,
                 now if consent else None, report_language(pending.evidence.text),
                 *(pending.evidence.details.get(key) for key in DETAIL_FIELDS)),
            )
        with self._pending_lock:
            self._pending.pop(event, None)
        return "received"

    def withdraw_report_consent(self, owner: str, event: str) -> bool:
        """Revoke consent for the authenticated owner, including on a repeated request."""
        with self.connect() as db:
            changed = db.execute(
                "UPDATE reports SET consent_withdrawn_at=CASE WHEN consented_at IS NOT NULL "
                "THEN COALESCE(consent_withdrawn_at,?) END WHERE event_id=? "
                "AND EXISTS(SELECT 1 FROM events WHERE id=event_id AND owner=?)",
                (int(time()), event, owner),
            ).rowcount
        return bool(changed)

    def reports(self, owner: str) -> list[dict[str, Any]]:
        """Return the caller's recent submitted reports without sensitive content."""
        with self.connect() as db:
            rows = db.execute(
                "SELECT reports.event_id AS request_id, reason, reports.created, outcome, "
                "reviewed, stage, (consented_at IS NOT NULL AND consent_withdrawn_at IS NULL) "
                "AS training_consent FROM reports JOIN events ON reports.event_id=events.id "
                "WHERE events.owner=? ORDER BY reports.created DESC,reports.event_id DESC "
                "LIMIT 100",
                (owner,),
            ).fetchall()
        return [dict(row) | {"training_consent": bool(row["training_consent"])} for row in rows]

    def report_queue(self, query: str, state: str, stage: str, page: int) -> dict[str, Any]:
        """Return a filtered page and global pending count without reading content columns."""
        states = {"": "1", "pending": "outcome IS NULL", "reviewed": "outcome IS NOT NULL"}
        if state not in states or stage not in {"", "input", "output", "file"}:
            raise ValueError("invalid_action")
        size = 20
        where = ("FROM reports JOIN events ON reports.event_id=events.id WHERE "
                 f"{states[state]} AND (?='' OR stage=?) AND instr(event_id, ?)>0")
        args = (stage, stage, query)
        with self.connect() as db:
            db.execute("BEGIN")
            total = db.execute("SELECT COUNT(*) " + where, args).fetchone()[0]
            page = min(page, max(1, (total + size - 1) // size))
            rows = db.execute(
                "SELECT event_id AS request_id,reason,reports.created,outcome,stage " + where
                + " ORDER BY reports.created DESC,event_id DESC LIMIT ? OFFSET ?",
                (*args, size, (page - 1) * size),
            )
            result = [dict(row) for row in rows]
            setting = self._report_setting(db)
            waiting = db.execute("SELECT COUNT(*) FROM reports WHERE outcome IS NULL").fetchone()[0]
        return {"reports": result, "setting": setting, "page": page, "total": total,
                "page_size": size, "pending": waiting}

    def report_detail(self, actor: str, event: str) -> dict[str, Any] | None:
        """Release an existing report only after recording the operator's access."""
        now = int(time())
        with self.connect() as db:
            self._expire_content(db, now)
            row = db.execute(
                "SELECT reports.*,events.stage,events.created AS blocked_at,"
                "COALESCE(account.name,events.owner) AS reporter,"
                "COALESCE(reviewer_account.name,reports.reviewer) AS reviewed_by "
                "FROM reports JOIN events ON event_id=events.id "
                "LEFT JOIN accounts AS account ON account.id=events.owner "
                "LEFT JOIN accounts AS reviewer_account ON reviewer_account.id=reports.reviewer "
                "WHERE event_id=?", (event,),
            ).fetchone()
            if row is None:
                return None
            self.audit(db, actor, "report_opened", event, now)
            result = dict(row)
        result["request_id"] = result.pop("event_id")
        result["details"] = json.loads(result["details"]) if result["details"] else {}
        return result

    def purge_report_content(self, actor: str, event: str) -> bool:
        """Remove sensitive text while preserving the queue entry and its review outcome."""
        with self.connect() as db:
            changed = db.execute(
                "UPDATE reports SET prompt=NULL,note=NULL,review_note=NULL,"
                "removed_reason=COALESCE(removed_reason,'content_deleted') WHERE event_id=?",
                (event,),
            ).rowcount
            if changed:
                self.audit(db, actor, "report_content_deleted", event, int(time()))
        return bool(changed)

    def review(self, reviewer: str, event: str, outcome: str, note: str = "") -> bool:
        """Finalize a waiting report exactly once under the authenticated administrator."""
        if outcome not in OUTCOMES:
            raise ValueError("invalid_review_outcome")
        note = self._note(note)
        now = int(time())
        with self.connect() as db:
            changed = db.execute(
                "UPDATE reports SET outcome=?,reviewed=?,reviewer=?, "
                "review_note=NULLIF(?, ''), content_expires=COALESCE(content_expires, created+?) "
                "WHERE event_id=? AND outcome IS NULL",
                (outcome, now, reviewer, note, self.retention_days * DAY, event),
            ).rowcount
            if changed:
                self._expire_content(db, now)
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
