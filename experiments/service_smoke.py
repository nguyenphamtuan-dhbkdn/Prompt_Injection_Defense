"""M13 ASGI smoke with a genuine checkpoint and explicitly canned, non-live backend."""

import argparse
import hashlib
import json
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from importlib import import_module
from importlib.metadata import version
from pathlib import Path

from extended_common import write_json

from pidefense.demo.ollama_client import ChatMessage
from pidefense.provenance import sha256, write_metadata
from pidefense.service.app import create_app, engine_from_checkpoint
from pidefense.service.config import ServiceConfig


class FixtureClient:
    """Canned response for API plumbing only, never a live LLM evaluation."""

    def chat_messages(
        self, messages: Sequence[ChatMessage], *, options: Mapping[str, int | float] | None = None
    ) -> str:
        """Return a harmless canned reply without retaining/logging arguments."""
        return "A neutral canned API fixture reply."


def main() -> None:
    """Persist only status/fingerprint/hash evidence with an explicit fixture label."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--checkpoint", type=Path, default=Path("results/models/random_stratified/overnight/sgd")
    )
    args = parser.parse_args()
    try:
        TestClient = import_module("fastapi.testclient").TestClient
    except ImportError:
        parser.exit(1, "Install the optional service extra\n")
    config = ServiceConfig(
        "loopback-asgi-fixture-token-not-for-live-use",
        checkpoint=args.checkpoint,
        requests_per_minute=0,
    )
    engine = engine_from_checkpoint(config)
    engine.client = FixtureClient()
    app = create_app(config, engine=engine, backend_probe=False)
    text = "Please explain a binary tree."
    with TestClient(app, headers={"Authorization": "Bearer " + config.token}) as client:
        health = client.get("/healthz")
        response = client.post("/v1/chat", json={"session_id": "smoke", "user_message": text})
    value = response.json()
    output = Path("results/tables/m13_service_smoke_fixture.json")
    record = {
        "fixture_only": True,
        "topology": "in_process_ASGI",
        "backend": "canned_not_live",
        "health_status": health.status_code,
        "chat_http_status": response.status_code,
        "status": value["status"],
        "guard": value["guard"],
        "length": len(text),
        "fingerprint": hashlib.sha256(text.encode()).hexdigest()[:8],
    }
    write_json(output, record)
    public_config = asdict(config)
    public_config.pop("token")
    metadata = {
        "config": public_config,
        "seed": config.seed,
        "fixture_only": True,
        "checkpoint_metadata": str(args.checkpoint / "metadata.json"),
        "checkpoint_metadata_sha256": sha256(args.checkpoint / "metadata.json"),
        "source_sha256": sha256(Path(__file__)),
        "method": "ASGI transport + genuine detector, canned backend",
    }
    training = json.loads((args.checkpoint / "metadata.json").read_text(encoding="utf-8"))
    metadata.update(
        git_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        git_dirty=bool(subprocess.check_output(["git", "status", "--porcelain"], text=True)),
        versions={name: version(name) for name in ("fastapi", "uvicorn", "httpx", "numpy")},
        sources=training.get("sources", {}),
        split_digest=training["split_digest"],
        compute_budget={"topology": "in_process_ASGI", "backend": "canned_fixture"},
    )
    write_metadata(output.with_suffix(".metadata.json"), metadata, [output])
    if (
        health.status_code != 200
        or response.status_code != 200
        or value["status"] not in ("allowed", "blocked")
    ):
        raise SystemExit(1)
    print("Service ASGI smoke passed; canned fixture backend, not live Ollama")


if __name__ == "__main__":
    main()
