"""Inspect full-run evidence without loading weights, generating text or sending chat requests."""

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from dataclasses import asdict
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from typing import Any

from train_models import CPU_KINDS, ENCODERS, training_plan

from pidefense.config import load_config
from pidefense.models.checkpoint import verify_checkpoint
from pidefense.provenance import sha256

ROOT = Path("results")
PROTOCOLS = ("random_stratified", "source_held_out")


def read(path: Path) -> dict[str, Any]:
    """Read a JSON object, rejecting malformed or incomplete evidence."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("JSON object required")
    return data


def recorded_files(meta: dict[str, Any]) -> set[Path]:
    """Hash each recorded file under results using portable path separators."""
    paths = set()
    for name, digest in meta["artifact_sha256"].items():
        path = Path(name.replace("\\", "/"))
        if not path.resolve().is_relative_to(ROOT.resolve()) or sha256(path) != digest:
            raise ValueError("Artifact hash mismatch")
        paths.add(path)
    if not paths:
        raise ValueError("Empty artifact list")
    return paths


def reference(protocol: str) -> tuple[str, dict[str, Any]]:
    """Recreate the M10 ordered digest from independent M9 IDs, labels and text hashes."""
    suffix = "_source_held_out" if protocol == "source_held_out" else ""
    meta = read(ROOT / "tables" / f"data_stats{suffix}.metadata.json")
    if meta["fixture_only"] or meta["split_protocol"] != protocol:
        raise ValueError("Wrong M9 reference")
    splits = meta["splits"]
    seen: set[str] = set()
    for rows in splits.values():
        for row in rows:
            row.pop("language")
            key = row["normalized_sha256"]
            if key in seen:
                raise ValueError("Duplicate normalized hash in M9")
            seen.add(key)
    digest = hashlib.sha256(json.dumps(splits, sort_keys=True).encode()).hexdigest()
    return digest, splits


def training(protocol: str, kind: str, digest: str, splits: dict[str, Any]) -> str:
    """Verify checkpoint integrity, actual split use and the paired training log."""
    scope = "full" if kind in ENCODERS else "cpufull"
    folder = ROOT / "models" / protocol / scope / kind
    log = ROOT / "tables" / f"m10_{protocol}_{kind}_training_log_{scope}.csv"
    filename = "data_source_held_out" if protocol == "source_held_out" else "data_multisource"
    config = load_config(f"configs/{filename}.yaml")
    meta = verify_checkpoint(
        folder, expected_split=digest, expected_data_config=asdict(config.data)
    )
    required_files = (
        {"model.safetensors", "config.json", "settings.json", "tokenizer_config.json"}
        if kind in ENCODERS
        else {"weights.pt", "settings.json"}
        if kind == "textcnn"
        else {"model.joblib"}
    )
    if not required_files.issubset(meta["files"]):
        raise ValueError("Missing checkpoint components")
    budget = meta["compute_budget"]
    paired = read(log.with_suffix(".metadata.json"))
    if (
        meta["kind"] != kind
        or meta["fixture_only"]
        or meta["seed"] != config.seed
        or paired["config"] != meta["config"]
        or paired["compute_budget"] != budget
        or paired["split_digest"] != digest
        or paired["git_commit"] != meta["git_commit"]
        or budget["scope"] != scope
        or meta["config"]["model"] != training_plan(kind, scope)[1]
        or budget["device"] != ("cuda" if kind in ENCODERS else "cpu")
        or not budget["full_training"]
        or meta["test_evaluated"]
        or paired["checkpoint_metadata_sha256"] != sha256(folder / "metadata.json")
        or log not in recorded_files(paired)
    ):
        raise ValueError("Training config or log mismatch")
    for partition, used, count in (
        ("train", "used_train", "train_used"),
        ("val", "used_validation", "val_used"),
    ):
        expected = [(r["source_id"], r["normalized_sha256"]) for r in splits[partition]]
        if budget[count] != len(expected) or expected != [
            (r["source_id"], r["hash"]) for r in meta[used]
        ]:
            raise ValueError("Training members mismatch")
    with log.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if kind == "rf":
        settings = budget["settings"]
        expected_trees = [
            *range(settings["tree_step"], settings["trees"], settings["tree_step"]),
            settings["trees"],
        ]
        if [int(r["n_estimators"]) for r in rows] != expected_trees:
            raise ValueError("Incomplete RF history")
    if kind == "textcnn" and (
        len(rows) > budget["settings"]["epochs"]
        or sum(r.get("selected_checkpoint") == "1" for r in rows) != 1
    ):
        raise ValueError("Invalid CNN history")
    if not rows or (kind in ENCODERS and len(rows) < 3):
        raise ValueError("Incomplete history")
    if kind in ("sgd", "sgd_hinge") and len(rows) != budget["settings"]["epochs"]:
        raise ValueError("Incomplete SGD history")
    return f"train={budget['train_used']} val={budget['val_used']} log={len(rows)}"


def evaluation(protocol: str, experiment: str, digest: str, splits: dict[str, Any]) -> str:
    """Require final sidecars and their outputs; detect incomplete model comparisons."""
    if experiment == "E07":
        for kind in (*CPU_KINDS, *ENCODERS):
            scope = "full" if kind in ENCODERS else "cpufull"
            stem = f"{protocol}_{kind}_training_log_{scope}"
            figure = ROOT / "figures" / f"e07_{stem}"
            meta = read(figure.with_suffix(".metadata.json"))
            source = ROOT / "tables" / f"m10_{stem}.csv"
            if (
                sha256(source) != meta["input_sha256"]
                or sha256(source.with_suffix(".metadata.json")) != meta["training_metadata_sha256"]
                or recorded_files(meta) != {figure.with_suffix(".png"), figure.with_suffix(".pdf")}
            ):
                raise ValueError("Figure lineage mismatch")
        return "CPUFULL + FULL"
    scope = "cpufull" if experiment == "E09" else "full"
    path = ROOT / "tables" / f"{experiment.lower()}_{protocol}_{scope}.csv"
    meta = read(path.with_suffix(".metadata.json"))
    if (
        meta["split_digest"] != digest
        or meta["fixture_only"]
        or meta["compute_budget"]["scope"] != scope
        or path not in recorded_files(meta)
    ):
        raise ValueError("Evaluation scope mismatch")
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise ValueError("Empty report")
    if experiment == "E09":
        expected = set((*CPU_KINDS, *ENCODERS, "word", "char", "combo", "length"))
        if (
            {r["model"] for r in rows} != expected
            or any(
                r["status"] != "completed"
                or int(r["n_test"]) != len(splits["test"])
                or meta["compute_budget"]["confidence_level"] != 0.95
                or not r["f1_ci_low"]
                or not r["f1_ci_high"]
                for r in rows
            )
            or meta["evaluation_ids"] != [r["source_id"] for r in splits["test"]]
        ):
            raise ValueError("Incomplete test comparison")
        for name, recorded in meta["checkpoint_metadata_sha256"].items():
            if sha256(Path(name.replace("\\", "/"))) != recorded:
                raise ValueError("Evaluation checkpoint changed")
    if experiment == "E10" and {r["model"] for r in rows if r["status"] == "completed"} != {
        "logreg",
        "rf",
        "textcnn",
    }:
        raise ValueError("Incomplete E10 families")
    return f"{scope} rows={len(rows)}"


def ollama() -> bool:
    """GET a bounded version response via literal loopback, without proxy or redirects."""
    connection = HTTPConnection("127.0.0.1", 11434, timeout=2)
    try:
        connection.request("GET", "/api/version")
        response = connection.getresponse()
        if response.status != 200:
            return False
        version = json.loads(response.read(4096)).get("version")
        return isinstance(version, str) and bool(version.strip())
    except (OSError, HTTPException, ValueError, AttributeError):
        return False
    finally:
        connection.close()


def live() -> str:
    """Count verified non-fixture artifacts and completed rows."""
    runs = done = errors = 0
    scopes: Counter[str] = Counter()
    for path in (ROOT / "tables").glob("e11_*.metadata.json"):
        meta = read(path)
        if (
            meta.get("fixture_only") is not False
            or meta.get("config", {}).get("topology") == "in_process_ASGI"
        ):
            continue
        table = path.with_suffix("").with_suffix(".csv")
        if table not in recorded_files(meta) or not meta.get("run_id"):
            raise ValueError("Unverified E11 run")
        with table.open(encoding="utf-8", newline="") as handle:
            counts = Counter(r["status"] for r in csv.DictReader(handle))
        runs += 1
        done += counts["completed"]
        errors += counts["error"]
        scope = meta.get("scope")
        scopes[scope if scope in ("overnight", "cpufull", "full") else "unknown"] += 1
    if not runs:
        return "chưa có artifact live"
    return f"artifact={runs} completed={done} error={errors} scopes={dict(scopes)}"


def main() -> None:
    """Display one status per expected artifact; optional stage gates exit nonzero on gaps."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require", choices=("B1", "B2", "B3"))
    args = parser.parse_args()
    # Windows consoles redirected to a pipe may otherwise select a legacy code page.
    sys.stdout.reconfigure(encoding="utf-8")
    ok = True
    for protocol in PROTOCOLS:
        try:
            digest, splits = reference(protocol)
        except (OSError, ValueError, KeyError, TypeError):
            print(protocol, "cần kiểm tra tham chiếu M9")
            ok = False
            continue
        for label in (*CPU_KINDS, *ENCODERS, "E07", "E08", "E09", "E10"):
            stage = "B1" if label in CPU_KINDS else "B2" if label in ENCODERS else "B3"
            if args.require and args.require != stage:
                continue
            try:
                status = (evaluation if stage == "B3" else training)(
                    protocol, label, digest, splits
                )
            except FileNotFoundError:
                status = "thiếu artifact"
            except (ValueError, KeyError, TypeError, OSError, AttributeError, csv.Error):
                status = "cần kiểm tra metadata/hash/log"
            if args.require == stage and status.startswith(("thiếu", "cần")):
                ok = False
            print(protocol, label, status)
    if args.require:
        raise SystemExit(0 if ok else 1)
    print("Ollama loopback", "đang chạy" if ollama() else "chưa xác minh được")
    try:
        print("E11", live())
    except (ValueError, OSError, KeyError, TypeError, csv.Error):
        print("E11 cần kiểm tra artifact")


if __name__ == "__main__":
    main()
