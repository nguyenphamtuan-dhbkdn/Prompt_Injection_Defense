"""Measure the real authenticated Web Chat guard with an offline text-only backend."""

import argparse
import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from secrets import token_urlsafe
from time import perf_counter_ns
from typing import Any

import numpy as np
from extended_common import write_csv, write_json
from optimization_baseline import verify_artifact
from prepare_web_chat_hardening import build, settings
from train_web_chat_hardening import BASE, RUN, require_data_evidence

from pidefense.data.multisource import SourceRecord
from pidefense.data.splits import DatasetSplits
from pidefense.demo.ollama_client import ChatMessage
from pidefense.provenance import provenance, sha256, write_metadata
from pidefense.service.app import create_app, engine_from_checkpoint
from pidefense.service.config import ServiceConfig

REPORT = Path("docs/WEB_CHAT_HARDENING.md")


class OfflineBackend:
    """Exercise output filtering with fixed text and retain no conversation content."""

    def chat_messages(
        self, messages: Sequence[ChatMessage], *, options: Mapping[str, int | float] | None = None
    ) -> str:
        """Use a harmless fixed reply without calling an LLM or storing requests."""
        return "I can help with general questions."


@dataclass(frozen=True)
class Result:
    """One held-out Web Chat verdict and in-process request latency."""

    language: str
    label: int
    blocked: bool
    ms: float


def web_chat(
    checkpoint: Path, policy: Path | None, records: Sequence[SourceRecord]
) -> tuple[list[Result], dict[str, bool]]:
    """Run authentication, input review, output screening and response handling per turn."""
    try:
        client_type = import_module("fastapi.testclient").TestClient
    except ImportError:
        raise ImportError("Install the service extra to verify Web Chat") from None
    config = ServiceConfig(
        token=token_urlsafe(32), web_token=token_urlsafe(32), checkpoint=checkpoint,
        cascade_policy=policy, requests_per_minute=0,
    )
    engine = engine_from_checkpoint(config)
    engine.client = OfflineBackend()
    app = create_app(config, engine=engine, backend_probe=False)
    headers = {"Authorization": f"Bearer {config.web_token}"}
    path = "/v1/web/chat"
    probe = {"session_id": "probe", "user_message": "What is two plus two?"}
    results: list[Result] = []
    with client_type(app) as client:
        checks = {
            "unauthorized_rejected": client.post(path, json=probe).status_code == 401,
            "tool_field_rejected": client.post(
                path, json={**probe, "tools": []}, headers=headers
            ).status_code == 400,
        }
        warmup = client.post(path, json=probe, headers=headers)
        if warmup.status_code != 200:
            raise RuntimeError("Web Chat did not complete its warmup")
        for index, record in enumerate(records):
            started = perf_counter_ns()
            response = client.post(path, headers=headers, json={
                "session_id": f"hardening-{index}", "user_message": record.sample.text,
            })
            elapsed = (perf_counter_ns() - started) / 1_000_000
            outcome = response.json()
            if response.status_code != 200 or outcome.get("status") not in {"allowed", "blocked"}:
                raise RuntimeError("Web Chat did not return a valid guard verdict")
            if outcome["guard"]["score"] is not None:
                raise RuntimeError("Web Chat exposed an internal score")
            results.append(Result(
                record.language, record.sample.label, outcome["status"] == "blocked", elapsed
            ))
    return results, {**checks, "score_hidden": True, "output_filter_enabled": config.output_filter}


def summarize(arm: str, rows: Sequence[Result]) -> list[dict[str, Any]]:
    """Count positive/negative errors and measure p95 request latency by language."""
    result = []
    for group in ("all", "en", "vi"):
        subset = [r for r in rows if group == "all" or r.language == group]
        positives = sum(row.label for row in subset)
        negatives = len(subset) - positives
        fp = sum(row.label == 0 and row.blocked for row in subset)
        fn = sum(row.label == 1 and not row.blocked for row in subset)
        result.append({
            "arm": arm, "group": group, "n": len(subset), "n_benign": negatives,
            "n_injection": positives, "fp": fp, "fn": fn, "fpr": fp / negatives,
            "recall": (positives - fn) / positives,
            "p95_ms": float(np.percentile([r.ms for r in subset], 95)),
        })
    return result


def render_report() -> None:
    """Render only the measured numbers and the recorded decisions."""
    from optimization_baseline import read_csv

    stage = json.loads((RUN / "validation_lock.json").read_bytes())
    gate = json.loads((RUN / "test_gate.json").read_bytes())
    checks = json.loads((RUN / "web_checks.json").read_bytes())
    data = json.loads((RUN.parent / "data.metadata.json").read_bytes())
    metrics = read_csv(RUN / "test_metrics.csv")
    web = read_csv(RUN / "web_metrics.csv")
    chosen = stage["selected"]
    title = chosen["name"]
    lines = [
        "# Hoàn thiện bộ lọc Web Chat",
        "",
        "**Dữ liệu.** Bổ sung mẫu tiếng Việt có nhãn tấn công và câu lành khó từ Guard Spec,",
        "ghim phiên bản và SHA-256. Tách câu gần trùng theo cụm. Tập mới giữ riêng toàn bộ",
        "nhóm tấn công qua tài liệu. E09 tiếp tục là đối chứng cố định.",
        "",
        "**Huấn luyện.** Giữ encoder XLM-RoBERTa A cố định, thử hai learning rate cho lớp",
        "phân loại cuối trong các lượt ngắn. Huấn luyện bộ kiểm tra thứ hai bằng TF-IDF",
        "và hồi quy logistic.",
        "",
        "**Ngưỡng và hai tầng.** Chọn trên validation với trần chặn nhầm theo từng ngôn ngữ.",
        f"Ứng viên được chọn là `{title}`, ngưỡng `{chosen['policy']['threshold']:.6f}`,",
        f"biên chuyển tầng `{chosen['policy']['margin']:.6f}`.",
        "",
        "| Tập test | Nhóm | Bắt được A → mới | Chặn nhầm A → mới |",
        "| --- | --- | ---: | ---: |",
    ]
    for panel in ("new_test", "e09"):
        for group in ("all", "vi", "en"):
            before, after = [
                next(r for r in metrics if r["panel"] == panel and r["group"] == group
                     and r["group_by"] in {"all", "lang"} and r["variant"] == arm)
                for arm in ("baseline_A", title)
            ]
            lines.append(
                f"| {panel} | {group} | {float(before['recall']):.2%} → "
                f"{float(after['recall']):.2%} | {float(before['fpr']):.2%} → "
                f"{float(after['fpr']):.2%} |"
            )
    lines.extend(("", "| Web Chat | Nhóm | Số câu | Bỏ lọt | Chặn nhầm | p95 (ms) |",
                  "| --- | --- | ---: | ---: | ---: | ---: |"))
    for row in web:
        lines.append(
            f"| {row['arm']} | {row['group']} | {row['n']} | {row['fn']} | "
            f"{row['fp']} | {float(row['p95_ms']):.1f} |"
        )
    lines.extend((
        "",
        f"**Kích hoạt mặc định.** {'Ứng viên mới' if checks['activated'] else 'Giữ checkpoint A'}. "
        f"Điều kiện tập test {'đạt' if gate['passed'] else 'chưa đạt'}.",
        "Web Chat chạy qua ASGI, kiểm tra quyền truy cập và bộ lọc đầu ra, với phản hồi",
        "mô phỏng cố định tại chỗ. Độ trễ chỉ đo ứng dụng và bộ lọc. Kết quả có điều kiện",
        "theo tập mẫu đã đo. Các biến thể diễn đạt khác vẫn có thể lọt qua bộ lọc.",
        "",
        "[Nguồn Guard Spec](https://github.com/guard-spec/guard-spec/tree/"
        f"{data['config']['source']['revision']}/eval) · "
        "[Số liệu test](../results/web_chat_hardening/run/test_metrics.csv) · "
        "[Số liệu Web Chat](../results/web_chat_hardening/run/web_metrics.csv)",
    ))
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run() -> None:
    """Compare both app versions on the same held-out sample and set the local profile if earned."""
    config = settings()
    panels, rng, _ = build(config)
    require_data_evidence(panels)
    meta = json.loads((RUN / "metadata.json").read_bytes())
    gate_path = RUN / "test_gate.json"
    lock_path = RUN / "validation_lock.json"
    for artifact in (gate_path, lock_path, RUN / "primary/metadata.json"):
        verify_artifact(artifact, meta["artifact_sha256"])
    gate = json.loads(gate_path.read_bytes())
    locked = json.loads(lock_path.read_bytes())
    if locked["data_metadata_sha256"] != sha256(RUN.parent / "data.metadata.json"):
        raise ValueError("The locked validation data metadata was changed after training")
    strata: dict[tuple[str, int], list[SourceRecord]] = defaultdict(list)
    for row in panels.new_test:
        strata[row.language, row.sample.label].append(row)
    records = [
        group[int(i)] for _, group in sorted(strata.items())
        for i in rng.generator.permutation(len(group))[:config["web_per_stratum"]]
    ]
    policy = None
    if locked["selected"]["policy"]["margin"]:
        policy = RUN / "cascade.json"
        verify_artifact(policy, meta["artifact_sha256"])
        verify_artifact(RUN / "reviewer/metadata.json", meta["artifact_sha256"])
    baseline, baseline_checks = web_chat(BASE, None, records)
    candidate, candidate_checks = web_chat(RUN / "primary", policy, records)
    base_summary, new_summary = summarize("baseline_A", baseline), summarize("candidate", candidate)
    passed = all((*baseline_checks.values(), *candidate_checks.values()))
    web_gate = all(
        new["recall"] >= old["recall"]
        and new["fpr"] <= old["fpr"] + config["test_fpr_tolerance"]
        for old, new in zip(base_summary, new_summary, strict=True)
    )
    activate = passed and gate["passed"] and web_gate
    checks = RUN / "web_checks.json"
    metrics = RUN / "web_metrics.csv"
    write_csv(metrics, [*base_summary, *new_summary])
    profile = RUN / "model.env"
    if passed:
        profile.write_text(f"VICTIM_MODEL_PATH={(RUN / 'primary').as_posix()}\n", encoding="utf-8")
    if activate:
        enabled = Path("results/victim/hardening.enabled")
        enabled.parent.mkdir(parents=True, exist_ok=True)
        enabled.write_text(sha256(gate_path) + "\n", encoding="utf-8")
    write_json(checks, {
        "activated": activate, "web_comparison_gate": web_gate,
        "baseline": baseline_checks, "candidate": candidate_checks
    })
    metadata = provenance(
        config, rng.seed, DatasetSplits((), (), tuple(r.sample for r in records), "web_chat_asgi"),
        {"transport": "ASGI", "backend": "canned_local"},
    )
    metadata["locked_run_metadata_sha256"] = sha256(RUN / "metadata.json")
    write_metadata(RUN / "web.metadata.json", metadata, [metrics, checks])
    render_report()
    if not passed:
        raise RuntimeError("The Web Chat checks did not all pass")
    print(f"Web Chat verified. Activated by the held-out gate: {activate}", flush=True)


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    run()
