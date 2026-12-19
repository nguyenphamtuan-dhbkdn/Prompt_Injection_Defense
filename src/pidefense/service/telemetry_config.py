"""Configuration and conservative field sanitization for operational telemetry."""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

IPMode = Literal["mask", "hash", "full"]

EMAIL_PATTERN = r"[\w.+-]+@[\w.-]+\.[a-z]{2,}"
PHONE_PATTERN = r"(?<!\w)\+?\d(?:[ ().-]*\d){7,14}(?!\w)"
TOKEN_PATTERN = r"\bbearer\s+\S+|\b(?:sk|pk|ghp|github_pat|xox[baprs])[-_][\w-]{8,}"
_SENSITIVE = re.compile(
    r"(?i)\b(?:authorization|set-cookie|cookie|password|passwd|secret|token|"
    r"api[-_ ]?key|user_message|context_document|file_content|response)\s*[:=].*"
    rf"|{TOKEN_PATTERN}|{EMAIL_PATTERN}|{PHONE_PATTERN}"
)
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]")


def redact(value: str, secrets: tuple[str, ...] = (), limit: int = 256) -> str:
    """Strip control characters and redact common credentials and personal identifiers."""
    for secret in secrets:
        if secret:
            value = value.replace(secret, "[đã che]")
    return _SENSITIVE.sub("[đã che]", _CONTROL.sub(" ", value))[:limit]


@dataclass(frozen=True)
class TelemetryConfig:
    """Set independent per-stream storage bounds and IP handling."""

    directory: Path | None = None
    max_file_bytes: int = 2_097_152
    backups: int = 7
    retention_days: int = 30
    scan_bytes: int = 8_388_608
    export_limit: int = 10_000
    calls_per_minute: int = 120
    ip_mode: IPMode = "mask"
    ip_salt: str = field(default="", repr=False)
    mask_top_users: bool = True

    def __post_init__(self) -> None:
        """Reject unbounded settings and require an explicit secret for IP hashing."""
        if self.directory is not None and not isinstance(self.directory, Path):
            raise ValueError("telemetry.directory must be a local path")
        for key, lower, upper in (
            ("max_file_bytes", 1024, 67_108_864),
            ("backups", 0, 64),
            ("retention_days", 1, 365),
            ("scan_bytes", 16_384, 67_108_864),
            ("export_limit", 1, 50_000),
            ("calls_per_minute", 1, 600),
        ):
            value = getattr(self, key)
            if type(value) is not int or not lower <= value <= upper:
                raise ValueError(f"telemetry.{key} must be in {lower}..{upper}")
        if self.ip_mode not in ("mask", "hash", "full"):
            raise ValueError("telemetry.ip_mode must be mask, hash or full")
        if not isinstance(self.ip_salt, str) or self.ip_mode == "hash" and len(self.ip_salt) < 16:
            raise ValueError("PIDEFENSE_LOG_IP_SALT must have at least 16 characters in hash mode")
        if type(self.mask_top_users) is not bool:
            raise ValueError("telemetry.mask_top_users must be boolean")
