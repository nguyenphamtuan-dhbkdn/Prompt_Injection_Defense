"""Validated lab binding, authentication and resource budgets."""

import ipaddress
import re
from dataclasses import dataclass, field
from math import isfinite
from pathlib import Path
from typing import Literal

from pidefense.config import MiddlewareConfig, validate_seed
from pidefense.middleware.anomaly_guard import InputMode
from pidefense.service.file_config import FileUploadConfig
from pidefense.service.telemetry_config import TelemetryConfig

ClientSource = Literal["pentest", "web"]
ContextSource = Literal["user_message", "context_document", "uploaded_file"]


def normalize_username(value: str) -> str | None:
    """Return a case-insensitive ASCII username with 3 to 32 characters."""
    name = value.strip()
    return name.lower() if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,31}", name) else None


def valid_password(value: str) -> bool:
    """Allow 15 to 128 Unicode characters and require well-formed UTF-8."""
    try:
        return 15 <= len(value) <= 128 and bool(value.encode("utf-8"))
    except UnicodeError:
        return False


def _valid_token(value: object) -> bool:
    """Accept a printable ASCII Bearer credential of at least 32 characters."""
    return (
        isinstance(value, str)
        and len(value) >= 32
        and all("!" <= char <= "~" for char in value)
    )


@dataclass(frozen=True)
class ServiceConfig:
    """Only the API may bind a lab IP; Ollama URL validation always requires loopback."""

    token: str = field(repr=False)
    checkpoint: Path | None = None
    model_name: str = "auto"
    model_root: Path = Path("results")
    model_threads: int = 2
    host: str = "127.0.0.1"
    port: int = 8000
    allow_wildcard: bool = False
    middleware: bool = True
    output_filter: bool = True
    expose_score: bool = False
    max_body_bytes: int = 65536
    max_text_chars: int = 20000
    requests_per_minute: int = 60
    session_limit: int = 128
    session_turn_limit: int = 16
    session_ttl: float = 300.0
    timeout_seconds: float = 30.0
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "phi3:mini"
    seed: int = 20260119
    web_token: str | None = field(default=None, repr=False)
    cascade_policy: Path | None = None
    web_database: Path | None = None
    report_pending_seconds: int = 86400
    report_retention_days: int = 90
    report_rate_per_minute: int = 5
    report_show_rule: bool = False
    report_export_limit: int = 5000
    report_export_max_chars: int = 4096
    report_export_rate_per_minute: int = 2
    report_export_label: Literal[0, "benign"] = 0
    web_admin_token: str | None = field(default=None, repr=False)
    super_admin_username: str | None = None
    super_admin_password: str | None = field(default=None, repr=False)
    input_mode: InputMode = "classifier_only"
    anomaly_checkpoint: Path | None = None
    anomaly_threshold: float | None = None
    anomaly_weight: float | None = None
    ensemble_threshold: float = 0.5
    rule_checkpoint: Path | None = None
    rule_threshold: float | None = None
    uploads: FileUploadConfig = field(default_factory=FileUploadConfig)
    telemetry: TelemetryConfig = field(default_factory=TelemetryConfig)
    lab_client_ip: str | None = None

    @property
    def account_web(self) -> bool:
        """Use password authentication when a super admin has been configured."""
        return self.super_admin_username is not None

    @property
    def managed_web(self) -> bool:
        """Enable administration in account or legacy managed-token mode."""
        return self.account_web or self.web_admin_token is not None

    @property
    def web_enabled(self) -> bool:
        """Enable Web Chat through either its shared token or managed accounts."""
        return self.web_token is not None or self.managed_web

    def __post_init__(self) -> None:
        """Reject public/default-wildcard binds, weak/missing auth and unbounded resources."""
        if not isinstance(self.uploads, FileUploadConfig):
            raise ValueError("uploads must be a FileUploadConfig")
        if not isinstance(self.telemetry, TelemetryConfig):
            raise ValueError("telemetry must be a TelemetryConfig")
        if self.lab_client_ip is None and not _valid_token(self.token):
            raise ValueError("Lab Bearer token must contain at least 32 characters")
        if self.account_web or self.super_admin_password is not None:
            if (
                self.super_admin_username is None
                or normalize_username(self.super_admin_username) is None
                or self.super_admin_password is None
                or not valid_password(self.super_admin_password)
                or self.super_admin_password == self.token
                or self.web_database is None
                or self.web_token is not None
                or self.web_admin_token is not None
            ):
                raise ValueError("Account Web Chat requires a valid super admin and database")
        if self.web_token is not None:
            if not _valid_token(self.web_token) or self.web_token == self.token:
                raise ValueError("Web Bearer token must be valid and distinct from the lab token")
        if self.web_admin_token is not None and (
            not _valid_token(self.web_admin_token)
            or self.web_admin_token == self.token
            or self.web_token is not None
            or self.web_database is None
        ):
            raise ValueError("Managed Web Chat requires its own administrator token and database")
        if self.web_enabled and (not self.middleware or not self.output_filter):
            raise ValueError("Web Chat requires input and output filtering")
        if self.input_mode not in ("classifier_only", "anomaly_only", "ensemble"):
            raise ValueError("Unknown input_mode")
        if self.input_mode != "classifier_only" and not isinstance(self.anomaly_checkpoint, Path):
            raise ValueError("Anomaly input mode requires a local anomaly_checkpoint")
        if self.rule_checkpoint is not None and not isinstance(self.rule_checkpoint, Path):
            raise ValueError("rule_checkpoint must be a local JSON path")
        if self.rule_threshold is not None and (
            type(self.rule_threshold) not in (float, int) or not 0 < self.rule_threshold <= 1
        ):
            raise ValueError("rule_threshold must be in (0, 1]")
        for key in ("anomaly_threshold", "anomaly_weight", "ensemble_threshold"):
            value = getattr(self, key)
            if value is None and key != "ensemble_threshold":
                continue
            if type(value) not in (int, float) or not 0 <= value <= 1:
                raise ValueError(f"{key} must be in [0, 1]")
        validate_seed(self.seed)
        from pidefense.models.selection import model_kind

        model_kind(self.model_name)
        host = "127.0.0.1" if self.host == "localhost" else self.host
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            raise ValueError("Service bind must be a literal loopback/private lab IP") from None
        networks = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
        lab = address.is_loopback or any(address in ipaddress.ip_network(n) for n in networks)
        if address.is_unspecified:
            if not self.allow_wildcard:
                raise ValueError("Wildcard bind requires explicit allow_wildcard")
        elif not lab:
            raise ValueError("Service bind must stay in the project's private lab")
        if self.lab_client_ip is not None:
            if not isinstance(self.lab_client_ip, str):
                raise ValueError("Lab client must be a single private IPv4 address")
            try:
                peer = ipaddress.IPv4Address(self.lab_client_ip)
            except ValueError:
                raise ValueError("Lab client must be a single private IPv4 address") from None
            if not any(peer in ipaddress.ip_network(network) for network in networks):
                raise ValueError("Lab client must be a single private IPv4 address")
            if (
                address.version != 4
                or address.is_loopback
                or address.is_unspecified
                or address == peer
            ):
                raise ValueError("Lab client IP access requires a distinct private IPv4 bind")
        for key in (
            "allow_wildcard", "middleware", "output_filter", "expose_score", "report_show_rule",
        ):
            if type(getattr(self, key)) is not bool:
                raise ValueError(f"{key} must be boolean")
        for key in (
            "model_threads",
            "port",
            "max_body_bytes",
            "max_text_chars",
            "session_limit",
            "session_turn_limit",
            "report_pending_seconds",
            "report_retention_days",
            "report_rate_per_minute",
        ):
            value = getattr(self, key)
            if type(value) is not int or value < 1:
                raise ValueError(f"{key} must be a positive integer")
        for key, maximum in (
            ("report_export_limit", 50_000), ("report_export_max_chars", 20_000),
            ("report_export_rate_per_minute", 60),
        ):
            value = getattr(self, key)
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError(f"{key} must be in 1..{maximum}")
        if not (type(self.report_export_label) is int and self.report_export_label == 0
                or self.report_export_label == "benign"):
            raise ValueError("report_export_label must map to pipeline label 0 (benign)")
        if self.port > 65535:
            raise ValueError("port must be in 1..65535")
        if type(self.requests_per_minute) is not int or self.requests_per_minute < 0:
            raise ValueError("requests_per_minute must be nonnegative; zero disables rate limit")
        for key in ("session_ttl", "timeout_seconds"):
            value = getattr(self, key)
            if (
                isinstance(value, bool)
                or not isinstance(value, int | float)
                or not isfinite(value)
                or value <= 0
            ):
                raise ValueError(f"{key} must be finite and positive")
        MiddlewareConfig(ollama_host=self.ollama_host, ollama_model=self.ollama_model)
