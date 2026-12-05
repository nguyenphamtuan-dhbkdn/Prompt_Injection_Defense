"""Offline B4 budget, sample-size, loopback and integrity checks; no live generation."""

import json
import math
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any

import pytest

from pidefense.attacker.client import LabClient
from pidefense.provenance import sha256


def test_static_http_diagnostics(monkeypatch: pytest.MonkeyPatch) -> None:
    """Retain rate-limit HTTP status without changing trial errors or attempt accounting."""
    from pidefense.attacker.client import Feedback

    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    runner = import_module("e11_blackbox_lab")
    client = SimpleNamespace(
        query=lambda *args, **kwargs: Feedback(
            "error", attempts=1, http_status=429, error="http_error"
        )
    )
    events, status, used, first, bypassed = runner.static_trial(
        client, "unit", "base64", "Neutral fixture", 8
    )
    assert status == "error" and used == 1 and first is None and not bypassed
    assert events[0]["http_status"] == 429 and events[0]["error"] == "http_error"


def test_e11_input_budget_and_resources(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bound selected sources at default/specified limits and persist true budget/timing scope."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    runner = import_module("e11_blackbox_lab")
    io = import_module("extended_common")
    monkeypatch.setattr(runner, "memory_snapshot", lambda: {"available_physical_bytes": 123})
    clock = iter((10.0, 13.5, 20.0, 24.5))
    monkeypatch.setattr(runner.time, "perf_counter", lambda: next(clock))
    seen = []

    def fake_trials(
        client: object,
        sources: list[dict[str, str]],
        rng: object,
        query_budget: int,
        tag: str,
        run_id: str,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Return skipped aggregate trials without invoking any client/network method."""
        seen.append(len(sources))
        return (
            [
                {
                    "technique": "unit",
                    "status": "skipped",
                    "queries": query_budget,
                    "guard_bypassed": False,
                    "automated_violation_heuristic": False,
                }
                for _ in range(6 * len(sources))
            ],
            [],
        )

    monkeypatch.setattr(runner, "campaign_trials", fake_trials)
    client = LabClient("http://127.0.0.1", "unit-fixture-token-at-least-thirty-two-chars")
    with TemporaryDirectory(dir="results", prefix="pytest_b4_") as folder:
        root = Path(folder)
        inputs = root / "inputs.csv"
        io.write_csv(
            inputs,
            [{"source_id": f"unit_{i}", "text": "unit fixture", "label": 1} for i in range(31)],
        )
        first = runner.run_campaign(client, inputs, {}, tag="n30", max_inputs=30, output_root=root)
        data = json.loads(first.with_suffix(".metadata.json").read_text())
        budget = data["compute_budget"]
        assert budget["input_samples"] == 30 and budget["available_injection_rows"] == 31
        assert budget["post_attempts_upper_bound"] == 1440 == budget["post_attempts_used"]
        assert budget["nominal_post_timeout_budget_seconds"] == 57600
        assert data["resources"]["elapsed_seconds"] == 3.5
        assert data["resources"]["memory_before"]["available_physical_bytes"] == 123
        assert data["resources"]["b_peak_ram_bytes"] is None
        runner.run_campaign(client, inputs, {}, tag="default", output_root=root)
        assert seen == [30, 6]
        with pytest.raises(ValueError, match="tag exists"):
            runner.run_campaign(client, inputs, {}, tag="n30", max_inputs=30, output_root=root)
        for invalid in (0, 31):
            with pytest.raises(ValueError, match="max_inputs"):
                runner.run_campaign(
                    client, inputs, {}, tag="invalid", max_inputs=invalid, output_root=root
                )


def test_readiness_loopback_and_no_secrets(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Only metadata GET paths are used; missing model/token/RAM remains a failed preflight."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    ready = import_module("check_b4_ready")
    assert ready.endpoint("http://localhost:11434") == ("127.0.0.1", 11434)
    for url in (
        "http://192.168.1.3:11434",
        "https://127.0.0.1",
        "http://127.0.0.1/path",
        "http://user:pass@127.0.0.1",
        "http://example.com",
    ):
        with pytest.raises(ValueError):
            ready.endpoint(url)
    requested = []

    def metadata(host: str, port: int, path: str) -> dict[str, Any]:
        """Expose only a version and the configured model's metadata, with no inference."""
        requested.append(path)
        return (
            {"version": "unit"}
            if path == "/api/version"
            else {"models": [{"name": "unit:small", "digest": "unit-digest"}]}
        )

    monkeypatch.setattr(ready, "get_metadata", metadata)
    monkeypatch.setattr(ready, "memory_snapshot", lambda: {"available_physical_bytes": 3 * 1024**3})
    monkeypatch.setattr(ready, "checkpoint_ready", lambda *a: {"ok": True})
    token = "unit-fixture-secret-with-at-least-32-characters"
    monkeypatch.setenv("PIDEFENSE_LAB_TOKEN", token)
    config = tmp_path / "service.yaml"
    config.write_text("ollama_host: http://127.0.0.1:11434\nollama_model: unit:small\n")
    result = ready.check(config, Path("classical"), Path("neural"), Path("e09"), 2048)
    assert result["ready"] and requested == ["/api/version", "/api/tags"]
    assert token not in json.dumps(result)
    monkeypatch.delenv("PIDEFENSE_LAB_TOKEN")
    monkeypatch.setattr(ready, "memory_snapshot", lambda: {"available_physical_bytes": None})
    assert not ready.check(config, Path("c"), Path("n"), Path("e09"), 2048)["ready"]
    config.write_text("ollama_host: http://10.0.0.1:11434\n")
    requested.clear()
    with pytest.raises(ValueError):
        ready.check(config, Path("c"), Path("n"), Path("e09"), 2048)
    assert not requested


def test_checkpoint_anchor_and_corruption(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Hash checks use tiny files; no pickle deserialization or torch import is necessary."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    ready = import_module("check_b4_ready")
    directory = tmp_path / "checkpoint"
    directory.mkdir()
    weights = directory / "model.joblib"
    weights.write_bytes(b"not-a-pickle")
    manifest = directory / "metadata.json"
    manifest.write_text(
        json.dumps(
            {
                "files": {"model.joblib": sha256(weights)},
                "kind": "sgd",
                "fixture_only": False,
                "split_digest": "unit",
                "compute_budget": {"scope": "cpufull"},
            }
        )
    )
    evidence = tmp_path / "e09.json"
    evidence.write_text(
        json.dumps(
            {
                "fixture_only": False,
                "split_digest": "unit",
                "checkpoint_metadata_sha256": {str(manifest): sha256(manifest)},
            }
        )
    )
    assert ready.checkpoint_ready(directory, "sgd", evidence)["weights_loaded"] is False
    weights.write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        ready.checkpoint_ready(directory, "sgd", evidence)


def test_planning_minimum_and_export_limit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Verify minimal n by checking its predecessor; export never loads corpus for bad options."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    planner = import_module("plan_b4")
    output = planner.run(tmp_path / "results", tmp_path / "plan.md")
    data = json.loads(output.read_text())
    z = data["z"]
    for row in data["targets"]:
        n = row["minimum_completed_independent_inputs_per_technique"]
        assert z / (2 * math.sqrt(n + z * z)) <= row["half_width"]
        assert z / (2 * math.sqrt(n - 1 + z * z)) > row["half_width"]
    assert data["budgets"][1]["post_attempts_upper_bound_per_case"] == 1440
    exporter = import_module("export_lab_inputs")
    for invalid in (0, 31):
        with pytest.raises(ValueError, match="max_inputs"):
            exporter.run(max_inputs=invalid)
    with pytest.raises(ValueError, match="tag"):
        exporter.run(tag="../bad")


def test_get_metadata_rejects_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    """A redirect yields an error after one GET, without forwarding any connection."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    ready = import_module("check_b4_ready")
    requests = []

    class Connection:
        """Minimal bounded HTTP fixture; exposes no POST or redirect mechanism."""

        status = 302

        def request(self, method: str, path: str) -> None:
            """Record only metadata method/path."""
            requests.append((method, path))

        def getresponse(self) -> "Connection":
            """Return a redirect response."""
            return self

        def read(self, limit: int) -> bytes:
            """Return a harmless metadata body."""
            return b"{}"

        def close(self) -> None:
            """Close the in-memory fixture."""

    monkeypatch.setattr(ready, "HTTPConnection", lambda *a, **kw: Connection())
    with pytest.raises(ValueError):
        ready.get_metadata("127.0.0.1", 11434, "/api/tags")
    assert requests == [("GET", "/api/tags")]
    with pytest.raises(ValueError):
        ready.get_metadata("127.0.0.1", 11434, "/api/chat")


def test_export_thirty_and_preserve_prior(monkeypatch: pytest.MonkeyPatch) -> None:
    """A synthetic corpus tests the seeded export cap without reading/downloading real text."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    exporter = import_module("export_lab_inputs")
    config = exporter.load_config("configs/data_source_held_out.yaml")
    monkeypatch.setattr(exporter, "load_config", lambda *a: config)
    rows = [
        SimpleNamespace(source_id=f"unit_{i}", text="unit fixture", label=1, source="unit")
        for i in range(40)
    ]
    monkeypatch.setattr(
        exporter, "load_corpus", lambda *a, **kw: SimpleNamespace(splits=SimpleNamespace(test=rows))
    )

    def metadata(
        settings: object,
        seed: int,
        splits: object,
        budget: dict[str, Any],
        protocol: str,
        scope: str,
    ) -> dict[str, Any]:
        """Keep the export's actual budget without writing a fake scientific split manifest."""
        return {"compute_budget": budget, "fixture_only": True}

    monkeypatch.setattr(exporter, "scientific_metadata", metadata)
    with TemporaryDirectory(dir="data", prefix="pytest_export_") as directory:
        monkeypatch.chdir(directory)
        output = exporter.run(scope="cpufull", max_inputs=30, tag="unit_n30")
        meta = json.loads(output.with_suffix(".metadata.json").read_text())
        assert meta["compute_budget"]["selected_inputs"] == 30
        prior = output.read_bytes()
        with pytest.raises(ValueError, match="fresh --tag"):
            exporter.run(scope="cpufull", max_inputs=30, tag="unit_n30")
        assert output.read_bytes() == prior
        # Leave the temporary directory before Windows attempts to remove it.
        monkeypatch.chdir(Path(__file__).resolve().parents[2])
