"""Run native Windows B7 gates and retain measured exit codes and sanitized summaries."""

import json
import re
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from b5_review import digest, save


def main() -> None:
    """Run every required command sequentially, preserving failure without inventing success."""
    commands = [
        ["uv", "run", "python", "experiments/check_progress.py"],
        *[
            ["uv", "run", "python", "experiments/check_progress.py", "--require", step]
            for step in ("B1", "B2", "B3")
        ],
        ["uv", "run", "ruff", "check", "."],
        ["uv", "run", "mypy", "--strict", "src"],
        ["uv", "run", "pytest", "--tb=no"],
        ["uv", "run", "python", "experiments/report.py", "--cpufull"],
    ]
    root = Path("results/b7")
    root.mkdir(parents=True, exist_ok=True)
    result: dict[str, object] = {
        "started_utc": datetime.now(UTC).isoformat(),
        "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "seed": None,
        "method": "actual sequential command exit codes; no live attack run",
    }
    checks: list[dict[str, object]] = []
    for index, command in enumerate(commands):
        started = time.perf_counter()
        completed = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        log = root / f"gate_{index}.log"
        output = completed.stdout + completed.stderr
        log.write_text(output, encoding="utf-8")
        record = {
            "command": " ".join(command),
            "exit_code": completed.returncode,
            "elapsed_seconds": time.perf_counter() - started,
            "log": log.as_posix(),
            "sha256": digest(log),
        }
        checks.append(record)
        if "pytest" in command:
            summary = re.findall(r"\d+ passed[^\r\n]*", output)
            coverage = re.findall(r"Total coverage: [0-9.]+%", output)
            result["pytest_summary"] = summary[-1].rstrip(" =") if summary else "not found"
            result["coverage"] = coverage[-1] if coverage else "not found"
        result["checks"] = checks
        result["status"] = "running"
        save(Path("results/tables/b7_checks.json"), result)
        print(json.dumps(record), flush=True)
    result["status"] = "pass" if all(c["exit_code"] == 0 for c in checks) else "fail"
    result["ended_utc"] = datetime.now(UTC).isoformat()
    save(Path("results/tables/b7_checks.json"), result)
    raise SystemExit(0 if result["status"] == "pass" else 1)


if __name__ == "__main__":
    main()
