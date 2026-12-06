"""Check Git-visible handover files for weights, live transcripts and literal secret values."""

import json
import os
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from b5_review import digest, save


def main() -> None:
    """Inspect keys and paths only; never print suspected secret values or file content."""
    untracked = subprocess.check_output(
        ["git", "ls-files", "--others", "--exclude-standard"], text=True
    ).splitlines()
    changed = subprocess.check_output(["git", "diff", "--name-only"], text=True).splitlines()
    staged = subprocess.check_output(
        ["git", "diff", "--cached", "--name-only"], text=True
    ).splitlines()
    paths = list(dict.fromkeys(untracked + changed + staged))
    forbidden: list[str] = []
    secret_keys: set[str] = set()
    literal_tokens: list[str] = []
    token = os.environ.get("PIDEFENSE_LAB_TOKEN", "")

    def walk(value: object, name: str) -> None:
        """Flag nonempty secret fields without recording their values or hashes."""
        if isinstance(value, dict):
            for key, item in value.items():
                if (
                    re.fullmatch(r"token|secret|password|api_key", key, re.I)
                    and isinstance(item, str)
                    and item
                ):
                    secret_keys.add(name)
                walk(item, name)
        elif isinstance(value, list):
            for item in value:
                walk(item, name)

    for name in paths:
        path = Path(name)
        if not path.is_file():
            continue
        if (
            path.suffix in (".pt", ".joblib", ".safetensors", ".pem", ".key")
            or "trials_cpufull" in name
        ):
            forbidden.append(name)
        if path.suffix in (".json", ".yaml", ".yml", ".ps1", ".py", ".md", ".toml"):
            content = path.read_text(encoding="utf-8-sig", errors="replace")
            if len(token) >= 32 and token in content:
                literal_tokens.append(name)
            if path.suffix == ".json":
                walk(json.loads(content), name)
    tracked = subprocess.check_output(["git", "ls-files"], text=True).splitlines()
    result = {
        "generated_utc": datetime.now(UTC).isoformat(),
        "seed": None,
        "method": "Git paths + active-token/JSON secret-key scan; bounded hygiene check",
        "source_sha256": digest(Path(__file__)),
        "checked_status_files": len(paths),
        "forbidden_status_paths": forbidden,
        "literal_env_token_paths": literal_tokens,
        "secret_value_json_paths": sorted(secret_keys),
        "tracked_live_or_weights": [
            n
            for n in tracked
            if "trials_cpufull" in n or n.endswith((".pt", ".joblib", ".safetensors"))
        ],
        "lockfile_diff": subprocess.run(
            ["git", "diff", "--quiet", "HEAD", "--", "pyproject.toml", "uv.lock"]
        ).returncode,
    }
    result["pass"] = not any(
        result[k]
        for k in (
            "forbidden_status_paths",
            "literal_env_token_paths",
            "secret_value_json_paths",
            "tracked_live_or_weights",
            "lockfile_diff",
        )
    )
    save(Path("results/tables/handover_security_audit.json"), result)
    print(json.dumps(result))
    raise SystemExit(0 if result["pass"] else 1)


if __name__ == "__main__":
    main()
