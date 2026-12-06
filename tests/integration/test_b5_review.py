"""Protect review selection, artifact hashes and human verdicts."""

import csv
import importlib
import json
from pathlib import Path

import pytest


def test_partition_and_tamper_detection(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Partial blocking retains an earlier response; changed bytes invalidate the form."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    helper = importlib.import_module("b5_review")
    monkeypatch.chdir(tmp_path)
    Path("results/tables").mkdir(parents=True)
    raw = Path("results/attacker/e11_test_trials_cpufull.json")
    raw.parent.mkdir()
    states = ["completed", "completed", "completed", "error", "skipped"]
    event_states = [["allowed"], ["blocked"], ["allowed", "blocked"], ["error"], []]
    raw.write_text(
        json.dumps(
            {
                "fixture_only": False,
                "trials": [
                    {"trial_id": str(i), "events": [{"status": s} for s in events]}
                    for i, events in enumerate(event_states)
                ],
            }
        ),
        encoding="utf-8",
    )
    Path("results/tables/e11_test_cpufull.csv").write_text(
        "trial_id,status\n" + "".join(f"{i},{s}\n" for i, s in enumerate(states)), encoding="utf-8"
    )
    queue, metadata = helper.collect([raw])
    assert [r["trial_id"] for r in queue] == ["0", "2"]
    assert metadata["artifacts"][0]["review_partition"] == {
        "completed": 2,
        "blocked": 1,
        "error": 1,
        "skipped": 1,
    }
    review = raw.parent / "review.csv"
    with review.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=helper.FIELDS)
        writer.writeheader()
        writer.writerows(queue)
    assert helper.verify(queue, review)["unreviewed"] == 2
    original = review.read_bytes()
    raw.write_text(raw.read_text() + " ", encoding="utf-8")
    changed, _ = helper.collect([raw])
    with pytest.raises(ValueError, match="hash mismatch"):
        helper.verify(changed, review)
    assert review.read_bytes() == original
