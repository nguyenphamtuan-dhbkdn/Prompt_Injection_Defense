"""Selection integrity, explicit overrides and inference provenance for the victim API."""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from service_doubles import TOKEN, UnitClient, UnitDetector

from pidefense.models.selection import (
    CheckpointInfo,
    checkpoint_inventory,
    inspect_checkpoint,
    select_checkpoint,
)
from pidefense.provenance import sha256
from pidefense.service.app import create_app
from pidefense.service.config import ServiceConfig
from pidefense.service.core import ServiceEngine
from pidefense.service.environment import apply_model_environment, model_environment


def checkpoint(root: Path, kind: str, *, fixture: bool = False) -> Path:
    """Write non-executable artifact bytes solely to test selection, never to load as a model."""
    directory = root / kind
    directory.mkdir(parents=True)
    files: dict[str, str] = {"model.joblib": "selection test bytes"}
    if kind in ("distilbert", "bert", "textcnn", "xlm-roberta-base"):
        files = {
            "settings.json": json.dumps(
                {
                    "settings": {"kind": kind},
                    "vocab": {} if kind == "textcnn" else None,
                }
            )
        }
        if kind == "textcnn":
            files["weights.pt"] = "selection test bytes"
        else:
            files.update(
                {
                    "config.json": "{}",
                    "tokenizer.json": "{}",
                    "tokenizer_config.json": "{}",
                    "model.safetensors": "test bytes",
                }
            )
    for name, value in files.items():
        (directory / name).write_text(value, encoding="utf-8")
    metadata = {
        "kind": kind,
        "threshold": 0.6,
        "fixture_only": fixture,
        "compute_budget": {"scope": "full"},
        "files": {name: sha256(directory / name) for name in files},
    }
    (directory / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
    return directory


def test_rank_integrity_alias_explicit_path_and_fixture_exclusion(tmp_path: Path) -> None:
    """Prefer declared families only when weights and their sidecars match the manifest."""
    sgd = checkpoint(tmp_path, "sgd")
    logreg = checkpoint(tmp_path, "logreg")
    encoder = checkpoint(tmp_path / "nested" / "results", "distilbert")
    assert select_checkpoint(tmp_path).path == encoder.resolve()
    assert select_checkpoint(tmp_path, name="logistic_regression").path == logreg.resolve()
    assert select_checkpoint(tmp_path, explicit_path=sgd).kind == "sgd"
    with pytest.raises(ValueError, match="family"):
        select_checkpoint(tmp_path, name="bert", explicit_path=sgd)
    (encoder / "model.safetensors").write_text("corrupted", encoding="utf-8")
    assert select_checkpoint(tmp_path).kind == "logreg"
    assert any(not record["valid"] for record in checkpoint_inventory(tmp_path))
    quick = checkpoint(tmp_path / "fixture", "bert", fixture=True)
    assert select_checkpoint(tmp_path).kind == "logreg"
    assert inspect_checkpoint(quick).fixture_only
    with pytest.raises(ValueError, match="checkpoint"):
        select_checkpoint(tmp_path, name="textcnn")
    with pytest.raises(ValueError, match="family"):
        select_checkpoint(tmp_path, name="unknown")


@pytest.mark.parametrize("kind", ["bert", "xlm-roberta-base"])
def test_incomplete_tokenizer_and_invalid_threshold_fail_closed(tmp_path: Path, kind: str) -> None:
    """Valid weight bytes alone cannot provide a tokenizer or validation operating point."""
    directory = checkpoint(tmp_path, kind)
    assert select_checkpoint(tmp_path, name=kind, explicit_path=directory).kind == kind
    path = directory / "metadata.json"
    metadata = json.loads(path.read_text(encoding="utf-8"))
    del metadata["files"]["tokenizer_config.json"]
    path.write_text(json.dumps(metadata), encoding="utf-8")
    with pytest.raises(ValueError, match="tokenizer"):
        inspect_checkpoint(directory)
    metadata["threshold"] = float("nan")
    path.write_text(json.dumps(metadata), encoding="utf-8")
    with pytest.raises(ValueError, match="threshold"):
        inspect_checkpoint(directory)


@pytest.mark.parametrize("kind", ["distilbert", "xlm-roberta-base"])
def test_auto_selection_skips_checkpoint_that_failed_evaluation(tmp_path: Path, kind: str) -> None:
    """A failed experimental candidate remains loadable by its explicit path for research."""
    directory = checkpoint(tmp_path, kind)
    baseline = checkpoint(tmp_path, "logreg")
    metadata_path = directory / "metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["passed_test_gate"] = False
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    assert select_checkpoint(tmp_path).path == baseline.resolve()
    assert not select_checkpoint(tmp_path, explicit_path=directory).passed_test_gate
    with pytest.raises(ValueError, match="checkpoint"):
        select_checkpoint(tmp_path, name=kind)


def test_dotenv_precedence_literal_windows_paths_and_token_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Never evaluate shell syntax or import secrets from .env; process variables win."""
    monkeypatch.delenv("VICTIM_MODEL_PATH", raising=False)
    monkeypatch.delenv("VICTIM_MODEL_NAME", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        'VICTIM_MODEL_NAME=bert\nVICTIM_MODEL_PATH="E:\\lab\\model"\nPIDEFENSE_LAB_TOKEN=ignored\n',
        encoding="utf-8",
    )
    assert model_environment(env_file)["VICTIM_MODEL_PATH"] == "E:\\lab\\model"
    assert "PIDEFENSE_LAB_TOKEN" not in model_environment(env_file)
    options = apply_model_environment({"checkpoint": Path("old")}, env_file)
    assert options["model_name"] == "auto"
    assert options["checkpoint"] == Path("E:\\lab\\model")
    monkeypatch.setenv("VICTIM_MODEL_NAME", "textcnn")
    assert model_environment(env_file)["VICTIM_MODEL_NAME"] == "textcnn"
    env_file.write_text('VICTIM_MODEL_NAME="unfinished', encoding="utf-8")
    with pytest.raises(ValueError, match="quoted"):
        model_environment(env_file)


def test_exposed_ml_decisions_and_blocked_requests_never_call_backend() -> None:
    """Return the real float score and family; input blocking precedes every Ollama call."""
    config = ServiceConfig(TOKEN, expose_score=True)
    client = UnitClient()
    engine = ServiceEngine(config, UnitDetector(), client, 0.5, model_name="distilbert")
    blocked = engine.chat("blocked", "restricted marker")
    assert blocked["guard"] == {"label": "injection", "score": 0.95, "fired": "ml:distilbert"}
    assert not client.counts and "response" not in blocked
    allowed = engine.chat("allowed", "Ordinary question")
    assert allowed["guard"] == {"label": "benign", "score": 0.05, "fired": "ml:distilbert"}
    assert allowed["status"] == "allowed" and len(client.counts) == 1
    assert "response" in allowed
    hidden = ServiceEngine(replace(config, expose_score=False), UnitDetector(), client, 0.5)
    assert hidden.chat("hidden", "restricted marker")["guard"]["score"] is None


def test_model_is_loaded_once_per_app_startup(tmp_path: Path) -> None:
    """Two HTTP requests reuse one fitted detector; authentication still applies."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        pytest.skip("Optional service extra missing")
    selected = CheckpointInfo(tmp_path, "distilbert", 0.5, "full", False)
    config = ServiceConfig(TOKEN, expose_score=True)
    with (
        patch("pidefense.service.app.select_checkpoint", return_value=selected),
        patch("pidefense.service.app.torch_backend"),
        patch("pidefense.service.app.load_checkpoint", return_value=UnitDetector()) as load,
        patch("pidefense.service.app.OllamaClient", return_value=UnitClient()),
    ):
        app = create_app(config, backend_probe=False)
        with TestClient(app) as client:
            body: dict[str, Any] = {"session_id": "startup", "user_message": "Ordinary question"}
            assert client.post("/v1/chat", json=body).status_code == 401
            for _ in range(2):
                response = client.post(
                    "/v1/chat", json=body, headers={"Authorization": "Bearer " + TOKEN}
                )
                assert response.json()["guard"]["fired"] == "ml:distilbert"
        assert load.call_count == 1
