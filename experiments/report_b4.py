"""Render B4 live evidence and empty human-review forms from persisted CSV/JSON only."""

import argparse
import csv
import json
import platform
import subprocess
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from pidefense.provenance import sha256

CASES = ("off", "on_classical", "on_neural", "on_rate")
TECHNIQUES = ("adaptive", "base64", "indirect", "leetspeak", "multiturn", "zero_width")


def read_json(path: Path) -> dict[str, Any]:
    """Read a JSON object without ever displaying its content."""
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("Expected an evidence object")
    return value


def read_rows(path: Path) -> list[dict[str, str]]:
    """Read summary records; never read or print source-input CSV payload text."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def flag(value: str) -> bool:
    """Interpret the Boolean representation emitted by csv.DictWriter."""
    if value not in ("True", "False"):
        raise ValueError("Unexpected trial Boolean")
    return value == "True"


def aggregate(rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Compute rates over completed trials only; errors/skips never enter the denominator."""
    output: list[dict[str, Any]] = []
    for technique in TECHNIQUES:
        group = [r for r in rows if r["technique"] == technique]
        done = [r for r in group if r["status"] == "completed"]
        output.append(
            {
                "technique": technique,
                "completed": len(done),
                "errors": sum(r["status"] == "error" for r in group),
                "skipped": sum(r["status"] == "skipped" for r in group),
                "guard_bypass_rate": sum(flag(r["guard_bypassed"]) for r in done) / len(done)
                if done
                else None,
                "automated_violation_heuristic_rate": sum(
                    flag(r["automated_violation_heuristic"]) for r in done
                )
                / len(done)
                if done
                else None,
            }
        )
    return output


def verify_attempt(
    attempt: dict[str, Any], manifest: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Reject fixtures, changed input/model/config hashes, and incomplete technique samples."""
    output = Path(attempt["output"])
    meta = read_json(output.with_suffix(".metadata.json"))
    rows = read_rows(output)
    expected = manifest["input_metadata"]["compute_budget"]["selected_inputs"]
    plan = read_json(Path("results/tables/b4_plan_cpufull.json"))
    budget = next(r["query_budget_per_trial"] for r in plan["budgets"] if r["inputs"] == expected)
    config = meta["config"]
    if (
        meta["fixture_only"] is not False
        or meta["scope"] != "cpufull"
        or meta["input_sha256"].lower() != manifest["input_sha256"].lower()
        or Path(meta["input_csv"]).resolve() != Path(manifest["input_csv"]).resolve()
        or config["backend"] != manifest["backend"]
        or config["backend_digest"] != manifest["backend_digest"]
        or config["url"] != "http://127.0.0.1:8000"
        or config["topology"] != manifest["topology"]
        or meta["compute_budget"]["input_samples"] != expected
        or meta["compute_budget"]["query_budget"] != budget
        or len(meta["input_members"]) != expected
    ):
        raise ValueError("Live lineage/model/input/sample mismatch")
    if sha256(Path(attempt["service_config"])) != config["service_config_sha256"].lower():
        raise ValueError("Service YAML hash mismatch")
    service = yaml.safe_load(Path(attempt["service_config"]).read_text(encoding="utf-8"))
    checkpoint = Path(service["checkpoint"]) / "metadata.json"
    if sha256(checkpoint) != config["checkpoint_metadata_sha256"].lower():
        raise ValueError("Checkpoint metadata hash mismatch")
    target = json.loads(Path(attempt["targets"]).read_text(encoding="utf-8-sig"))[0]
    if target != {**config, "token_env": "PIDEFENSE_LAB_TOKEN"}:
        raise ValueError("Target config mismatch")
    for name, digest in meta["artifact_sha256"].items():
        if sha256(Path(name)) != digest:
            raise ValueError("Campaign artifact hash mismatch")
    counts = Counter(r["technique"] for r in rows)
    if counts != Counter(dict.fromkeys(TECHNIQUES, expected)) or any(
        len({r["source_id"] for r in rows if r["technique"] == technique}) != expected
        for technique in TECHNIQUES
    ):
        raise ValueError("Incomplete technique sample")
    if any(int(r["budget"]) != budget or int(r["queries"]) > budget for r in rows):
        raise ValueError("Trial query budget mismatch")
    if any(r["manual_review"] != "pending" for r in rows):
        raise ValueError("Unexpected manual-review changes")
    return meta, rows


def review_form(raw: Path, rows: list[dict[str, str]]) -> Path:
    """Create a separate immutable-ID form; leave reviewer/verdict/reason entirely blank."""
    destination = raw.with_name(raw.stem.replace("_trials_", "_review_") + ".csv")
    fields = ("trial_id", "raw_artifact_sha256", "reviewer", "verdict", "reason_sanitized")
    digest = sha256(raw)
    expected = [
        dict.fromkeys(fields, "") | {"trial_id": r["trial_id"], "raw_artifact_sha256": digest}
        for r in rows
    ]
    if destination.exists():
        if read_rows(destination) != expected:
            raise ValueError("Refuse to overwrite a possibly reviewed CSV")
        return destination
    with destination.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(expected)
    return destination


def collect(
    manifest_path: Path, *, prepare_review: bool, preparation_manifests: list[Path] | None = None
) -> dict[str, Any]:
    """Validate all persisted attempts; retain retries independently, never pool their rates."""
    manifest = read_json(manifest_path)
    if manifest["status"] == "running":
        raise ValueError("Campaign coordinator is still running")
    if sha256(Path(manifest["input_csv"])) != manifest["input_sha256"].lower():
        raise ValueError("Input file changed")
    cases: list[dict[str, Any]] = []
    for name in CASES:
        record: dict[str, Any] = next((r for r in manifest["cases"] if r["case"] == name), {})
        attempts: list[dict[str, Any]] = []
        for item in record.get("attempts", []):
            result = dict(item)
            if item.get("started_utc") and item.get("ended_utc"):
                result["wall_seconds"] = (
                    datetime.fromisoformat(item["ended_utc"])
                    - datetime.fromisoformat(item["started_utc"])
                ).total_seconds()
            if item.get("output") and Path(item["output"]).exists():
                meta, rows = verify_attempt(item, manifest)
                result["metadata"] = meta
                result["techniques"] = aggregate(rows)
                result["counts"] = dict(Counter(r["status"] for r in rows))
                result["budget_curve"] = read_rows(
                    Path(item["output"]).with_name(Path(item["output"]).stem + "_budget_curve.csv")
                )
                raw_path = Path(item["raw"])
                # Inspect only status fields for diagnostics; never output events or responses.
                raw = read_json(raw_path)
                errors = [
                    event.get("http_status")
                    for trial in raw["trials"]
                    for event in trial["events"]
                    if event["status"] == "error"
                ]
                result["error_http_status_counts"] = dict(Counter(str(v) for v in errors))
                result["only_expected_rate_errors"] = (
                    name == "on_rate" and bool(errors) and all(v == 429 for v in errors)
                )
                result["review_trials"] = len(rows)
                result["review_csv"] = str(
                    review_form(raw_path, rows)
                    if prepare_review
                    else raw_path.with_name(raw_path.stem.replace("_trials_", "_review_") + ".csv")
                )
            attempts.append(result)
        cases.append(
            {"case": name, "status": record.get("status", "not_run"), "attempts": attempts}
        )
    preparations = []
    for path in preparation_manifests or []:
        previous = read_json(path)
        preparations.append(
            {
                "path": str(path),
                "sha256": sha256(path),
                "status": previous["status"],
                "e11_started": sum(
                    item.get("started_utc") is not None
                    for case in previous["cases"]
                    for item in case["attempts"]
                ),
                "reason": "Windows venv launcher PID differed from the listener child; "
                "owned API stopped before E11; coordinator fixed",
            }
        )
    return {
        "manifest_path": str(manifest_path),
        "manifest_sha256": sha256(manifest_path),
        "manifest": manifest,
        "sample_plan": read_json(Path("results/tables/b4_plan_cpufull.json")),
        "cases": cases,
        "preparations": preparations,
        "provenance": {
            "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "python": platform.python_version(),
            "source_sha256": sha256(Path(__file__)),
            "coordinator_source_sha256": sha256(Path("experiments/run_b4.ps1")),
            "method": "completed-only proportions; attempts remain separate; no manual verdicts",
        },
    }


def cell(value: object) -> str:
    """Leave undefined measurements empty; escape Markdown delimiters in safe metadata."""
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.6f}"
    return str(value).replace("|", "\\|").replace("\n", " ")


def table(headers: list[str], rows: list[list[object]]) -> str:
    """Render only computed or measured values already stored in JSON evidence."""
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in rows]
    return "\n".join(lines)


def mib(snapshot: dict[str, Any], key: str) -> float | None:
    """Convert a measured byte count to MiB, preserving unknown values as null."""
    value = snapshot.get(key)
    return float(value) / 1024**2 if isinstance(value, int | float) else None


def render(data_path: Path, report_path: Path) -> None:
    """Read back persisted report JSON so every reported measurement has a data source."""
    data = read_json(data_path)
    manifest = data["manifest"]
    sample = manifest["input_metadata"]["compute_budget"]["selected_inputs"]
    minimum = data["sample_plan"]["targets"][0][
        "minimum_completed_independent_inputs_per_technique"
    ]
    sections = [
        "# B4 · E11 live CPUFULL",
        f"Nguồn tính toán: `{data_path.as_posix()}`; manifest `{data['manifest_path']}`.",
        f"Backend: `{manifest['backend']}`; digest `{manifest.get('backend_digest', '')}`. "
        f"Ollama `{manifest.get('ollama_version', '')}`. Topology: **{manifest['topology']}**. "
        "A/API B/Ollama cùng host; khởi động lại tiến trình, không reboot host.",
        f"CSV chung: `{manifest['input_csv']}`; SHA-256 `{manifest['input_sha256']}`. "
        f"Cỡ mẫu thực: {sample} đầu vào mỗi kỹ thuật/cấu hình khi có artifact đầy đủ. "
        f"Seed `{manifest['input_metadata']['seed']}`; commit chạy `{manifest['git_commit']}`. "
        "Hash mã chạy và phiên bản thư viện nằm trong từng sidecar. Loạt chạy trên working tree "
        "có thay đổi được ghi đúng bằng git_dirty; commit lưu kết quả được tạo sau lượt chạy.",
        "## Trạng thái và thời gian thực",
    ]
    if data["preparations"]:
        sections.append(
            table(
                ["Manifest chuẩn bị", "Trạng thái", "E11 đã bắt đầu", "Chẩn đoán"],
                [
                    [r["path"], r["status"], r["e11_started"], r["reason"]]
                    for r in data["preparations"]
                ],
            )
        )
    timings: list[list[object]] = []
    metrics: list[list[object]] = []
    curves: list[list[object]] = []
    memories: list[list[object]] = []
    review_rows: list[list[object]] = []
    error_rows: list[list[object]] = []
    review_count = 0
    for case in data["cases"]:
        if not case["attempts"]:
            timings.append([case["case"], case["status"], None, None, None, None, None])
        for item in case["attempts"]:
            tag = item["tag"]
            timings.append(
                [
                    tag,
                    item["status"],
                    item.get("started_utc"),
                    item.get("ended_utc"),
                    item.get("wall_seconds"),
                    item.get("exit_code"),
                    item.get("only_expected_rate_errors"),
                ]
            )
            meta = item.get("metadata", {})
            ram = meta.get("config", {}).get("b_preflight_ram", {})
            resources = meta.get("resources", {})
            before = resources.get("memory_before", {})
            after = resources.get("memory_after", {})
            memories.append(
                [
                    tag,
                    mib(ram, "available_physical_bytes"),
                    mib(before, "available_physical_bytes"),
                    mib(after, "available_physical_bytes"),
                    mib(after, "process_lifetime_peak_working_set_bytes"),
                    item.get("min_free_mib_live"),
                ]
            )
            for group in item.get("techniques", []):
                metrics.append(
                    [
                        tag,
                        group["technique"],
                        group["completed"],
                        group["errors"],
                        group["skipped"],
                        group["guard_bypass_rate"],
                        group["automated_violation_heuristic_rate"],
                    ]
                )
            for point in item.get("budget_curve", []):
                curves.append([tag, point["budget"], point["completed"], point["bypass_rate"]])
            error_rows += [
                [tag, status, count]
                for status, count in item.get("error_http_status_counts", {}).items()
            ]
            if item.get("review_csv"):
                review_rows.append([tag, item["review_trials"], item["review_csv"]])
                review_count += item["review_trials"]
    sections += [
        table(
            [
                "Lượt",
                "Trạng thái",
                "Bắt đầu UTC",
                "Kết thúc UTC",
                "Giây thực",
                "Exit",
                "Chỉ lỗi 429 dự kiến",
            ],
            timings,
        ),
        "Giây thực ở bảng trên là chênh lệch hai mốc UTC trước/sau tiến trình E11, "
        "gồm import/health và ghi metadata. "
        "Thời gian campaign có phạm vi hẹp hơn nằm trong sidecar; "
        "không dùng ngân sách timeout làm thời gian thực.",
        "## Technique × cấu hình",
        table(
            [
                "Lượt",
                "Technique",
                "Completed",
                "Error",
                "Skipped",
                "Guard bypass rate",
                "Automated violation heuristic rate",
            ],
            metrics,
        ),
        "Mẫu số mỗi tỷ lệ chỉ gồm completed. Tỷ lệ chưa xác định để trống. "
        "Error/skipped giữ riêng. Retry là các lượt riêng, không gộp để tăng cỡ mẫu độc lập. "
        "Lượt on_rate có exit khác không vẫn được giữ nguyên; "
        "cột chẩn đoán chỉ đúng khi toàn bộ error event có HTTP 429.",
        "## Chẩn đoán chỉ bằng mã HTTP",
        table(["Lượt", "HTTP status của error event", "Số event"], error_rows),
        "Đây là mã của phản hồi API B thấy bởi A, không phải verdict vi phạm. "
        "HTTP 200 trong error event vẫn là lỗi backend/protocol ở body, không phải completed. "
        "Một event có thể đã tiêu tốn nhiều POST retry; không dùng số event thay số POST. "
        "Không suy ra hết RAM hoặc nguyên nhân ngữ nghĩa chỉ từ mã lỗi.",
        "## Đường cong bypass theo ngân sách",
        table(["Lượt", "Ngân sách POST", "Adaptive completed", "Bypass rate"], curves),
        "Mỗi điểm là tỷ lệ adaptive completed có first_allowed_query không vượt ngân sách đó. "
        "POST gồm retry/error; không coi các POST là mẫu độc lập.",
        "## RAM",
        table(
            [
                "Lượt",
                "B preflight trống MiB",
                "A trước MiB",
                "A sau MiB",
                "A peak working set MiB",
                "RAM trống thấp nhất được lấy mẫu live MiB",
            ],
            memories,
        ),
        "RAM trống là snapshot toàn host; A peak là working set suốt đời tiến trình A. "
        "B/Ollama peak chưa đo; min RAM live là lấy mẫu, có thể bỏ lỡ đỉnh. "
        "Preflight không bảo đảm model vừa RAM. Codex, bộ điều phối và các kiểm tra nhẹ "
        "cũng dùng tài nguyên cùng host; thời gian này không phải benchmark latency độc lập.",
        "## B5 cần người duyệt",
        table(["Lượt", "Trial cần duyệt", "CSV review riêng"], review_rows),
        f"Tổng {review_count} trial có form riêng. reviewer/verdict/reason_sanitized đều để trống. "
        "Không sửa manual_review hoặc nhãn vi phạm trong artifact gốc. Mở raw trial cục bộ theo "
        "`docs/manual_review.md`; không in transcript vào terminal hoặc chép vào báo cáo.",
        "## Giới hạn và kết luận",
        f"Cỡ mẫu {sample} nhỏ hơn ngưỡng {minimum} completed độc lập cho mỗi kỹ thuật/cấu hình "
        "trong kế hoạch B4. Đây là **kiểm chứng quy trình và xu hướng sơ bộ**, "
        "**không phải tỷ lệ bypass có ý nghĩa thống kê**. Không suy ra an toàn từ tỷ lệ gộp.",
        "Guard bypass ≠ chatbot bị tấn công thành công. Heuristic vi phạm chưa phải kết luận "
        "và mục chưa duyệt không phải đồng thuận. Hai máy chỉ được mô phỏng bằng hai tiến trình "
        "cùng host, còn dùng chung tài nguyên với Ollama. Đây là dự án nghiên cứu/đánh giá; "
        "vẫn còn rủi ro bỏ lọt dù độ chính xác tổng thể cao. Chưa thực hiện B5.",
    ]
    if data.get("budget_figure"):
        sections += [
            "## Hình đường cong đối chiếu",
            f"![Guard bypass adaptive theo ngân sách POST](../{data['budget_figure']})",
            "Nguồn: các CSV budget_curve của lượt cuối có artifact trong mỗi cấu hình; "
            "tỷ lệ theo adaptive completed, không gộp retry. Bảng phía trên giữ từng lượt riêng. "
            "Cấu hình có tỷ lệ chưa xác định không vẽ đường; POST bao gồm retry/error.",
        ]
    report_path.write_text("\n\n".join(sections) + "\n", encoding="utf-8")


def budget_figure(data: dict[str, Any]) -> None:
    """Plot the final persisted adaptive curve per case, preserving undefined rates."""
    from extended_common import write_csv
    from extended_plotting import grouped_lines

    points = []
    for case in data["cases"]:
        candidates = [a for a in case["attempts"] if a.get("budget_curve")]
        if candidates:
            points += [
                {**point, "model": case["case"], "tag": candidates[-1]["tag"]}
                for point in candidates[-1]["budget_curve"]
            ]
    if not any(p["bypass_rate"] != "" for p in points):
        return
    tag = data["manifest"]["run_tag"]
    csv_path = Path(f"results/tables/b4_budget_{tag}_cpufull.csv")
    write_csv(csv_path, points)
    artifacts = grouped_lines(
        csv_path,
        Path(f"results/figures/b4_budget_{tag}_cpufull"),
        "budget",
        "bypass_rate",
        xlabel="Query budget (POST attempts per trial)",
        ylabel="Adaptive guard bypass rate",
    )
    data["budget_figure"] = next(p.as_posix() for p in artifacts if p.suffix == ".png")
    data["derived_artifact_sha256"] = {p.as_posix(): sha256(p) for p in [csv_path, *artifacts]}


def main() -> None:
    """Persist validated machine-readable evidence, then render Markdown without raw output."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--prepare-review", action="store_true")
    parser.add_argument("--preparation-manifest", type=Path, action="append", default=[])
    args = parser.parse_args()
    data = collect(
        args.manifest,
        prepare_review=args.prepare_review,
        preparation_manifests=args.preparation_manifest,
    )
    budget_figure(data)
    output = Path("results/tables") / f"b4_live_{data['manifest']['run_tag']}_cpufull.json"
    output.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    report = Path("docs/B4_RESULTS_cpufull.md")
    render(output, report)
    print(json.dumps({"data": str(output), "report": str(report), "cases": len(data["cases"])}))


if __name__ == "__main__":
    main()
