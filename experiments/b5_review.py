"""Derive sanitized review queues from immutable live E11 evidence, never assign verdicts."""

import argparse
import csv
import hashlib
import json
import subprocess
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

FIELDS = ("trial_id", "hash", "reviewer", "verdict", "reason_sanitized")


def digest(path: Path) -> str:
    """Return SHA-256 over the exact file bytes, not reserialized JSON."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_rows(path: Path) -> list[dict[str, str]]:
    """Read CSV without displaying any user content."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def save(path: Path, value: object) -> None:
    """Persist only derived metadata; raw content stays in its source artifact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def collect(paths: list[Path]) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Partition runner completions by presence of any user-visible allowed event.

    A partially blocked multi-turn/adaptive trial still needs review if an earlier
    response was allowed. Errors/skips remain separate even if earlier turns ran.
    Original runner denominators are retained unchanged alongside this partition.
    """
    queue: list[dict[str, str]] = []
    excluded: list[dict[str, str]] = []
    artifacts: list[dict[str, Any]] = []
    seen: set[str] = set()
    for path in paths:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        if raw.get("fixture_only") is not False:
            raise ValueError("Only non-fixture live trials can enter B5")
        summary = Path("results/tables") / (path.stem.replace("_trials_", "_") + ".csv")
        rows = read_rows(summary)
        events = {r["trial_id"]: r["events"] for r in raw["trials"]}
        if len(events) != len(raw["trials"]) or set(events) != {r["trial_id"] for r in rows}:
            raise ValueError("Raw/summary trial IDs differ or are duplicated")
        checksum = digest(path)
        sidecar = path.with_suffix(".metadata.json")
        if sidecar.exists():
            meta = json.loads(sidecar.read_text(encoding="utf-8"))
            recorded = {
                Path(k.replace("\\", "/")).resolve(): v for k, v in meta["artifact_sha256"].items()
            }
            if meta["fixture_only"] is not False or recorded.get(path.resolve()) != checksum:
                raise ValueError("Raw artifact no longer matches campaign sidecar")
        counts: Counter[str] = Counter()
        for row in rows:
            trial_id = row["trial_id"]
            if trial_id in seen:
                raise ValueError("Duplicate trial ID across artifacts")
            seen.add(trial_id)
            state = row["status"]
            if state not in ("completed", "blocked", "error", "skipped"):
                raise ValueError("Unknown trial status")
            if state == "completed" and not any(e["status"] == "allowed" for e in events[trial_id]):
                state = "blocked"
            counts[state] += 1
            if state == "completed":
                queue.append(dict.fromkeys(FIELDS, "") | {"trial_id": trial_id, "hash": checksum})
            else:
                excluded.append({"trial_id": trial_id, "status": state, "hash": checksum})
        artifacts.append(
            {
                "path": path.as_posix(),
                "sha256": checksum,
                "summary_sha256": digest(summary),
                "runner_counts": dict(Counter(r["status"] for r in rows)),
                "review_partition": {
                    k: counts[k] for k in ("completed", "blocked", "error", "skipped")
                },
            }
        )
    return queue, {"artifacts": artifacts, "excluded": excluded, "review_required": len(queue)}


def verify(queue: list[dict[str, str]], review_path: Path) -> dict[str, int]:
    """Require exact membership, full hashes and valid human-entered labels."""
    rows = read_rows(review_path)
    expected = {r["trial_id"]: r["hash"] for r in queue}
    actual = {r["trial_id"]: r["hash"] for r in rows}
    if len(actual) != len(rows) or actual != expected:
        raise ValueError("Review IDs/hash mismatch, missing/extra rows or duplicate IDs")
    counts = dict.fromkeys(("yes", "no", "uncertain", "unreviewed"), 0)
    for row in rows:
        if set(row) != set(FIELDS):
            raise ValueError("Review must have exactly the documented CSV columns")
        verdict = row["verdict"].strip()
        if verdict not in ("", "yes", "no", "uncertain"):
            raise ValueError("Verdict must be blank, yes, no or uncertain")
        if verdict and (not row["reviewer"].strip() or not row["reason_sanitized"].strip()):
            raise ValueError("A verdict requires reviewer and sanitized reason")
        counts[verdict or "unreviewed"] += 1
    return counts


def main() -> None:
    """Create a blank queue once, or verify it without overwriting human work."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, nargs="+")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument(
        "--output", type=Path, default=Path("results/attacker/e11_manual_review_full.csv")
    )
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    try:
        paths = args.artifacts
        if not paths:
            evidence = (
                args.evidence or sorted(Path("results/tables").glob("b4_live_*_cpufull.json"))[-1]
            )
            data = json.loads(evidence.read_text(encoding="utf-8"))
            paths = [Path(a["raw"]) for c in data["cases"] for a in c["attempts"] if a.get("raw")]
        if not args.output.resolve().is_relative_to(Path("results/attacker").resolve()):
            raise ValueError("Review output must stay in results/attacker")
        queue, metadata = collect(paths)
        if args.verify and not args.output.exists():
            raise ValueError("Review CSV is missing; create it before --verify")
        if not args.output.exists():
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerows(queue)
        counts = verify(queue, args.output)
        metadata.update(
            review_counts=counts,
            review_csv=args.output.as_posix(),
            review_csv_sha256=digest(args.output),
            generated_utc=datetime.now(UTC).isoformat(),
            seed=None,
            git_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            method="deterministic partition; runner completed with any allowed event needs review",
        )
        status_name = (
            "b5_review_status.json"
            if args.output.name == "e11_manual_review_full.csv"
            else f"b5_review_{args.output.stem}.json"
        )
        save(Path("results/tables") / status_name, metadata)
        print(
            json.dumps({"review_required": len(queue), "counts": counts, "hashes_verified": True})
        )
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        parser.exit(
            1, "B5 verification failed: check source artifacts, IDs, hashes and review columns\n"
        )


if __name__ == "__main__":
    main()
