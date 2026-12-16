"""Admin-only operational queries, bounded summaries and safe CSV export."""

import asyncio
import csv
import io
import json
import re
import sqlite3
from collections import Counter, deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from functools import partial
from hashlib import sha256
from importlib import import_module
from math import ceil, isfinite
from statistics import median
from threading import Lock
from time import monotonic
from typing import Any, Literal

from pidefense.service.config import ServiceConfig
from pidefense.service.json_journal import ExpiredCursor, LogKind, LogRow, Scan
from pidefense.service.telemetry import Telemetry, now_iso
from pidefense.service.web_auth import WebAuth
from pidefense.service.web_routes import Incoming, Reply, RuntimeApp, web_principal
from pidefense.service.web_store import WebStore

FIELDS = {
    "access": ("time", "request_id", "method", "path", "status", "latency_ms",
               "response_bytes", "username", "ip", "user_agent"),
    "error": ("time", "level", "logger", "message", "exception", "stack_trace",
              "request_id", "username"),
}
_LEVELS = {"WARNING", "ERROR", "CRITICAL"}
_METHODS = {"GET", "POST", "DELETE", "HEAD", "PUT", "PATCH", "OPTIONS", "OTHER"}
_VN = timezone(timedelta(hours=7))
_RANGE_DAYS = 31
_AGGREGATE_LIMIT = 50_000
_STREAMS: tuple[LogKind, ...] = ("access", "error", "guard")


def _timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("invalid_range")
    return parsed.astimezone(UTC)


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class Period:
    """An inclusive UTC start, exclusive UTC end and bucket granularity."""

    start: datetime
    end: datetime
    resolution: str

    @classmethod
    def parse(cls, query: Mapping[str, str]) -> "Period":
        """Validate a timezone-aware date range and limit chart point counts."""
        for key in ("start", "end"):
            if len(query.get(key, "")) > 40:
                raise ValueError("invalid_range")
        now = datetime.now(UTC)
        # A shared five-second boundary gives unparameterized clients a useful cache key.
        now = now.replace(microsecond=0, second=now.second // 5 * 5)
        end = _timestamp(query["end"]) if "end" in query else now + timedelta(seconds=5)
        start = _timestamp(query["start"]) if "start" in query else end - timedelta(days=7)
        resolution = query.get("resolution", "day")
        if (
            not timedelta(0) < end - start <= timedelta(days=_RANGE_DAYS)
            or resolution not in {"hour", "day"}
            or resolution == "hour" and end - start > timedelta(days=7)
            or start.year < 2000 or end.year > 2100
        ):
            raise ValueError("invalid_range")
        return cls(start, end, resolution)

    def includes(self, row: LogRow) -> bool:
        """Use the UTC ISO format emitted by this service for chronological comparisons."""
        stamp = row.get("time")
        if not isinstance(stamp, str) or len(stamp) > 40:
            return False
        try:
            return self.start <= _timestamp(stamp) < self.end
        except ValueError:
            return False

    def previous(self) -> "Period":
        """Use the preceding equal-length interval."""
        return Period(self.start - (self.end - self.start), self.start, self.resolution)

    def bucket(self, value: datetime) -> datetime:
        """Align buckets to the Vietnam civil calendar."""
        local = value.astimezone(_VN)
        hour = local.hour if self.resolution == "hour" else 0
        return local.replace(hour=hour, minute=0, second=0, microsecond=0)


def _text(row: LogRow, key: str) -> str:
    value = row.get(key)
    return str(value) if value is not None else ""


def _latency(row: LogRow) -> float | None:
    value = row.get("latency_ms")
    if isinstance(value, int | float) and isfinite(value) and value >= 0:
        return float(value)
    return None


def _p95(values: list[float]) -> float | None:
    """Use the nearest rank, ceil(0.95 × n), on nonnegative elapsed times."""
    return sorted(values)[ceil(0.95 * len(values)) - 1] if values else None


def _status(row: LogRow) -> int:
    value = row.get("status")
    return value if type(value) is int and 100 <= value <= 599 else 0


def _counts(values: Counter[str], limit: int = 10) -> list[dict[str, str | int]]:
    return [{"label": key, "count": count} for key, count in values.most_common(limit) if key]


def _mask(value: str) -> str:
    return value[:2] + "•••" + sha256(value.encode()).hexdigest()[:4]


@dataclass(frozen=True)
class Filters:
    """Validated filters shared by list, filter statistics, audit and CSV export."""

    period: Period
    values: dict[str, str]

    @classmethod
    def parse(cls, query: Mapping[str, str], kind: str) -> "Filters":
        """Bound all supplied strings and reject unsupported parameter names."""
        allowed = {"start", "end", "resolution", "limit", "cursor", "username", "request_id", "q"}
        specific = {"status", "method", "path", "ip"} if kind == "access" else {"level", "logger"}
        if set(query) - (allowed | specific):
            raise ValueError("invalid_filters")
        values = {key: query[key].strip() for key in allowed | specific
                  if key in query and key not in {"start", "end", "resolution", "limit", "cursor"}
                  and query[key].strip()}
        if any(len(value) > 128 for value in values.values()):
            raise ValueError("invalid_filters")
        if any(values.get(key) not in choices and key in values for key, choices in (
            ("status", {"1xx", "2xx", "3xx", "4xx", "5xx"}), ("method", _METHODS),
            ("level", _LEVELS),
        )):
            raise ValueError("invalid_filters")
        if "request_id" in values and re.fullmatch(
            r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", values["request_id"]
        ) is None:
            raise ValueError("invalid_filters")
        return cls(Period.parse(query), values)

    def matches(self, row: LogRow) -> bool:
        """Apply exact structured filters and case-insensitive substring searches."""
        if not self.period.includes(row):
            return False
        for key, value in self.values.items():
            if key == "q":
                if not any(value.casefold() in str(field).casefold() for field in row.values()
                           if field is not None):
                    return False
            elif key == "status":
                if not _status(row) or _status(row) // 100 != int(value[0]):
                    return False
            elif key in {"path", "logger", "username"}:
                if value.casefold() not in _text(row, key).casefold():
                    return False
            elif _text(row, key) != value:
                return False
        return True

    def audit(self) -> str:
        """Record filter types and fingerprints without retaining user-entered free text."""
        fields = {key: value if key in {"status", "method", "level"} else
                  f"sha256:{sha256(value.encode()).hexdigest()[:12]}"
                  for key, value in self.values.items()}
        record = {"start": _iso(self.period.start), "end": _iso(self.period.end), **fields}
        return json.dumps(record)


class AdminQueries:
    """Share a five-second bounded cache and gate expensive admin reads per worker."""

    def __init__(self, telemetry: Telemetry) -> None:
        """Keep independent read admission and aggregate cache locks."""
        self.telemetry = telemetry
        self.calls: deque[tuple[float, str]] = deque()
        self.admission = Lock()
        self.cache_lock = Lock()
        self.cache: dict[tuple[object, ...], tuple[float, dict[str, Any]]] = {}

    def admit(self, actor: str) -> bool:
        """Allow a bounded number of calls globally and per administrator per minute."""
        now = monotonic()
        limit = self.telemetry.config.calls_per_minute
        with self.admission:
            while self.calls and self.calls[0][0] <= now - 60:
                self.calls.popleft()
            actor_calls = sum(name == actor for _, name in self.calls)
            if len(self.calls) >= limit * 2 or actor_calls >= limit:
                return False
            self.calls.append((now, actor))
        return True

    def cached(
        self, key: tuple[object, ...], compute: Callable[[], dict[str, Any]]
    ) -> dict[str, Any]:
        """Coalesce concurrent refreshes and cap cache entries per worker."""
        with self.cache_lock:
            now = monotonic()
            self.cache = {k: value for k, value in self.cache.items() if value[0] > now}
            hit = self.cache.get(key)
            if hit:
                return hit[1]
            value = compute()
            if len(self.cache) >= 32:
                self.cache.pop(next(iter(self.cache)))
            self.cache[key] = (monotonic() + 5, value)
            return value

    def aggregate(
        self, kind: LogKind, match: Callable[[LogRow], bool]
    ) -> tuple[list[LogRow], str]:
        """Expose unavailable or partial streams independently of other cards."""
        try:
            scan = self.telemetry.journal.scan(kind, match, _AGGREGATE_LIMIT)
        except OSError:
            return [], "unavailable"
        return scan.rows, "partial" if scan.cursor else "ok" if scan.exists else "missing"

    def snapshot(self, period: Period) -> dict[str, Any]:
        """Summarize adjacent periods using the same retained operational records."""
        previous = period.previous()
        streams = {
            kind: self.aggregate(kind, lambda row: previous.includes(row) or period.includes(row))
            for kind in _STREAMS
        }
        current_rows = {str(kind): [r for r in rows if period.includes(r)]
                        for kind, (rows, _) in streams.items()}
        prior_rows = {str(kind): [r for r in rows if previous.includes(r)]
                      for kind, (rows, _) in streams.items()}
        states = {str(kind): state for kind, (_, state) in streams.items()}
        summary = _summary(current_rows, states)
        prior = _summary(prior_rows, states)
        # If the preceding period has no observations, the comparison baseline is unknown.
        for key, stream in METRIC_STREAM.items():
            if not prior_rows[stream] or states[stream] != "ok":
                prior[key] = None
        return {
            "states": states, "summary": summary, "previous": prior,
            "timeseries": _series(period, current_rows),
            "breakdown": _breakdown(current_rows, self.telemetry.config.mask_top_users),
            "period": {"start": _iso(period.start), "end": _iso(period.end),
                       "resolution": period.resolution},
        }

    def log_summary(self, kind: Literal["access", "error"], filters: Filters) -> dict[str, Any]:
        """Summarize matching rows within the same scan and memory bounds as dashboard stats."""
        rows, state = self.aggregate(kind, filters.matches)
        counters: Counter[str] = Counter()
        slow: dict[str, tuple[float, int]] = {}
        failures: Counter[str] = Counter()
        for row in rows:
            if kind == "access":
                code = _status(row)
                if code:
                    counters[str(code)] += 1
                path = _text(row, "path")
                latency = _latency(row)
                if path and latency is not None:
                    total, count = slow.get(path, (0.0, 0))
                    slow[path] = total + latency, count + 1
                if code >= 400:
                    failures[path] += 1
            elif _text(row, "level") in _LEVELS:
                counters[_text(row, "level")] += 1
        paths = sorted(slow, key=lambda path: slow[path][0] / slow[path][1], reverse=True)
        return {
            "state": state, "counts": _counts(counters),
            "slow_paths": [{"label": p, "latency_ms": round(slow[p][0] / slow[p][1], 2),
                            "count": slow[p][1]} for p in paths[:3]],
            "error_paths": _counts(failures, 3),
        }


METRIC_STREAM = {
    "requests": "access", "active_users": "access", "median_ms": "access", "p95_ms": "access",
    "blocked": "guard", "block_rate": "guard", "errors": "error",
}


def _summary(
    rows: dict[str, list[LogRow]], states: dict[str, str]
) -> dict[str, int | float | None]:
    access, guard, errors = rows["access"], rows["guard"], rows["error"]
    latency = [ms for r in access if (ms := _latency(r)) is not None]
    decisions = [r for r in guard if r.get("decision") in ("allowed", "blocked")]
    blocked = sum(r.get("decision") == "blocked" for r in decisions)
    values: dict[str, int | float | None] = {
        "requests": len(access), "blocked": blocked,
        "block_rate": blocked / len(decisions) if decisions else None,
        "active_users": len({name for r in access if (name := _text(r, "username"))}),
        "errors": sum(r.get("level") in ("ERROR", "CRITICAL") for r in errors),
        "median_ms": median(latency) if latency else None, "p95_ms": _p95(latency),
    }
    return {key: value if states[METRIC_STREAM[key]] in {"ok", "partial"} else None
            for key, value in values.items()}


def _series(period: Period, rows: dict[str, list[LogRow]]) -> list[dict[str, Any]]:
    step = timedelta(hours=1) if period.resolution == "hour" else timedelta(days=1)
    buckets: dict[datetime, dict[str, Any]] = {}
    bucket = period.bucket(period.start)
    while bucket < period.end:
        buckets[bucket] = {"time": _iso(bucket), "requests": 0, "allowed": 0, "blocked": 0,
                           "errors": 0, "warnings": 0, "latency": []}
        bucket += step
    for kind, records in rows.items():
        for row in records:
            data = buckets[period.bucket(_timestamp(_text(row, "time")))]
            if kind == "access":
                data["requests"] += 1
                ms = _latency(row)
                if ms is not None:
                    data["latency"].append(ms)
            elif kind == "error":
                data["warnings" if row.get("level") == "WARNING" else "errors"] += 1
            else:
                decision = _text(row, "decision")
                if decision in ("allowed", "blocked"):
                    data[decision] += 1
    result = []
    for data in buckets.values():
        latency = data.pop("latency")
        result.append({**data, "median_ms": median(latency) if latency else None,
                       "p95_ms": _p95(latency)})
    return result


def _breakdown(rows: dict[str, list[LogRow]], mask_users: bool) -> dict[str, Any]:
    blocked = [row for row in rows["guard"] if row.get("decision") == "blocked"]
    counts = Counter((_text(r, "detector") or "unknown", _text(r, "source") or "unknown")
                     for r in blocked)
    users = Counter(name for r in blocked if (name := _text(r, "username")))
    return {
        "detectors": [{"detector": detector, "source": source, "count": count}
                      for (detector, source), count in counts.most_common()],
        "sources": _counts(Counter(_text(r, "source") or "unknown" for r in blocked)),
        "statuses": _counts(Counter(str(s) for r in rows["access"] if (s := _status(r)))),
        "users": [{"label": _mask(name) if mask_users else name, "count": count}
                  for name, count in users.most_common(10)],
    }


def _public(scan: Scan, kind: str) -> list[LogRow]:
    return [{key: row.get(key) for key in FIELDS[kind]} for row in scan.rows]


def _csv(rows: list[LogRow], kind: str) -> str:
    """Neutralize spreadsheet formulas in exported string fields."""
    def cell(value: object) -> object:
        if isinstance(value, str) and (
            value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))
        ):
            return "'" + value
        return value

    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(FIELDS[kind])
    writer.writerows([cell(row[key]) for key in FIELDS[kind]] for row in rows)
    return "\ufeff" + output.getvalue()


def mount_admin_queries(
    app: RuntimeApp, config: ServiceConfig, store: WebStore, auth: WebAuth | None,
    telemetry: Telemetry, reply: Reply,
) -> None:
    """Expose strict admin-only statistics, logs, summary and export routes."""
    responses = import_module("starlette.responses")
    queries = AdminQueries(telemetry)
    slots = asyncio.Semaphore(2)

    def failure(code: str, status: int) -> RuntimeApp:
        return reply({"status": "error", "error": code}, status)

    async def handle(
        request: Incoming, *, kind: Literal["stats", "access", "error"], action: str
    ) -> RuntimeApp:
        try:
            actor = await web_principal(request, config, store, auth)
            if actor is None:
                return failure("unauthorized", 401)
            if actor.role != "admin":
                return failure("forbidden", 403)
            if slots.locked() or not queries.admit(actor.id):
                return failure("log_rate_limit", 429)
            async with slots:
                query = request.query_params
                if len(request.url.query) > 2048:
                    return failure("invalid_filters", 400)
                if kind == "stats":
                    period = Period.parse(query)
                    data = await asyncio.to_thread(
                        queries.cached, ("stats", period), partial(queries.snapshot, period)
                    )
                    return reply(data if action == "overview" else {
                        action: data[action], "states": data["states"], "period": data["period"],
                        **({"previous": data["previous"]} if action == "summary" else {}),
                    }, 200)
                return await asyncio.to_thread(
                    read_log, kind, action, query, actor.username or actor.id
                )
        except ExpiredCursor:
            return failure("cursor_expired", 409)
        except (ValueError, OverflowError):
            return failure("invalid_filters", 400)
        except (OSError, sqlite3.Error):
            return failure("logs_unavailable", 503)

    def read_log(
        kind: Literal["access", "error"], action: str, query: Mapping[str, str], actor: str
    ) -> RuntimeApp:
        filters = Filters.parse(query, kind)
        limit = int(query.get("limit", "50"))
        if not 1 <= limit <= 100:
            raise ValueError("invalid_limit")
        if not telemetry.write("audit", {
            "time": now_iso(), "actor": actor, "action": action, "log": kind,
            "filters": filters.audit(),
        }):
            return failure("audit_unavailable", 503)
        if action == "summary":
            key = ("logs", kind, filters.period, tuple(sorted(filters.values.items())))
            value = queries.cached(key, partial(queries.log_summary, kind, filters))
            return reply(value, 200)
        export = action == "export"
        scan = telemetry.journal.scan(
            kind, filters.matches, telemetry.config.export_limit if export else limit,
            "" if export else query.get("cursor", ""),
        )
        rows = _public(scan, kind)
        if export:
            return responses.Response(
                _csv(rows, kind), media_type="text/csv", headers={
                    "Cache-Control": "no-store",
                    "Content-Disposition": f'attachment; filename="pidefense-{kind}.csv"',
                    "X-Log-Truncated": str(bool(scan.cursor)).lower(),
                },
            )
        return reply({
            "rows": rows, "next_cursor": scan.cursor, "exists": scan.exists,
            "scan_limit": scan.scan_limit,
        }, 200)

    for action in ("overview", "summary", "timeseries", "breakdown"):
        app.add_route(
            f"/api/admin/stats/{action}", partial(handle, kind="stats", action=action),
            methods=["GET"],
        )
    for kind in ("access", "error"):
        for suffix, action in (("", "view"), ("/summary", "summary"), ("/export", "export")):
            app.add_route(
                f"/api/admin/logs/{kind}{suffix}", partial(handle, kind=kind, action=action),
                methods=["GET"],
            )
