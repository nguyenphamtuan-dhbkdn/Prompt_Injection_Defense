"""Validated lab binding, authentication and resource budgets."""

import ipaddress
from dataclasses import dataclass, field
from math import isfinite
from pathlib import Path

from pidefense.config import MiddlewareConfig, validate_seed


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

    def __post_init__(self) -> None:
        """Reject public/default-wildcard binds, weak/missing auth and unbounded resources."""
        if (
            not isinstance(self.token, str)
            or len(self.token) < 32
            or not self.token.isascii()
            or any(c.isspace() or not c.isprintable() for c in self.token)
        ):
            raise ValueError("Lab Bearer token must contain at least 32 characters")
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
        for key in ("allow_wildcard", "middleware", "output_filter", "expose_score"):
            if type(getattr(self, key)) is not bool:
                raise ValueError(f"{key} must be boolean")
        for key in (
            "model_threads",
            "port",
            "max_body_bytes",
            "max_text_chars",
            "session_limit",
            "session_turn_limit",
        ):
            value = getattr(self, key)
            if type(value) is not int or value < 1:
                raise ValueError(f"{key} must be a positive integer")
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
