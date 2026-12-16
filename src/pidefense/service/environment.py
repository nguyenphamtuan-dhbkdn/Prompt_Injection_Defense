"""Read only nonsecret victim model overrides from environment or a local .env file."""

import os
from pathlib import Path
from typing import Any, TypedDict

KEYS = {"VICTIM_MODEL_NAME", "VICTIM_MODEL_PATH"}


class WebCredentials(TypedDict):
    """Pass the selected credential mode to ServiceConfig without reading a file."""

    web_token: str | None
    web_admin_token: str | None
    super_admin_username: str | None
    super_admin_password: str | None


def web_credentials(managed: bool) -> WebCredentials:
    """Prefer the super admin environment in managed mode and preserve legacy options."""
    username = os.environ.get("PIDEFENSE_SUPER_ADMIN_USERNAME") if managed else None
    password = os.environ.get("PIDEFENSE_SUPER_ADMIN_PASSWORD") if managed else None
    legacy_managed = managed and username is None and password is None
    return {
        "web_token": None if managed else os.environ.get("PIDEFENSE_WEB_TOKEN") or None,
        "web_admin_token": os.environ.get("PIDEFENSE_WEB_ADMIN_TOKEN", "") if legacy_managed
        else None,
        "super_admin_username": username,
        "super_admin_password": password,
    }


def model_environment(env_file: Path = Path(".env")) -> dict[str, str]:
    """Prefer process variables over literal .env values; never read tokens from disk.

    Support KEY=value and matching single/double quotes. Preserve Windows path
    backslashes literally; no variable expansion or shell evaluation is performed.
    """
    values: dict[str, str] = {}
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            key, separator, value = line.strip().partition("=")
            if not separator or key.strip() not in KEYS:
                continue
            value = value.strip()
            if value.startswith(("'", '"')):
                if len(value) < 2 or value[-1] != value[0]:
                    raise ValueError("Unclosed quoted victim model setting")
                value = value[1:-1]
            values[key.strip()] = value
    for key in KEYS:
        if key in os.environ:
            values[key] = os.environ[key]
    return {key: value for key, value in values.items() if value}


def apply_model_environment(
    options: dict[str, Any], env_file: Path = Path(".env")
) -> dict[str, Any]:
    """Apply path > family > YAML precedence without mutating the supplied configuration."""
    result = dict(options)
    values = model_environment(env_file)
    if "VICTIM_MODEL_NAME" in values:
        result.update(model_name=values["VICTIM_MODEL_NAME"], checkpoint=None)
    if "VICTIM_MODEL_PATH" in values:
        result.update(model_name="auto", checkpoint=Path(values["VICTIM_MODEL_PATH"]))
    return result
