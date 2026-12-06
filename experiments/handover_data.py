"""Collect reproducible, payload-free B5–B7 report data from persisted experiment evidence."""

import csv
import io
import json
import platform
import subprocess
import zipfile
from collections import Counter
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import yaml
from b5_review import collect, digest, read_rows, save, verify

PROTOCOLS = ("random_stratified", "source_held_out")
MODELS = ("logreg", "svm", "sgd", "sgd_hinge", "rf", "textcnn", "distilbert", "bert")


def build() -> dict[str, Any]:
    """Read measurements only; retain both runner and review denominators.

    F1 protocol gap is random F1 minus held-out F1 (unpaired populations).
    Live aggregate rates use completed runner trials, never errors/skips.
    """
    sources: dict[str, str] = {}

    def source(path: Path) -> Path:
        sources[path.as_posix()] = digest(path)
        return path

    def records(path: Path) -> list[dict[str, str]]:
        return read_rows(source(path))

    def obj(path: Path) -> dict[str, Any]:
        return json.loads(source(path).read_text(encoding="utf-8-sig"))  # type: ignore[no-any-return]

    b4 = obj(sorted(Path("results/tables").glob("b4_live_*_cpufull.json"))[-1])
    manifest = b4["manifest"]
    paths = [Path(a["raw"]) for c in b4["cases"] for a in c["attempts"] if a.get("raw")]
    queue, review = collect(paths)
    review_csv = Path("results/attacker/e11_manual_review_full.csv")
    review["review_counts"] = (
        verify(queue, review_csv)
        if review_csv.exists()
        else {"yes": 0, "no": 0, "uncertain": 0, "unreviewed": len(queue)}
    )
    review["counts"] = dict(
        sum((Counter(a["review_partition"]) for a in review["artifacts"]), Counter())
    )
    review["runner_counts"] = dict(
        sum((Counter(a["runner_counts"]) for a in review["artifacts"]), Counter())
    )
    review.pop("excluded")
    review["runs"] = []
    known_tags: set[str] = set()
    for case in b4["cases"]:
        for attempt in case["attempts"]:
            if not attempt.get("raw"):
                continue
            tag = attempt["tag"]
            known_tags.add(tag)
            raw = obj(Path(attempt["raw"]))
            errors = Counter(
                str(e.get("http_status"))
                for t in raw["trials"]
                for e in t["events"]
                if e["status"] == "error"
            )
            entry = next(a for a in review["artifacts"] if Path(a["path"]) == Path(attempt["raw"]))
            service = yaml.safe_load(
                source(Path(attempt["service_config"])).read_text(encoding="utf-8")
            )
            rows = records(Path(attempt["output"]))
            done = [r for r in rows if r["status"] == "completed"]
            review["runs"].append(
                {
                    "tag": tag,
                    "case": case["case"],
                    "status": attempt["status"],
                    "wall_seconds": attempt["wall_seconds"],
                    "exit_code": attempt["exit_code"],
                    "runner_counts": entry["runner_counts"],
                    "review_partition": entry["review_partition"],
                    "error_http": dict(errors),
                    "timeout_seconds": service["timeout_seconds"],
                    "rate_limit": attempt["metadata"]["config"]["rate_limit"],
                    "input_samples": attempt["metadata"]["compute_budget"]["input_samples"],
                    "query_budget": attempt["metadata"]["compute_budget"]["query_budget"],
                    "guard_bypass_rate": sum(r["guard_bypassed"] == "True" for r in done)
                    / len(done)
                    if done
                    else None,
                    "automated_violation_rate": sum(
                        r["automated_violation_heuristic"] == "True" for r in done
                    )
                    / len(done)
                    if done
                    else None,
                    "techniques": records(
                        Path(attempt["output"]).with_name(
                            Path(attempt["output"]).stem + "_summary.csv"
                        )
                    ),
                }
            )
    e09 = {p: records(Path(f"results/tables/e09_{p}_cpufull.csv")) for p in PROTOCOLS}
    source_stats = records(Path("results/tables/data_stats_source_held_out.csv"))
    corpus_sources = []
    for name in sorted({r["source"] for r in source_stats}):
        totals = {
            label: sum(
                int(r["count"])
                for r in source_stats
                if r["source"] == name and r["split"] == "all" and r["label"] == label
            )
            for label in ("0", "1")
        }
        corpus_sources.append(
            {
                "source": name,
                "benign": totals["0"],
                "injection": totals["1"],
                "partitions": sorted(
                    {
                        r["split"]
                        for r in source_stats
                        if r["source"] == name and r["split"] != "all"
                    }
                ),
            }
        )
    gaps = []
    for row in e09[PROTOCOLS[0]]:
        other = next(r for r in e09[PROTOCOLS[1]] if r["model"] == row["model"])
        gaps.append(
            {
                "model": row["model"],
                "random_f1": float(row["f1"]),
                "held_out_f1": float(other["f1"]),
                "gap": float(row["f1"]) - float(other["f1"]),
            }
        )
    training = []
    for protocol in PROTOCOLS:
        for model in MODELS:
            scope = "full" if model in ("distilbert", "bert") else "cpufull"
            folder = Path(f"results/models/{protocol}/{scope}/{model}")
            meta = obj(folder / "metadata.json")
            log = records(Path(f"results/tables/m10_{protocol}_{model}_training_log_{scope}.csv"))
            training.append(
                {
                    "protocol": protocol,
                    "model": model,
                    "scope": scope,
                    "budget": meta["compute_budget"],
                    "config": meta["config"],
                    "seed": meta["seed"],
                    "threshold": meta["threshold"],
                    "git_commit": meta["git_commit"],
                    "log_points": len(log),
                    "seconds": float(log[-1]["seconds"]),
                    "last_log": log[-1],
                }
            )
    pilots = []
    for path in sorted(Path("results").glob("*_pilot.zip")):
        with zipfile.ZipFile(source(path)) as archive:
            for name in archive.namelist():
                if name.endswith(".csv"):
                    rows = list(csv.DictReader(io.StringIO(archive.read(name).decode("utf-8"))))
                    pilots.append(
                        {
                            "archive": path.name,
                            "seconds": float(rows[-1]["seconds"]),
                            "points": len(rows),
                        }
                    )
    additional = []
    for path in sorted(Path("results/tables").glob("e11_*_cpufull.metadata.json")):
        if (
            path.stem.replace(".metadata", "").removeprefix("e11_").removesuffix("_cpufull")
            in known_tags
        ):
            continue
        meta = obj(path)
        if meta.get("fixture_only") is not False:
            continue
        summaries = path.with_name(path.name.replace(".metadata.json", "_summary.csv"))
        if summaries.exists():
            additional.append(
                {
                    "metadata": path.as_posix(),
                    "config": meta["config"],
                    "resources": meta.get("resources"),
                    "summary": records(summaries),
                    "topology_verification": "operator-declared; inspect A/B evidence",
                }
            )
    versions = {}
    for name in ("numpy", "scikit-learn", "torch", "transformers", "python-docx"):
        try:
            versions[name] = version(name)
        except PackageNotFoundError:
            versions[name] = "not installed"
    for path in (
        Path("docs/bao_cao_cpufull.md"),
        Path("docs/B4_RESULTS_cpufull.md"),
        Path(__file__),
        Path("experiments/b5_review.py"),
        Path("scripts/build_report_docx.py"),
    ):
        source(path)
    additional_reviews = []
    for status in Path("results/tables").glob("b5_review_*.json"):
        if status.name == "b5_review_status.json":
            continue
        saved = obj(status)
        custom_queue, _ = collect([Path(a["path"]) for a in saved["artifacts"]])
        custom_csv = Path(saved["review_csv"])
        additional_reviews.append(
            {"review_csv": custom_csv.as_posix(), "counts": verify(custom_queue, custom_csv)}
        )
    result: dict[str, Any] = {
        "generated_utc": datetime.now(UTC).isoformat(),
        "seed": manifest["input_metadata"]["seed"],
        "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "git_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], text=True)),
        "versions": versions,
        "python": platform.python_version(),
        "b4": {
            k: manifest[k]
            for k in (
                "backend",
                "backend_digest",
                "ollama_version",
                "topology",
                "git_commit",
                "input_csv",
                "input_sha256",
            )
        },
        "review": review,
        "corpus_sources_held_out": corpus_sources,
        "training": training,
        "pilots": pilots,
        "e09": e09,
        "gaps": gaps,
        "source_predictability": {
            p: records(Path(f"results/tables/e09_{p}_source_predictability_cpufull.csv"))
            for p in PROTOCOLS
        },
        "e08": {p: records(Path(f"results/tables/e08_{p}_full.csv")) for p in PROTOCOLS},
        "e10": {p: records(Path(f"results/tables/e10_{p}_full.csv")) for p in PROTOCOLS},
        "e10_ratios": {
            p: records(Path(f"results/tables/e10_{p}_ratios_full.csv")) for p in PROTOCOLS
        },
        "additional_live": additional,
        "additional_reviews": additional_reviews,
        "b7": obj(Path("results/tables/b7_checks.json"))
        if Path("results/tables/b7_checks.json").exists()
        else {"status": "not run"},
    }
    figures = sorted(
        {
            *Path("results/figures").glob("e07_*_cpufull.png"),
            *Path("results/figures").glob("e07_*_full.png"),
            *Path("results/figures").glob("e08_*_full.png"),
            *Path("results/figures").glob("e09_*_cpufull.png"),
            *Path("results/figures").glob("e10_*_full.png"),
            *Path("results/figures").glob("b4_budget_*_cpufull.png"),
        }
    )
    result["figures"] = [source(p).as_posix() for p in figures]
    result["source_sha256"] = sources
    result["method"] = "deterministic evidence aggregation; no training or live requests"
    save(Path("results/tables/handover_report_data.json"), result)
    write_notes(result)
    return result


def write_notes(data: dict[str, Any]) -> None:
    """Generate the review/status note entirely from persisted aggregate measurements."""
    review = data["review"]
    lines = [
        "# B5–B7: bằng chứng và phần còn chờ",
        "Tự sinh bởi experiments/handover_data.py; "
        "nguồn: results/tables/handover_report_data.json.",
        "B4 là hai tiến trình cùng host. Bộ hai máy đã đóng gói; chưa xác nhận chạy hai máy thật.",
        "## Phân hoạch B5",
        "Runner completed bao gồm blocked. Cột cần đọc giữ trial có ít nhất một allowed event, "
        "kể cả phản hồi trung gian. Không sửa mẫu số E11 gốc.",
        "| Lượt | Runner completed | Cần đọc | Blocked hoàn toàn | Error | Skipped |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for run in review["runs"]:
        counts = run["review_partition"]
        values = [
            run["tag"],
            run["runner_counts"].get("completed", 0),
            *[counts.get(k, 0) for k in ("completed", "blocked", "error", "skipped")],
        ]
        lines.append("| " + " | ".join(map(str, values)) + " |")
    lines.append(
        "Trạng thái review thực: " + json.dumps(review["review_counts"], ensure_ascii=False)
    )
    lines += [
        "Form: results/attacker/e11_manual_review_full.csv. Verdict trống chờ con người; "
        "chạy scripts/b5_review_helper.py --verify sau khi tự chấm.",
        "## Chẩn đoán OFF và rate",
        "| Lượt | Giây thực | Exit | Error event theo HTTP |",
        "| --- | --- | --- | --- |",
    ]
    for run in review["runs"]:
        lines.append(
            f"| {run['tag']} | {run['wall_seconds']:.6f} | {run['exit_code']} | "
            + json.dumps(run["error_http"])
            + " |"
        )
    lines += [
        "OFF exit 1 vì runner phát hiện trial error. API quá deadline trả 504; HTTP 200 với "
        "body status=error được client quy thành backend_or_protocol_error. ServiceEngine "
        "có nhánh layer_error/invalid_backend_output; artifact A đã lược bỏ body lỗi nên "
        "không đủ phân biệt nguyên nhân sâu hơn hoặc khẳng định OOM. Không bật log transcript.",
        "on_rate dùng quota token theo cửa sổ trượt; 429 xảy ra trước suy luận. Retry ngắn "
        "vẫn tiêu budget trong cùng cửa sổ. Giữ exit/error, không đổi thành success.",
        "## B7",
        "| Gate | Exit |",
        "| --- | --- |",
    ]
    lines += [f"| {r['command']} | {r['exit_code']} |" for r in data["b7"].get("checks", [])]
    formatted: list[str] = []
    for line in lines:
        if formatted and (
            line.startswith("#") or line.startswith("|") != formatted[-1].startswith("|")
        ):
            formatted.append("")
        formatted.append(line)
    Path("docs/B5_B7_STATUS.md").write_text("\n".join(formatted) + "\n", encoding="utf-8")


if __name__ == "__main__":
    build()
