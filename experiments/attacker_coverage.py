"""Derive M14 coverage evidence from the actual gate coverage database."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from extended_common import write_json

from pidefense.provenance import sha256, write_metadata


def run(milestone: str = "M14") -> Path:
    """Aggregate executed/statements for attacker only; fail below the coverage target."""
    raw = Path("results/logs") / f"{milestone}_coverage.json"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "coverage",
            "json",
            f"--data-file=results/logs/{milestone}.coverage",
            "-o",
            str(raw),
        ],
        check=True,
        capture_output=True,
    )
    coverage = json.loads(raw.read_text(encoding="utf-8"))
    modules = {
        name: value["summary"]
        for name, value in coverage["files"].items()
        if "attacker/" in name.replace("\\", "/")
    }
    statements = sum(row["num_statements"] for row in modules.values())
    covered = sum(row["covered_lines"] for row in modules.values())
    percent = covered / statements * 100 if statements else 0.0
    output = Path("results/tables") / f"{milestone.lower()}_attacker_coverage.json"
    record = {
        "method": "line coverage from required pytest gate",
        "modules": modules,
        "attacker_coverage_percent": percent,
        "total_coverage_percent": coverage["totals"]["percent_covered"],
        "live_Ollama": "chưa chạy",
        "two_process_HTTP": "chưa chạy",
        "two_VM": "chưa chạy",
        "quick_backend": "canned_ASGI_fixture_only",
    }
    write_json(output, record)
    write_metadata(
        output.with_suffix(".metadata.json"),
        {
            "config": {"milestone": milestone, "minimum_coverage": 80},
            "seed": None,
            "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "git_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], text=True)),
            "source_sha256": sha256(Path(__file__)),
            "coverage_input_sha256": sha256(raw),
        },
        [output],
    )
    if percent < 80 or coverage["totals"]["percent_covered"] < 80:
        raise RuntimeError("Required total/attacker coverage target not met")
    total = coverage["totals"]["percent_covered"]
    print(f"Coverage verified: attacker {percent:.2f}%, total {total:.2f}%")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--milestone", default="M14")
    run(parser.parse_args().milestone)
