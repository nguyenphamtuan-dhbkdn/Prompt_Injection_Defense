"""Offline M14 ASGI plumbing with a real fixture detector and a canned backend."""

import io
from email.message import Message
from importlib import import_module
from pathlib import Path
from typing import Any, cast
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request

from e11_blackbox_lab import run_campaign
from export_lab_inputs import run as export_inputs
from extended_plotting import read_csv
from service_smoke import FixtureClient

from pidefense.attacker.client import LabClient
from pidefense.config import load_config
from pidefense.data.multisource import load_corpus
from pidefense.models.extended import train_sparse
from pidefense.rng import SimRNG
from pidefense.service.app import create_app
from pidefense.service.config import ServiceConfig
from pidefense.service.core import ServiceEngine

TOKEN = "offline-ASGI-fixture-token-never-for-live-use"
ASGIValue = Any


class LocalResponse(io.BytesIO):
    """Context-managed urllib-shaped bytes for an in-process response."""

    status = 200


class ASGIOpener:
    """Adapt installed TestClient to urllib without creating any network sockets."""

    def __init__(self, client: ASGIValue) -> None:
        """Retain only the in-process transport for this fixture run."""
        self.client = client

    def open(self, request: Request, *, timeout: float) -> LocalResponse:
        """Exercise real auth/body/session/guard routing, translating HTTP failures."""
        response = self.client.request(
            request.get_method(),
            urlsplit(request.full_url).path,
            content=request.data,
            headers=dict(request.header_items()),
            follow_redirects=False,
        )
        if response.status_code >= 300:
            raise HTTPError(
                request.full_url, response.status_code, "fixture HTTP error", Message(), None
            )
        return LocalResponse(response.content)


def quick_campaigns(
    query_budget: int = 8, *, output_root: Path = Path("results"), include_rate_limited: bool = True
) -> list[Path]:
    """Compare OFF/ON/rate-limited plumbing; these are never live chatbot results.

    The single training Generator draws from the committed M9 fixture only.
    Campaigns each own a seed/Generator, with identical static plans across B.
    """
    try:
        TestClient = import_module("fastapi.testclient").TestClient
    except ImportError:
        raise ImportError("M14 quick requires the optional service extra") from None
    config = load_config("configs/data_source_held_out.yaml")
    rng = SimRNG.from_config(config)
    corpus = load_corpus(config.data, rng.generator, offline=True, fixture=True)
    detector, _ = train_sparse(corpus.splits.train, corpus.splits.val, rng.generator, kind="sgd")
    input_csv = export_inputs(quick=True)
    outputs = []
    for tag, middleware, rate in (
        ("off", False, 0),
        ("on_classical", True, 0),
        ("on_rate", True, 2),
    ):
        if rate and not include_rate_limited:
            continue
        settings = ServiceConfig(TOKEN, middleware=middleware, requests_per_minute=rate)
        app = create_app(
            settings,
            engine=ServiceEngine(settings, detector, FixtureClient(), 0.5),
            backend_probe=False,
        )
        with TestClient(app) as transport:
            client = LabClient("http://127.0.0.1:8000", TOKEN)
            client._opener = cast(Any, ASGIOpener(transport))
            output = run_campaign(
                client,
                input_csv,
                {
                    "tag": tag,
                    "url": client.url,
                    "gray_box": False,
                    "topology": "in_process_ASGI",
                    "backend": "canned_fixture_not_live",
                    "middleware": middleware,
                    "rate_limit": rate,
                    "output_filter": True,
                },
                tag=tag,
                quick=True,
                query_budget=query_budget,
                output_root=output_root,
            )
            outputs.append(output)
    return outputs


def campaign_errors(paths: list[Path]) -> bool:
    """Return a failing CLI status if any trial has an error, even a rate-limit error."""
    return any(row["status"] == "error" for path in paths for row in read_csv(path))
