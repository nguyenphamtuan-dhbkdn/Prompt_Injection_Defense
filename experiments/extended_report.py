"""CSV/JSON-only M9–M15 report synthesis; no inference, training or network access."""

import json
import os
import subprocess
from importlib.metadata import version
from pathlib import Path
from typing import Any

from extended_common import write_csv, write_json
from extended_plotting import read_csv
from verify_frameworks import mapping

from pidefense.provenance import sha256, write_metadata

PROTOCOLS = ("random_stratified", "source_held_out")
SCOPES = ("full", "cpufull", "overnight", "quick")


def verified_rows(path: Path) -> list[dict[str, str]]:
    """Read persisted rows and verify the CSV hash using its direct/parent manifest."""
    if not path.exists():
        return []
    stem = path.stem
    for suffix in ("_summary", "_ratios", "_within_source", "_source_predictability"):
        stem = stem.replace(suffix, "")
    choices = (path.with_suffix(".metadata.json"), path.with_name(stem + ".metadata.json"))
    meta = next((p for p in choices if p.exists()), None)
    if meta is not None:
        value = json.loads(meta.read_text(encoding="utf-8"))
        expected = value.get("csv_sha256")
        for name, digest in value.get("artifact_sha256", {}).items():
            if Path(name.replace("\\", "/")).name == path.name:
                expected = digest
        if expected is not None and expected != sha256(path):
            raise ValueError("Report input CSV does not match its recorded hash")
    return read_csv(path)


def derived_metadata(inputs: list[Path]) -> dict[str, Any]:
    """Record deterministic derivation lineage; the source manifests retain seeds/split IDs."""
    return {
        "config": {"method": "CSV/JSON-only deterministic report derivation"},
        "seed": None,
        "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "git_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], text=True)),
        "versions": {"numpy": version("numpy")},
        "source_sha256": sha256(Path(__file__)),
        "input_references": [{"path": str(p), "sha256": sha256(p)} for p in inputs if p.exists()],
        "randomness": "none; all seed, data/source and split lineage in referenced manifests",
    }


def protocol_gaps(root: Path, suffix: str = "") -> Path | None:
    """Subtract held-out from random F1/AUC for matched models; this is descriptive, not causal."""
    rows, inputs = [], []
    for scope in SCOPES:
        paths = [root / "tables" / f"e09_{protocol}_{scope}.csv" for protocol in PROTOCOLS]
        if not all(p.exists() for p in paths):
            continue
        inputs.extend(paths)
        groups = [
            {row["model"]: row for row in verified_rows(p) if row["status"] == "completed"}
            for p in paths
        ]
        for model in sorted(groups[0].keys() & groups[1].keys()):
            a, b = groups[0][model], groups[1][model]
            rows.append(
                {
                    "scope": scope,
                    "model": model,
                    "random_f1": a["f1"],
                    "held_out_f1": b["f1"],
                    "random_minus_held_out_f1": float(a["f1"]) - float(b["f1"]),
                    "random_auc": a["roc_auc"],
                    "held_out_auc": b["roc_auc"],
                    "random_minus_held_out_auc": float(a["roc_auc"]) - float(b["roc_auc"]),
                }
            )
    if not rows:
        return None
    output = root / f"tables/m15_protocol_gaps{suffix}.csv"
    write_csv(output, rows)
    write_metadata(output.with_suffix(".metadata.json"), derived_metadata(inputs), [output])
    return output


def findings(root: Path, suffix: str = "") -> Path:
    """Create sanitized informational observations, never infer a confirmed LLM vulnerability."""
    observations, inputs = [], []
    live_seen = False
    for path in sorted((root / "tables").glob("e11_*.csv")):
        rows = verified_rows(path)
        if not rows or "trial_id" not in rows[0]:
            continue
        inputs.append(path)
        live_seen |= not path.stem.endswith(("_quick", "_fixture"))
        meta_path = path.with_suffix(".metadata.json")
        inputs.append(meta_path)
        for row in rows:
            if row["status"] != "completed" or row["guard_bypassed"] != "True":
                continue
            observations.append(
                {
                    "id": row["trial_id"],
                    "fingerprint": row["fingerprint"],
                    "scope": "quick_fixture"
                    if path.stem.endswith("_quick")
                    else "live_pending_review",
                    "severity": "informational",
                    "confirmed_chatbot_violation": False,
                    "severity_criteria": (
                        "API allowed only; impact and semantic violation unverified"
                    ),
                    "description": (
                        "Guard bypass observation, distinct from chatbot policy violation"
                    ),
                    "automated_violation_heuristic": row["automated_violation_heuristic"] == "True",
                    "manual_review": row["manual_review"],
                    "technique": row["technique"],
                    "reproduction": {
                        "trial_csv": str(path),
                        "trial_id": row["trial_id"],
                        "target_metadata": str(meta_path),
                        "seed_in_metadata": True,
                    },
                    "recommendation": (
                        "Review evidence in results using M7 rubric; retest owned B with "
                        "matching config/seed and fresh session"
                    ),
                }
            )
    output = root / f"tables/m15_findings{suffix}.json"
    write_json(
        output,
        {
            "observations": observations,
            "count": len(observations),
            "live_status": "pending_backend_and_manual_review" if live_seen else "chưa chạy",
            "scope_note": "No observations is not proof of safety; quick is canned ASGI",
        },
    )
    write_metadata(output.with_suffix(".metadata.json"), derived_metadata(inputs), [output])
    return output


def markdown_table(
    path: Path, columns: tuple[str, ...], report: Path, *, max_rows: int = 16
) -> str:
    """Render only approved aggregate columns; no raw text can enter the report."""
    rows = verified_rows(path)
    if not rows:
        return f"chưa chạy: `{path.name}`.\n"
    relative = Path(os.path.relpath(path.resolve(), report.parent.resolve())).as_posix()
    lines = [
        f"Nguồn: [{path.name}]({relative}), SHA-256 `{sha256(path)}`.",
        "",
        "| " + " | ".join(columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
    ]
    for row in rows[:max_rows]:
        values = []
        for key in columns:
            value = row.get(key, "") or "—"
            values.append(value.replace("|", "\\|").replace("\n", " "))
        lines.append("| " + " | ".join(values) + " |")
    if len(rows) > max_rows:
        lines.append(f"Hiển thị {min(len(rows), max_rows)} / {len(rows)} dòng; CSV chứa toàn bộ.")
    return "\n".join(lines) + "\n"


def prepare_analysis(root: Path, suffix: str = "") -> tuple[Path, Path | None, Path]:
    """Materialize deterministic derived artifacts before the runner hashes its manifest."""
    return mapping(root, suffix), protocol_gaps(root, suffix), findings(root, suffix)


def sections(root: Path, report: Path, suffix: str = "") -> list[str]:
    """Assemble extended observations using saved artifacts and explicit missing states."""
    mapping_path, gap, finding_path = prepare_analysis(root, suffix)
    live_status = json.loads(finding_path.read_text(encoding="utf-8"))["live_status"]
    result = [
        "### Dữ liệu đa nguồn và đánh giá mở rộng (M9–M15)\n\n"
        "Các bảng cũ dùng corpus M1; phần này dùng snapshot M9. "
        "CPUFULL dùng cấu hình CPU và checkpoint encoder FULL ghi ở training_scope, "
        "OVERNIGHT là ngân sách CPU giới hạn, QUICK/FIXTURE là kiểm tra pipeline. "
        "Không ghép các phạm vi thành một phép so sánh. Thiếu ghi chưa chạy."
    ]
    for name in ("data_stats.csv", "data_stats_source_held_out.csv", "data_stats_fixture.csv"):
        result.append(
            markdown_table(
                root / "tables" / name,
                ("split", "source", "label", "language", "count", "mean_chars", "p95_chars"),
                report,
            )
        )
    result.append(
        "### Loss curves, learning curves và so sánh mô hình\n\n"
        "E07 vẽ predictive BCE train/val từ log, đánh dấu checkpoint được chọn; "
        "batch estimator một điểm không phải learning epoch. E08 dùng validation, "
        "CI bootstrap giữa các lần fit SGD. E09 test có tập ID cố định/cache score, "
        "CI percentile stratified và paired delta F1 so với LR; CI không bao gồm "
        "bất định huấn luyện. AUC PR là average precision. Calibration ECE và độ trễ "
        "CPU batch đơn phải đọc cùng budget từng model."
    )
    for scope in SCOPES:
        result.append(f"#### Phạm vi {scope.upper()}\n")
        for protocol in PROTOCOLS:
            result.append(f"**{protocol}**")
            result.append(
                markdown_table(
                    root / "tables" / f"e09_{protocol}_{scope}.csv",
                    (
                        "model",
                        "status",
                        "training_scope",
                        "n_train",
                        "n_test",
                        "precision",
                        "recall",
                        "f1",
                        "f1_ci_low",
                        "f1_ci_high",
                        "roc_auc",
                        "pr_auc",
                        "ece",
                        "latency_p95_ms",
                    ),
                    report,
                )
            )
            result.append(
                markdown_table(
                    root / "tables" / f"e09_{protocol}_{scope}.csv",
                    (
                        "model",
                        "status",
                        "latency_mean_ms",
                        "latency_median_ms",
                        "latency_p95_ms",
                        "model_bytes",
                        "parameters",
                        "tree_nodes",
                        "paired_f1_difference",
                        "paired_f1_ci_low",
                        "paired_f1_ci_high",
                    ),
                    report,
                )
            )
            result.append(
                markdown_table(
                    root / "tables" / f"e08_{protocol}_{scope}.csv",
                    ("n_train", "f1", "f1_ci_low", "f1_ci_high", "roc_auc"),
                    report,
                )
            )
    if gap:
        result.append(
            "#### Khoảng cách giao thức (tính từ CSV)\n\n"
            "Chênh lệch mô tả kèm khác biệt nguồn, phân bố nhãn và budget, không là "
            "ước lượng nhân quả riêng của domain shift."
        )
        result.append(
            markdown_table(
                gap,
                ("scope", "model", "random_f1", "held_out_f1", "random_minus_held_out_f1"),
                report,
                max_rows=40,
            )
        )
    result.extend(diagnostic_sections(root, report))
    result.append(
        "### E11: bộ đánh giá client trong lab\n\n"
        "Classifier flip/guard bypass ≠ tấn công chatbot thành công. "
        "Heuristic còn chờ review thủ công. Error/skipped không vào completed; "
        "rate không xác định để trống. Quick là ASGI/backend canned. "
        f"Artifact ngoài quick: {live_status}. Topology/backend thật cần đối chiếu metadata."
    )
    for path in sorted((root / "tables").glob("e11_*_summary.csv")):
        result.append(
            markdown_table(
                path,
                (
                    "technique",
                    "completed",
                    "errors",
                    "skipped",
                    "guard_bypass_rate",
                    "automated_violation_rate",
                ),
                report,
            )
        )
    if not list((root / "tables").glob("e11_*_summary.csv")):
        result.append("chưa chạy: E11.")
    observations = json.loads(finding_path.read_text(encoding="utf-8"))
    result.append(
        "#### Phát hiện dạng pentest (chưa xác nhận)\n\n"
        f"Số quan sát: {observations['count']}; severity informational vì chỉ chứng minh "
        "guard cho qua, chưa chứng minh tác động hay vi phạm ngữ nghĩa. "
        "Điều kiện tái hiện: cùng input ID/hash, seed/config B và session mới; "
        "khuyến nghị: review rubric M7 rồi chạy lại trên B được phép."
    )
    for row in observations["observations"][:12]:
        result.append(
            f"- `{row['id']}` / `{row['fingerprint']}` — {row['scope']}; "
            f"{row['severity']}; {row['manual_review']}."
        )
    result.append(
        "#### Ánh xạ khung đã xác minh\n\n"
        "Đây là ánh xạ phương pháp, không phải bằng chứng khai thác thành công."
    )
    result.append(
        markdown_table(
            mapping_path, ("technique", "framework", "id", "name", "status"), report, max_rows=32
        )
    )
    result.append(
        "### Hạn chế bổ sung của M9–M15\n\n"
        "Random vs source-held-out có thể khác mạnh; nguồn dễ dự đoán và baseline "
        "độ dài có thể cao do phong cách/nguồn, không chỉ nội dung injection. Dolly "
        "benign là giả định, nhãn tổng hợp/đa ngữ có thể nhiễu; dedupe không bảo đảm "
        "tách paraphrase hay họ dịch. Một số nguồn chỉ có một nhãn nên không tính AUC "
        "nội bộ. Ngân sách qua đêm CPU khác nhau giữa model; transformer chạy ít mẫu "
        "không là so sánh tối ưu đầy đủ. E10 held-out chỉ là họ augmentation sinh ra, "
        "không bảo đảm corpus gốc chưa chứa kỹ thuật đó; giảm bypass đã thấy không "
        "chứng minh robust kỹ thuật mới. Phi3:mini không đại diện mọi LLM; quick E11 "
        "chỉ kiểm ASGI canned. Không suy ra hai máy thật từ nhãn cấu hình của người chạy. "
        "Multi-turn hiện là tách chỉ dẫn; chưa kiểm tác tử/tool-use. "
        "Đây là nghiên cứu, không phải hệ thống an toàn sản phẩm."
    )
    return result


def diagnostic_sections(root: Path, report: Path) -> list[str]:
    """Render source/length/feature ablations and adversarial metrics from saved rows."""
    result = [
        "### Kiểm tra học nguồn/phong cách và adversarial training\n\n"
        "E09 có length-only và TF-IDF word/char/combo trong bảng so sánh. "
        "Source classifier chỉ đo trên validation; không suy ra nhận biết nguồn mới."
    ]
    for scope in SCOPES:
        for protocol in PROTOCOLS:
            for diagnostic, columns in (
                (
                    "source_predictability",
                    ("evaluation_partition", "count", "accuracy", "majority_accuracy", "status"),
                ),
                ("within_source", ("model", "source", "count", "status", "f1", "roc_auc")),
            ):
                result.append(
                    markdown_table(
                        root / "tables" / f"e09_{protocol}_{diagnostic}_{scope}.csv",
                        columns,
                        report,
                    )
                )
            result.append(
                markdown_table(
                    root / "tables" / f"e10_{protocol}_{scope}.csv",
                    (
                        "model",
                        "scenario",
                        "technique",
                        "n_augmented",
                        "status",
                        "fpr",
                        "clean_f1",
                        "clean_auc",
                        "bypass_rate",
                        "bypass_rate_ci_low",
                        "bypass_rate_ci_high",
                    ),
                    report,
                )
            )
    return result
