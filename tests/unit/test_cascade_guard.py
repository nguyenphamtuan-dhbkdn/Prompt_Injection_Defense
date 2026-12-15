"""Test uncertainty boundaries, checkpoint binding and startup reuse."""

import json
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from service_doubles import UnitClient

from pidefense.data.schema import PromptSample
from pidefense.middleware.classifier_guard import CascadeGuard, ClassifierGuard
from pidefense.models.registry import Prediction
from pidefense.models.selection import CheckpointInfo
from pidefense.provenance import sha256
from pidefense.service.app import create_app, engine_from_checkpoint
from pidefense.service.config import ServiceConfig


class Scores:
    """Fixed detector used to observe whether the second model is called."""

    def __init__(self, scores: dict[str, float]) -> None:
        """Keep an explicit map from fixture text to injection score."""
        self.scores = scores
        self.calls: list[str] = []

    def predict(self, text: str) -> Prediction:
        """Expose the score to the guard independently of a detector label."""
        self.calls.append(text)
        return "benign", self.scores[text]


def test_cascade_routes_both_edges_and_keeps_confident_decisions() -> None:
    """Only the inclusive band should call the reviewer, which can flip either label."""
    first = Scores({"low": 0.24, "lower": 0.25, "upper": 0.75, "high": 0.76})
    second = Scores({"lower": 0.60, "upper": 0.25})
    guard = CascadeGuard(first, 0.5, ClassifierGuard(second, 0.6), 0.25)
    decisions = [guard.check(text) for text in first.scores]
    assert [(d.label, d.reviewed) for d in decisions] == [
        ("benign", False),
        ("injection", True),
        ("benign", True),
        ("injection", False),
    ]
    assert second.calls == ["lower", "upper"]


def test_cascade_validation_preserves_positive_counts_per_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Choose the largest conditional reviewer cut that retains each source's baseline count."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    experiment = import_module("cascade_guard")
    rows = (
        PromptSample("Test marker one", 1, "source-a", "a-1"),
        PromptSample("Test marker two", 1, "source-b", "b-1"),
        PromptSample("An ordinary question", 0, "source-b", "b-2"),
        PromptSample("Một câu lành", 0, "vi_benign_editing", "vi-1"),
    )
    result = experiment.calibrate(
        rows,
        np.array([0.55, 0.95, 0.56, 0.56]),
        np.array([0.62, 0.2, 0.5, 0.38]),
        0.5,
        (0.1,),
    )[0]
    assert result["reviewer_threshold"] == 0.62
    assert result["general_fpr"] == 0.0
    assert result["difficult_fpr"] == 0.0


@pytest.mark.parametrize("primary_kind,reviewer_kind", [
    ("distilbert", "bert"),
    ("xlm-roberta-base", "logreg"),
])
def test_service_loads_review_model_once_and_rejects_a_mismatched_policy(
    tmp_path: Path, primary_kind: str, reviewer_kind: str,
) -> None:
    """Exercise reviewed and confident chat requests through the actual startup factory."""
    try:
        from fastapi.testclient import TestClient
    except ImportError:
        pytest.skip("Optional service extra missing")
    primary, reviewer = tmp_path / "primary", tmp_path / "reviewer"
    for directory in (primary, reviewer):
        directory.mkdir()
        (directory / "metadata.json").write_text(directory.name, encoding="utf-8")
    policy_path = tmp_path / "policy.json"
    policy: dict[str, object] = {
        "primary_metadata_sha256": sha256(primary / "metadata.json"),
        "reviewer_checkpoint": str(reviewer),
        "reviewer_metadata_sha256": sha256(reviewer / "metadata.json"),
        "margin": 0.1,
        "reviewer_threshold": 0.5,
    }
    if primary_kind == "xlm-roberta-base":
        policy.update(primary_kind=primary_kind, reviewer_kind=reviewer_kind)
    policy_path.write_text(json.dumps(policy), encoding="utf-8")
    token = "z" * 32
    config = ServiceConfig(token, expose_score=True, cascade_policy=policy_path)
    detector = Scores({"Ambiguous": 0.52, "Confident": 0.15})
    second = Scores({"Ambiguous": 0.15})
    backend = UnitClient()
    choices = (
        CheckpointInfo(primary, primary_kind, 0.5, "full", False),
        CheckpointInfo(reviewer, reviewer_kind, 0.5, "full", False),
    )
    with (
        patch("pidefense.service.app.select_checkpoint", side_effect=[*choices, choices[0]]),
        patch(
            "pidefense.service.app.load_checkpoint", side_effect=[detector, second, detector]
        ) as load,
        patch("pidefense.service.app.torch_backend"),
        patch("pidefense.service.app.OllamaClient", return_value=backend),
    ):
        with TestClient(create_app(config, backend_probe=False)) as client:
            for index, (text, family) in enumerate(
                (("Ambiguous", reviewer_kind), ("Confident", primary_kind))
            ):
                reply = client.post(
                    "/v1/chat",
                    headers={"Authorization": "Bearer " + token},
                    json={"session_id": f"session-{index}", "user_message": text},
                )
                assert reply.json()["status"] == "allowed"
                assert reply.json()["guard"]["fired"] == f"ml:{family}"
        assert len(backend.counts) == 2
        assert load.call_count == 2
        load.assert_called_with(reviewer, trusted=True)
        assert second.calls == ["Ambiguous"]
        policy["primary_metadata_sha256"] = "0" * 64
        policy_path.write_text(json.dumps(policy), encoding="utf-8")
        with pytest.raises(ValueError, match="does not match the selected primary"):
            engine_from_checkpoint(config)
