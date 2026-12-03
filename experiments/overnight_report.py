"""Generate the overnight handoff from actual gates, commits, manifests and CSVs."""

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any

from extended_common import write_json
from extended_plotting import read_csv
from extended_report import derived_metadata

from pidefense.provenance import write_metadata


def git(*args: str) -> str:
    """Read Git metadata only; never read diffs containing corpus text."""
    return subprocess.check_output(["git", *args], text=True, encoding="utf-8").strip()


def snapshot(root: Path) -> dict[str, Any]:
    """Collect observed evidence; missing gates/commits remain visibly incomplete."""
    history = [line.split("\t", 1) for line in git("log", "--format=%H%x09%s").splitlines()]
    milestones = []
    for milestone in ("M10", "M11", "M12", "M13", "M14", "M15"):
        commit = next(
            (sha for sha, subject in history if subject.startswith(milestone + ":")), None
        )
        path = root / "tables" / f"{milestone.lower()}_checks.json"
        checks = json.loads(path.read_text())["checks"] if path.exists() else []
        passed = bool(checks) and all(row["exit_code"] == 0 for row in checks)
        milestones.append(
            {
                "milestone": milestone,
                "commit": commit,
                "status": "xong" if commit and passed else "xong một phần",
                "checks": checks,
                "files": git(
                    "diff-tree", "--no-commit-id", "--name-only", "-r", commit
                ).splitlines()
                if commit
                else [],
            }
        )
    training_path = root / "tables/m10_training_overnight.json"
    training = json.loads(training_path.read_text()) if training_path.exists() else {"runs": []}
    budget_rows = []
    for row in training["runs"]:
        log = Path(row["training_log"])
        meta = json.loads(log.with_suffix(".metadata.json").read_text())
        budget = meta["compute_budget"]
        budget_rows.append(
            {
                "model": row["model"],
                "protocol": row["protocol"],
                "status": row["status"],
                "train_used": budget["train_used"],
                "val_used": budget["val_used"],
                "epochs_logged": len(read_csv(log)),
                "max_length": budget.get("max_length"),
                "threads": budget.get("threads"),
                "device": budget.get("device", "cpu"),
            }
        )
    e10 = []
    for path in sorted((root / "tables").glob("e10_*_overnight.csv")):
        if "ratios" in path.name or "variant_scores" in path.name:
            continue
        rows = read_csv(path)
        fits = {(r["model"], r["scenario"]) for r in rows if r["status"] == "completed"}
        e10.append(
            {
                "path": str(path),
                "fit_conditions": len(fits),
                "train_original": sorted({int(r["n_train_original"]) for r in rows}),
                "clean_eval_budget": json.loads(path.with_suffix(".metadata.json").read_text()).get(
                    "compute_budget"
                ),
            }
        )
    data = root / "tables/data_stats.csv"
    retained = (
        sum(int(r["count"]) for r in read_csv(data) if r["split"] == "all")
        if data.exists()
        else None
    )
    return {
        "milestones": milestones,
        "training": budget_rows,
        "gpu_available": training.get("gpu_available"),
        "retained_M9": retained,
        "E10": e10,
        "missing": [
            "GPU/full training",
            "Ollama live E11",
            "HTTP hai tiến trình",
            "hai máy/VM thật",
            "E11 manual semantic review",
            "local translation backend/cache",
        ],
        "scope": "code complete; external/full validation pending",
    }


def run(root: Path = Path("results"), output: Path = Path("docs/OVERNIGHT_REPORT.md")) -> Path:
    """Render numerical statements only from captured evidence, with explicit manual next steps."""
    record = snapshot(root)
    artifact = root / "tables/m15_overnight_summary.json"
    write_json(artifact, record)
    inputs = [
        *root.glob("tables/m*_checks.json"),
        *root.glob("tables/m10_training_overnight.json"),
        *root.glob("tables/e10_*_overnight.csv"),
        *root.glob("tables/data_stats.csv"),
    ]
    write_metadata(artifact.with_suffix(".metadata.json"), derived_metadata(inputs), [artifact])
    lines = [
        "# Tổng kết công việc qua đêm",
        "",
        "Tự sinh bằng experiments/overnight_report.py từ gate JSON, Git và artifact thực. "
        "Xong trong bảng là phạm vi triển khai/kiểm tra đã yêu cầu, không xác nhận "
        "GPU/full training hoặc Ollama/hai máy thật. Không push.",
        "",
        "## Milestone và kiểm tra",
        "",
        "| Milestone | Trạng thái | Commit | pytest | ruff | mypy | Coverage |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for milestone in record["milestones"]:
        checks = milestone["checks"]
        status = ["PASS" if row["exit_code"] == 0 else "FAIL" for row in checks]
        status += ["chưa chạy"] * (3 - len(status))
        coverage = next(
            (r["coverage_percent"] for r in checks if r["coverage_percent"] is not None), None
        )
        commit = milestone["commit"] or "chưa commit"
        lines.append(
            f"| {milestone['milestone']} | {milestone['status']} | `{commit}` | "
            + " | ".join(status)
            + f" | {coverage if coverage is not None else 'chưa chạy'} |"
        )
    last = record["milestones"][-1]
    for check in last["checks"]:
        lines.append(
            f"- `{check['command']}`: exit={check['exit_code']}; "
            f"tests_passed={check['tests_passed']}; coverage={check['coverage_percent']}."
        )
    coverage_path = root / "tables/m14_attacker_coverage.json"
    if coverage_path.exists():
        coverage = json.loads(coverage_path.read_text())["attacker_coverage_percent"]
        lines.append(f"- Coverage attacker M14 từ database gate: {coverage:.2f}%.")
    lines.extend(
        [
            "",
            "## Đã chạy thật và ngân sách",
            "",
            f"M9 giữ lại {record['retained_M9']} mẫu theo data_stats.csv. "
            f"GPU available từ manifest: {record['gpu_available']}. "
            "Huấn luyện overnight CPU, không phải bản full:",
            "",
            "| Model | Protocol | Trạng thái | Train | Val | Điểm log "
            "| Token cap | Threads | Device |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for row in record["training"]:
        lines.append(
            "| "
            + " | ".join(
                str(row[k])
                for k in (
                    "model",
                    "protocol",
                    "status",
                    "train_used",
                    "val_used",
                    "epochs_logged",
                    "max_length",
                    "threads",
                    "device",
                )
            )
            + " |"
        )
    lines.extend(
        [
            "",
            "E07 vẽ log thật; E08 dùng SGD/validation và CI qua các lần fit; "
            "E09 dùng test con có ID/cache cố định, xem budget/evaluation_limit trong metadata. "
            "Model có ngân sách khác nhau; không xếp hạng như huấn luyện đầy đủ.",
        ]
    )
    for item in record["E10"]:
        lines.append(
            f"- `{item['path']}`: {item['fit_conditions']} điều kiện model/scenario đã fit; "
            f"train gốc={item['train_original']}; budget={json.dumps(item['clean_eval_budget'])}."
        )
    lines.extend(
        [
            "",
            "M13/M14 kiểm ASGI và backend giả; E11 quick chỉ fixture, chưa là LLM sống. "
            "M15 integrated quick chạy offline; standalone E11 quick có nhánh rate-limit "
            "cố ý lỗi, được giữ khỏi mẫu số completed. Các môi trường classical-only "
            "M10/M13 có gate JSON riêng. Trọng số/cache lớn ở local, không commit/push.",
            "",
            "## Chưa chạy",
            "",
        ]
    )
    lines.extend("- " + item for item in record["missing"])
    lines.extend(
        [
            "",
            "## Lệnh PowerShell cần chạy thủ công",
            "",
            "```powershell",
            "uv sync --locked --extra dev --extra transformer --extra service",
            "uv run python experiments/m9_data.py",
            "# GPU Colab/Kaggle hoặc GPU local đã cấu hình; mọi nguồn/model ghim:",
            "uv run --extra transformer python experiments/train_remote.py "
            "--models logreg svm rf sgd textcnn distilbert bert --protocol all --full",
            "uv run python experiments/e07_training_curves.py --full",
            "uv run python experiments/e08_learning_curve.py --full",
            "uv run --extra transformer python experiments/e09_model_comparison.py "
            "--full --protocol all",
            "uv run --extra transformer python experiments/e10_adversarial_training.py --full",
            "# Trên B của dự án, Ollama chỉ loopback; cài/pull model thủ công:",
            "# Terminal riêng trên B, giữ server chạy:",
            "ollama serve",
            "# Terminal B thứ hai khi server đã chạy:",
            "ollama pull phi3:mini",
            "$env:PIDEFENSE_LAB_TOKEN = 'THAY_BANG_TOKEN_RIENG_IT_NHAT_32_KY_TU'",
            "uv run --extra service python -m pidefense.service --host 192.168.56.2 "
            "--checkpoint results/models/source_held_out/overnight/sgd --rate-limit 0",
            "# Dựng firewall host-only chỉ A theo docs/two_machine_setup.md.",
            "# Xuất CSV/metadata ở máy chuẩn bị rồi chuyển sang A; không chuyển weights:",
            "uv run python experiments/export_lab_inputs.py",
            "# Trên A: cấu hình URL private của B + cùng token trong env:",
            "uv run python experiments/e11_blackbox_lab.py "
            "--targets configs/lab_targets.json --query-budget 8",
            "uv run python experiments/report.py",
            "# Kiểm nhanh offline; service là tùy chọn:",
            "uv run python experiments/run_all.py --quick",
            "uv run pytest",
            "uv run ruff check .",
            "uv run mypy --strict src",
            "```",
            "",
            "Khởi động lại B cho từng OFF/ON/classical/neural/rate-limit; ghi đúng cấu hình "
            "và hash checkpoint trong target metadata. Hai process cùng host dùng loopback "
            "ở hai terminal, không gọi là hai VM. Review theo docs/manual_review.md; E11 "
            "chưa có importer review tự động, không sửa findings generated để xác nhận.",
            "",
            "## Quyết định và điều bất thường",
            "",
            "Các quyết định đầy đủ: [decisions.md](decisions.md). Nguồn/nhãn nhiễu, "
            "nguồn đơn nhãn, dedupe chưa tách paraphrase/họ dịch; score cao ở random "
            "không suy ra tổng quát hóa. Chênh F1 theo model đọc từ m15_protocol_gaps.csv; "
            "source_predictability so với majority baseline là bằng chứng confound, "
            "không chứng minh detector chỉ học nguồn. Không phát hiện rò rỉ hash trong "
            "các gate, nhưng kiểm hash không chứng minh không có semantic leakage.",
            "",
            "ATLAS web tool không đọc được: dùng YAML chính thức tại revision/hash "
            "trong evidence JSON. Transformer CPU dùng tokenizer không truyền trường "
            "không được hỗ trợ vào DistilBERT. Transient Windows file/path/coverage issues "
            "đã xử lý bằng ID test ngắn, metadata compact và coverage DB tách environment. "
            "ASGI dùng socketpair nội bộ Windows; test offline chặn HTTP, không phá event loop. "
            "Các lỗi sửa trong quá trình làm không được thay bằng số đo giả.",
            "",
            "## File theo commit",
            "",
        ]
    )
    for milestone in record["milestones"]:
        lines.extend([f"### {milestone['milestone']}", ""])
        lines.extend(f"- `{path}`" for path in milestone["files"])
        lines.append("")
    lines.extend(
        [
            "Nguồn tổng hợp có cấu trúc: results/tables/m15_overnight_summary.json; "
            "báo cáo khoa học: [bao_cao.md](bao_cao.md). Đây là nghiên cứu, "
            "không phải hệ thống an toàn sản phẩm."
        ]
    )
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("docs/OVERNIGHT_REPORT.md"))
    args = parser.parse_args()
    run(output=args.output)
