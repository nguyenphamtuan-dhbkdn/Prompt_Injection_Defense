"""Read only nonsecret victim model overrides from environment or a local .env file."""

import os
from pathlib import Path
from typing import Any

KEYS = {"VICTIM_MODEL_NAME", "VICTIM_MODEL_PATH"}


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
