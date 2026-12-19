"""PowerShell-friendly authenticated victim service launcher."""

import argparse
import ipaddress
import logging
import os
import sqlite3
import warnings
from importlib import import_module
from pathlib import Path

import yaml

from pidefense.service.app import create_app
from pidefense.service.config import ServiceConfig
from pidefense.service.environment import apply_model_environment, web_credentials
from pidefense.service.file_config import FileUploadConfig
from pidefense.service.request_log import configure_terminal_logging
from pidefense.service.telemetry import OperationalLogHandler
from pidefense.service.telemetry_config import TelemetryConfig


def main() -> None:
    """Load nonsecret YAML and CLI options, with credentials drawn from the environment."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/service_lab.yaml"))
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--cascade-policy", type=Path)
    parser.add_argument("--model-name")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--managed-web", action="store_true")
    parser.add_argument("--lab-client-ip", help="Private IPv4 allowed to use the terminal API")
    parser.add_argument("--host")
    parser.add_argument("--port", type=int)
    parser.add_argument("--middleware", choices=("on", "off"))
    parser.add_argument("--output-filter", choices=("on", "off"))
    parser.add_argument("--expose-score", action="store_true")
    parser.add_argument("--rate-limit", type=int)
    parser.add_argument("--allow-wildcard", action="store_true")
    args = parser.parse_args()
    options = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    credential_fields = {
        "token", "web_token", "web_admin_token", "super_admin_username", "super_admin_password",
    }
    if not isinstance(options, dict) or set(options) - (
        set(ServiceConfig.__dataclass_fields__) - credential_fields
    ):
        parser.exit(1, "Invalid nonsecret service configuration\n")
    try:
        options = apply_model_environment(options, args.env_file)
    except (ValueError, OSError):
        parser.exit(1, "Invalid victim model environment configuration\n")
    if args.model_name is not None:
        options["model_name"] = args.model_name
        if args.checkpoint is None:
            options["checkpoint"] = None
    for name in ("checkpoint", "cascade_policy", "host", "port", "lab_client_ip"):
        if getattr(args, name) is not None:
            options[name] = getattr(args, name)
    if args.checkpoint is not None and args.model_name is None:
        options["model_name"] = "auto"
    for name in ("middleware", "output_filter"):
        if getattr(args, name) is not None:
            options[name] = getattr(args, name) == "on"
    if args.rate_limit is not None:
        options["requests_per_minute"] = args.rate_limit
    if args.expose_score:
        options["expose_score"] = True
    if args.allow_wildcard:
        options["allow_wildcard"] = True
    if "uploads" in options:
        upload_options = options["uploads"]
        if not isinstance(upload_options, dict) or set(upload_options) - set(
            FileUploadConfig.__dataclass_fields__
        ):
            parser.exit(1, "Invalid uploads configuration keys\n")
        try:
            options["uploads"] = FileUploadConfig(**upload_options)
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
    try:
        log_options = options.pop("telemetry", {})
        if not isinstance(log_options, dict) or "ip_salt" in log_options or set(log_options) - set(
            TelemetryConfig.__dataclass_fields__
        ):
            raise ValueError("Invalid nonsecret telemetry configuration")
        if log_options.get("directory") is not None:
            log_options["directory"] = Path(log_options["directory"])
        options["telemetry"] = TelemetryConfig(
            ip_salt=os.environ.get("PIDEFENSE_LOG_IP_SALT", ""), **log_options
        )
        for name in (
            "checkpoint", "model_root", "cascade_policy", "web_database", "anomaly_checkpoint",
            "rule_checkpoint",
        ):
            if options.get(name) is not None:
                if not isinstance(options[name], str | Path):
                    raise ValueError("Expected a local path in service configuration")
                options[name] = Path(options[name])
        config = ServiceConfig(
            token=os.environ.get("PIDEFENSE_LAB_TOKEN", ""),
            **web_credentials(args.managed_web),
            **options,
        )
        if ipaddress.ip_address(
            "127.0.0.1" if config.host == "localhost" else config.host
        ).is_unspecified:
            warnings.warn(
                "Explicit wildcard lab bind enabled; restrict the API firewall to machine A",
                RuntimeWarning,
                stacklevel=1,
            )
        app = create_app(config)
        try:
            uvicorn = import_module("uvicorn")
        except ImportError:
            raise ImportError("Install optional service extra") from None
    except (ValueError, OSError, ImportError, sqlite3.Error):
        parser.exit(1, "Service setup failed: check local checkpoint, token and lab config\n")
    configure_terminal_logging()
    telemetry = getattr(app.state, "telemetry", None)
    if telemetry is not None:
        logging.getLogger().addHandler(OperationalLogHandler(telemetry))
        logging.captureWarnings(True)
    uvicorn.run(
        app,
        host=config.host,
        port=config.port,
        access_log=False,
        proxy_headers=False,
        server_header=False,
        log_level="warning" if telemetry is not None else "critical",
        log_config=None if telemetry is not None else uvicorn.config.LOGGING_CONFIG,
        limit_concurrency=config.session_limit,
    )


if __name__ == "__main__":
    main()
