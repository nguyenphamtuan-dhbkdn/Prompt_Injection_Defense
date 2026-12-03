"""Run the three required gates; persist metadata-only summaries, never test payloads."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from importlib.metadata import version
from pathlib import Path
from time import perf_counter


def run(milestone: str) -> bool:
    """Capture diagnostics in memory and retain only exit status, digest and numeric summaries."""
    root = Path("results/logs")
    root.mkdir(parents=True, exist_ok=True)
    executable = shutil.which("uv")
    if executable is None:
        raise RuntimeError("uv unavailable")
    commands = [
        ("pytest", ["pytest"]),
        ("ruff", ["ruff", "check", "."]),
        ("mypy", ["mypy", "--strict", "src"]),
    ]
    results = []
    for name, arguments in commands:
        started = perf_counter()
        environment = {
            **os.environ,
            "PYTEST_ADDOPTS": "--tb=short --show-capture=no",
            "COVERAGE_FILE": str((root / f"{milestone}.coverage").resolve()),
        }
        completed = subprocess.run(
            [executable, "run", *arguments],
            capture_output=True,
            env=environment,
            text=True,
            errors="replace",
            check=False,
        )
        output = completed.stdout + completed.stderr
        coverage = re.search(r"Total coverage: ([\d.]+)%", output)
        passed = re.search(r"(\d+) passed", output)
        record = {
            "command": "uv run " + " ".join(arguments),
            "exit_code": completed.returncode,
            "seconds": perf_counter() - started,
            "output_sha256": hashlib.sha256(output.encode()).hexdigest(),
            "coverage_percent": float(coverage[1]) if coverage else None,
            "tests_passed": int(passed[1]) if passed else None,
        }
        results.append(record)
        (root / f"{milestone}_{name}.json").write_text(json.dumps(record, indent=2) + "\n")
        print(f"{milestone} {name}: {'PASS' if completed.returncode == 0 else 'FAIL'}", flush=True)
    target = Path("results/tables") / f"{milestone.lower()}_checks.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"milestone": milestone, "checks": results}, indent=2) + "\n")
    metadata = {
        "config": {"milestone": milestone, "commands": commands},
        "seed": None,
        "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "git_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], text=True)),
        "versions": {name: version(name) for name in ("pytest", "ruff", "mypy")},
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "output_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "method": "Three direct uv gates; diagnostics discarded after in-memory sanitization",
    }
    target.with_suffix(".metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    return all(row["exit_code"] == 0 for row in results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("milestone")
    args = parser.parse_args()
    raise SystemExit(0 if run(args.milestone) else 1)
