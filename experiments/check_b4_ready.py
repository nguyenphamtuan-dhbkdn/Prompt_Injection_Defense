"""Read-only B preflight: loopback metadata GETs, RAM, token validity and weight hashes."""

import argparse
import ipaddress
import json
import os
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml
from lab_resources import memory_snapshot

from pidefense.models.checkpoint import verify_checkpoint
from pidefense.provenance import sha256


def endpoint(url: str) -> tuple[str, int]:
    """Reject non-loopback, credentials, proxy paths and redirects before any I/O."""
    parsed = urlsplit(url)
    host = "127.0.0.1" if parsed.hostname == "localhost" else parsed.hostname or ""
    if (
        parsed.scheme != "http"
        or not ipaddress.ip_address(host).is_loopback
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Ollama preflight requires an HTTP loopback endpoint")
    return host, parsed.port or 11434


def get_metadata(host: str, port: int, path: str) -> dict[str, Any]:
    """Only GET version/tags through direct HTTPConnection; no proxies or redirects."""
    if path not in ("/api/version", "/api/tags") or not ipaddress.ip_address(host).is_loopback:
        raise ValueError("Metadata-only loopback GET required")
    connection = HTTPConnection(host, port, timeout=2)
    try:
        connection.request("GET", path)
        reply = connection.getresponse()
        body = reply.read(1_048_577)
        if reply.status != 200 or len(body) > 1_048_576:
            raise ValueError("Invalid bounded Ollama metadata")
        data = json.loads(body)
        if not isinstance(data, dict):
            raise ValueError("Expected Ollama metadata object")
        return data
    finally:
        connection.close()


def checkpoint_ready(directory: Path, kind: str, evidence: Path) -> dict[str, Any]:
    """Verify file hashes and anchor metadata hash/split to the completed E09 comparison."""
    reference = json.loads(evidence.read_text(encoding="utf-8"))
    if reference.get("fixture_only") is not False:
        raise ValueError("Non-fixture E09 required")
    manifest = directory / "metadata.json"
    expected = next(
        (
            digest
            for name, digest in reference["checkpoint_metadata_sha256"].items()
            if Path(name.replace("\\", "/")).resolve() == manifest.resolve()
        ),
        None,
    )
    if expected is None or sha256(manifest) != expected:
        raise ValueError("Checkpoint metadata not matched to E09")
    meta = verify_checkpoint(directory, expected_split=reference["split_digest"])
    required = {"model.joblib"} if kind == "sgd" else {"weights.pt", "settings.json"}
    if not required.issubset(meta["files"]):
        raise ValueError("Incomplete checkpoint components")
    if meta["kind"] != kind or meta["fixture_only"] or meta["compute_budget"]["scope"] != "cpufull":
        raise ValueError("Wrong checkpoint family or scope")
    return {
        "ok": True,
        "kind": kind,
        "metadata_sha256": expected,
        "path": str(directory),
        "weights_loaded": False,
    }


def check(
    config_path: Path, classical: Path, neural: Path, evidence: Path, min_free_mib: int
) -> dict[str, Any]:
    """Report necessary prerequisites only; free RAM cannot prove a future live run fits."""
    if min_free_mib < 1:
        raise ValueError("min_free_mib must be positive")
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise ValueError("Service YAML must be an object")
    host, port = endpoint(config.get("ollama_host", "http://localhost:11434"))
    token = os.environ.get("PIDEFENSE_LAB_TOKEN", "")
    token_ok = (
        len(token) >= 32
        and token.isascii()
        and all(c.isprintable() and not c.isspace() for c in token)
    )
    memory = memory_snapshot()
    available = memory["available_physical_bytes"]
    checks: dict[str, Any] = {
        "token": {"ok": token_ok, "value_recorded": False},
        "ram": {
            "ok": available is not None and available >= min_free_mib * 1024**2,
            "min_free_mib": min_free_mib,
            **memory,
        },
    }
    try:
        version = get_metadata(host, port, "/api/version")
        checks["ollama"] = {
            "ok": isinstance(version.get("version"), str) and bool(version["version"].strip())
        }
        tags = get_metadata(host, port, "/api/tags")
        name = config.get("ollama_model", "phi3:mini")
        selected = next(
            (r for r in tags.get("models", []) if isinstance(r, dict) and r.get("name") == name), {}
        )
        checks["model"] = {
            "ok": bool(selected.get("digest")),
            "configured_name": name,
            "actual_name": selected.get("name"),
            "digest": selected.get("digest"),
        }
    except (OSError, HTTPException, ValueError, TypeError, KeyError, AttributeError):
        checks["ollama"] = {"ok": False, "reason": "loopback metadata unavailable/invalid"}
        checks["model"] = {"ok": False, "reason": "not verified"}
    for label, directory, kind in (
        ("on_classical", classical, "sgd"),
        ("on_neural", neural, "textcnn"),
    ):
        try:
            checks[label] = checkpoint_ready(directory, kind, evidence)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            checks[label] = {"ok": False, "reason": "checkpoint/E09 missing or hash/scope mismatch"}
    return {
        "ready": all(item["ok"] for item in checks.values()),
        "checks": checks,
        "scope": "B preflight only; no payload, generation, weight load or token transmission",
        "ram_limit": "available RAM is a snapshot; B live peak remains unmeasured",
    }


def main() -> None:
    """Print sanitized readiness JSON and exit nonzero if any prerequisite fails."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/service_lab.yaml"))
    parser.add_argument(
        "--classical-checkpoint",
        type=Path,
        default=Path("results/models/source_held_out/cpufull/sgd"),
    )
    parser.add_argument(
        "--neural-checkpoint",
        type=Path,
        default=Path("results/models/source_held_out/cpufull/textcnn"),
    )
    parser.add_argument(
        "--evidence",
        type=Path,
        default=Path("results/tables/e09_source_held_out_cpufull.metadata.json"),
    )
    parser.add_argument("--min-free-mib", type=int, default=2048)
    args = parser.parse_args()
    try:
        result = check(
            args.config,
            args.classical_checkpoint,
            args.neural_checkpoint,
            args.evidence,
            args.min_free_mib,
        )
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        parser.exit(1, "Preflight config invalid/unavailable; loopback required\n")
    print(json.dumps(result, indent=2, ensure_ascii=True))
    raise SystemExit(0 if result["ready"] else 1)


if __name__ == "__main__":
    main()
