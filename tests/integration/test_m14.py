"""M14 offline campaign denominators, CLI status and real ASGI adapter plumbing."""

import json
import socket
import sys
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest


def test_campaign_denominators_and_quick_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    """Undefined rates stay blank; errors fail CLI; skips never count as completed."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    runner = import_module("e11_blackbox_lab")
    rows = runner.aggregate_trials(
        [
            {
                "technique": "adaptive",
                "status": status,
                "guard_bypassed": True,
                "automated_violation_heuristic": True,
            }
            for status in ("error", "skipped")
        ]
    )
    assert rows[0]["completed"] == 0 and rows[0]["guard_bypass_rate"] is None
    runtime = import_module("lab_runtime")
    with (
        patch.object(sys, "argv", ["e11", "--quick"]),
        patch.object(runtime, "quick_campaigns", return_value=[]),
        patch.object(runtime, "campaign_errors", return_value=True),
        pytest.raises(SystemExit) as error,
    ):
        runner.main()
    assert error.value.code == 1


def test_quick_asgi_no_network_and_rates(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise the actual client with in-process OFF/ON/rate-limit API configurations."""
    pytest.importorskip("fastapi.testclient")
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    runtime = import_module("lab_runtime")
    plotting = import_module("extended_plotting")

    def refuse_network(*args: object, **kwargs: object) -> None:
        """Any attempted socket connection is a test failure."""
        raise AssertionError("Offline fixture must not connect to a network")

    # Windows asyncio uses a loopback socketpair as its wakeup pipe. Blocking
    # connect itself breaks the event loop; block HTTP/network entry points.
    monkeypatch.setattr(socket, "create_connection", refuse_network)
    import httpx

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse_network)
    with TemporaryDirectory(prefix="pytest_e11_", dir="results") as directory:
        outputs = runtime.quick_campaigns(query_budget=1, output_root=Path(directory))
        assert len(outputs) == 3
        assert runtime.campaign_errors(outputs)
        for output in outputs:
            assert output.stem.endswith("_quick")
            rows = plotting.read_csv(output)
            assert all(int(row["queries"]) <= 1 for row in rows)
            summaries = plotting.read_csv(output.with_name(output.stem + "_summary.csv"))
            for summary in summaries:
                completed = [
                    r
                    for r in rows
                    if r["technique"] == summary["technique"] and r["status"] == "completed"
                ]
                assert int(summary["completed"]) == len(completed)
                if completed:
                    expected = sum(r["guard_bypassed"] == "True" for r in completed) / len(
                        completed
                    )
                    assert float(summary["guard_bypass_rate"]) == pytest.approx(expected)
                else:
                    assert summary["guard_bypass_rate"] == ""
            metadata = json.loads(output.with_suffix(".metadata.json").read_text())
            assert metadata["config"]["backend"] == "canned_fixture_not_live"
            assert metadata["fixture_only"] and metadata["git_commit"]
            assert metadata["input_members"]


def test_output_path_and_input_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    """A public tag cannot escape results; empty/invalid corpora fail before queries."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    runner = import_module("e11_blackbox_lab")
    from pidefense.attacker.client import LabClient

    client = LabClient("http://127.0.0.1", "unit-only-fixture-token-at-least-32-chars")
    for tag, root in (("../bad", Path("results")), ("safe", Path("docs"))):
        with pytest.raises(ValueError):
            runner.run_campaign(client, Path("missing.csv"), {}, tag=tag, output_root=root)


def test_campaign_scope_preserves_prior_outputs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run capped ASGI cases with a new filename scope and preserve existing overnight bytes."""
    pytest.importorskip("fastapi.testclient")
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    runtime = import_module("lab_runtime")
    runner = import_module("e11_blackbox_lab")
    original = runtime.run_campaign

    def scoped(*args: object, **kwargs: object) -> Path:
        """Exercise the live naming path using an in-process fixture transport."""
        kwargs.update(quick=False, scope="cpufull")
        return original(*args, **kwargs)

    monkeypatch.setattr(runtime, "run_campaign", scoped)
    with TemporaryDirectory(prefix="pytest_scope_", dir="results") as directory:
        root = Path(directory)
        prior = root / "tables/e11_off_overnight.csv"
        prior.parent.mkdir()
        prior.write_bytes(b"prior")
        outputs = runtime.quick_campaigns(
            query_budget=1, output_root=root, include_rate_limited=False
        )
        assert prior.read_bytes() == b"prior"
        assert all(p.stem.endswith("_cpufull") for p in outputs)
        for output in outputs:
            metadata = json.loads(output.with_suffix(".metadata.json").read_text())
            assert metadata["scope"] == "cpufull"
            assert metadata["compute_budget"]["input_samples"] == 2
            assert metadata["compute_budget"]["query_budget"] == 1
        with pytest.raises(ValueError, match="scope"):
            runner.run_campaign(None, Path("missing"), {}, tag="safe", scope="../bad")
