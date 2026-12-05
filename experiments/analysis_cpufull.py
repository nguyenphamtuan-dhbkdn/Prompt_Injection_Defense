"""Derive a payload-free CPUFULL/FULL analysis from persisted aggregate evidence only."""

import argparse
import csv
import json
import math
import subprocess
from importlib.metadata import version
from pathlib import Path
from typing import Any

from extended_common import write_json

from pidefense.provenance import sha256


def verified_rows(path: Path) -> list[dict[str, str]]:
    """Require parent-manifest hashes for real inputs; fixtures may omit hash entries."""
    stem = path.stem.replace("_within_source", "").replace("_source_predictability", "")
    meta_path = path.with_name(stem + ".metadata.json")
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        expected = meta.get("csv_sha256")
        for name, digest in meta.get("artifact_sha256", {}).items():
            if Path(name.replace("\\", "/")).name == path.name:
                expected = digest
        if expected is not None and sha256(path) != expected:
            raise ValueError("CSV does not match its recorded hash")
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def derived_metadata(inputs: list[Path]) -> dict[str, Any]:
    """Hash aggregate inputs and their manifests; deterministic analysis uses no RNG."""
    return {
        "config": {"rules": RULES, "method": "CSV/JSON-only descriptive derivation"},
        "seed": None,
        "randomness": "none; experiment seeds/configs retained in referenced manifests",
        "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "versions": {"numpy": version("numpy")},
        "source_sha256": sha256(Path(__file__)),
        "input_references": [{"path": str(p), "sha256": sha256(p)} for p in inputs],
    }


PROTOCOLS = ("random_stratified", "source_held_out")
CLASSICAL = ("logreg", "svm", "rf", "sgd", "sgd_hinge")
ENCODERS = ("distilbert", "bert")
RULES = {
    "random_f1_at_least": 0.99,
    "ci_width_greater_than": 0.10,
    "within_source_f1_drop_at_least": 0.10,
    "log_points_less_than": 3,
    "unequal_n_test": True,
}
METRICS = ("f1", "roc_auc")
E09_FIELDS = (
    "model",
    "status",
    "training_scope",
    "n_test",
    "f1",
    "f1_ci_low",
    "f1_ci_high",
    "roc_auc",
    "roc_auc_ci_low",
    "roc_auc_ci_high",
    "ece",
    "latency_mean_ms",
    "latency_median_ms",
    "latency_p95_ms",
    "model_bytes",
    "paired_f1_difference",
    "paired_f1_ci_low",
    "paired_f1_ci_high",
)
E10_FIELDS = (
    "model",
    "scenario",
    "technique",
    "held_out_generated_technique",
    "status",
    "n_evaluated",
    "bypass_rate",
    "bypass_rate_ci_low",
    "bypass_rate_ci_high",
)


def number(value: str) -> float | None:
    """Parse finite numeric evidence; blanks represent unavailable estimates."""
    if not value:
        return None
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("Non-finite aggregate evidence")
    return result


def select(row: dict[str, str], fields: tuple[str, ...]) -> dict[str, Any]:
    """Whitelist aggregate fields so raw predictions/text cannot enter the report."""
    labels = {
        "model",
        "status",
        "training_scope",
        "scenario",
        "technique",
        "held_out_generated_technique",
        "source",
        "evaluation_partition",
    }
    return {key: row.get(key, "") if key in labels else number(row.get(key, "")) for key in fields}


def overlap(a: dict[str, Any], b: dict[str, Any], metric: str) -> bool | None:
    """Return whether closed marginal CI intervals intersect; missing CIs stay unknown."""
    values = [r.get(metric + suffix) for r in (a, b) for suffix in ("_ci_low", "_ci_high")]
    if any(v is None for v in values):
        return None
    numeric = [float(v) for v in values if v is not None]
    return max(numeric[0], numeric[2]) <= min(numeric[1], numeric[3])


def analyze(root: Path) -> dict[str, Any]:
    """Compute descriptive random-minus-held-out gaps and declared anomaly rules.

    E09 percentile CIs and paired F1 deltas versus LR are copied, never refit.
    Within-source drops use only sources with both labels (nonempty ROC-AUC).
    E10 before/after differences pair ratio_0 with the same model and technique.
    """
    inputs: list[Path] = []

    def rows(name: str) -> list[dict[str, str]]:
        path = root / "tables" / name
        if not path.exists():
            raise ValueError(f"Missing aggregate artifact: {path}")
        inputs.append(path)
        return verified_rows(path)

    evaluations: dict[str, dict[str, Any]] = {}
    confounds: dict[str, Any] = {}
    adversarial: dict[str, Any] = {}
    anomalies: list[dict[str, Any]] = []
    comparisons: list[dict[str, Any]] = []
    logs: list[dict[str, Any]] = []
    for protocol in PROTOCOLS:
        data = [select(r, E09_FIELDS) for r in rows(f"e09_{protocol}_cpufull.csv")]
        if not data or any(r["status"] != "completed" for r in data):
            raise ValueError("E09 must contain completed full-test evidence")
        models = {r["model"]: r for r in data}
        if len(models) != len(data):
            raise ValueError("Duplicate E09 model")
        evaluations[protocol] = models
        meta_path = root / "tables" / f"e09_{protocol}_cpufull.metadata.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        inputs.append(meta_path)
        expected_n = meta["compute_budget"]["test_partition_size"]
        if any(r["n_test"] != expected_n for r in data):
            anomalies.append(
                {
                    "rule": "unequal_n_test",
                    "protocol": protocol,
                    "expected": expected_n,
                    "observed": {r["model"]: r["n_test"] for r in data},
                }
            )
        for row in data:
            for metric in METRICS:
                lo, hi = row[metric + "_ci_low"], row[metric + "_ci_high"]
                if lo is None or hi is None or not lo <= row[metric] <= hi:
                    raise ValueError("Missing or invalid E09 interval")
                if hi - lo > RULES["ci_width_greater_than"]:
                    anomalies.append(
                        {
                            "rule": "ci_width_greater_than",
                            "protocol": protocol,
                            "model": row["model"],
                            "metric": metric,
                            "width": hi - lo,
                        }
                    )
            if protocol == PROTOCOLS[0] and row["f1"] >= RULES["random_f1_at_least"]:
                anomalies.append(
                    {"rule": "random_f1_at_least", "model": row["model"], "f1": row["f1"]}
                )
        for encoder in ENCODERS:
            for classical in CLASSICAL:
                if encoder not in models or classical not in models:
                    continue
                a, b = models[encoder], models[classical]
                shared = a["n_test"] == b["n_test"] == expected_n
                comparisons.append(
                    {
                        "protocol": protocol,
                        "transformer": encoder,
                        "classical": classical,
                        "same_full_test_count": shared,
                        "f1_ci_overlap": overlap(a, b, "f1"),
                        "roc_auc_ci_overlap": overlap(a, b, "roc_auc"),
                        "conclusion": "không kết luận hơn/kém"
                        if not shared or overlap(a, b, "f1") is not False
                        else "CI F1 không chồng; chỉ là mô tả trên tập test này",
                        "paired_reference": "logreg" if classical == "logreg" else None,
                        "paired_delta_f1": a["paired_f1_difference"]
                        if classical == "logreg"
                        else None,
                        "paired_ci_low": a["paired_f1_ci_low"] if classical == "logreg" else None,
                        "paired_ci_high": a["paired_f1_ci_high"] if classical == "logreg" else None,
                    }
                )
        source = [
            select(
                r,
                (
                    "evaluation_partition",
                    "count",
                    "accuracy",
                    "majority_accuracy",
                    "n_sources_train",
                    "status",
                ),
            )
            for r in rows(f"e09_{protocol}_source_predictability_cpufull.csv")
        ]
        within = [
            select(r, ("model", "source", "count", "status", "f1", "roc_auc"))
            for r in rows(f"e09_{protocol}_within_source_cpufull.csv")
        ]
        drops = []
        for item in within:
            if item["roc_auc"] is None or item["model"] not in models:
                continue
            delta = models[item["model"]]["f1"] - item["f1"]
            if delta >= RULES["within_source_f1_drop_at_least"]:
                drops.append({**item, "aggregate_minus_within_f1": delta})
        confounds[protocol] = {
            "source_predictability": source,
            "within_source": within,
            "strong_drops": drops,
            "length_baseline": models.get("length"),
        }
        e10 = [select(r, E10_FIELDS) for r in rows(f"e10_{protocol}_full.csv")]
        baseline = {
            (r["model"], r["technique"]): r
            for r in e10
            if r["scenario"] == "ratio_0" and r["status"] == "completed"
        }
        paired = []
        for item in e10:
            before = baseline.get((item["model"], item["technique"]))
            if before is None or item["scenario"] == "ratio_0":
                continue
            paired.append(
                {
                    **item,
                    "before_bypass_rate": before["bypass_rate"],
                    "before_ci_low": before["bypass_rate_ci_low"],
                    "before_ci_high": before["bypass_rate_ci_high"],
                    "bypass_reduction": before["bypass_rate"] - item["bypass_rate"]
                    if item["bypass_rate"] is not None
                    else None,
                    "held_out_group": bool(item["held_out_generated_technique"]),
                    "is_held_out_technique": item["held_out_generated_technique"]
                    == item["technique"],
                }
            )
        adversarial[protocol] = {
            "rows": e10,
            "before_after": paired,
            "models": sorted({r["model"] for r in e10}),
        }
        for model in (*CLASSICAL, "textcnn", *ENCODERS):
            scope = "full" if model in ENCODERS else "cpufull"
            log = root / "tables" / f"m10_{protocol}_{model}_training_log_{scope}.csv"
            if not log.exists():
                raise ValueError(f"Missing training log: {log}")
            inputs.append(log)
            with log.open(encoding="utf-8", newline="") as handle:
                count = sum(1 for _ in csv.DictReader(handle))
            item = {"protocol": protocol, "model": model, "points": count}
            logs.append(item)
            if count < RULES["log_points_less_than"]:
                anomalies.append({"rule": "log_points_less_than", **item})
    a, b = (evaluations[p] for p in PROTOCOLS)
    if a.keys() != b.keys():
        raise ValueError("E09 model sets differ across protocols")
    gaps = [
        {
            "model": model,
            **{f"random_minus_held_out_{m}": a[model][m] - b[model][m] for m in METRICS},
        }
        for model in sorted(a)
    ]
    worst = {m: max(gaps, key=lambda r: r[f"random_minus_held_out_{m}"]) for m in METRICS}
    # Preserve manifests/seed/config/version references without copying payload-bearing files.
    for path in list(inputs):
        sidecar = path.with_suffix(".metadata.json")
        if sidecar.exists() and sidecar not in inputs:
            inputs.append(sidecar)
    return {
        "rules": RULES,
        "evaluations": evaluations,
        "gaps": gaps,
        "worst_drop": worst,
        "comparisons": comparisons,
        "confounds": confounds,
        "e10": adversarial,
        "training_logs": logs,
        "anomalies": anomalies,
        "anomaly_count": len(anomalies),
        "provenance": derived_metadata(inputs),
    }


def table(rows: list[dict[str, Any]], fields: tuple[str, ...]) -> str:
    """Render whitelisted persisted aggregates without hand-entered measurements."""

    def cell(value: object) -> str:
        if value is None:
            return "chưa có/không xác định"
        if isinstance(value, float):
            return f"{value:.6g}"
        return str(value).replace("|", "\\|").replace("\n", " ")

    return "\n".join(
        [
            "| " + " | ".join(fields) + " |",
            "| " + " | ".join("---" for _ in fields) + " |",
            *["| " + " | ".join(cell(r.get(f)) for f in fields) + " |" for r in rows],
        ]
    )


def render(data: dict[str, Any], json_path: Path) -> str:
    """Use fixed Vietnamese claim templates with numbers read back from derived JSON."""
    lines = [
        "# Phân tích CPUFULL/FULL",
        "",
        f"Nguồn tổng hợp: `{json_path.as_posix()}`; SHA-256 `{sha256(json_path)}`.",
        "Chỉ đọc CSV/JSON đã lưu; không huấn luyện, suy luận hay gửi truy vấn.",
        "## Khoảng cách tổng quát hóa",
        "Delta = random_stratified trừ source_held_out. Hai giao thức khác nguồn và "
        "phân bố nhãn; delta không phải ước lượng nhân quả của domain shift.",
        table(data["gaps"], ("model", "random_minus_held_out_f1", "random_minus_held_out_roc_auc")),
    ]
    for metric, row in data["worst_drop"].items():
        lines.append(
            f"Tụt {metric} nhiều nhất: {row['model']}, "
            f"delta {row[f'random_minus_held_out_{metric}']:.6g}."
        )
    lines += [
        "## Transformer so với cổ điển",
        "Bảng cùng test đầy đủ theo từng giao thức; CPUFULL và encoder FULL có "
        "ngân sách huấn luyện khác nhau. CI E09 có điều kiện theo checkpoint đã fit, "
        "không bao gồm bất định huấn luyện. CI chồng nhau: KHÔNG kết luận hơn/kém. "
        "Không chồng CI cũng không tự thay thế kiểm định cặp hay hiệu chỉnh đa so sánh.",
    ]
    for protocol, models in data["evaluations"].items():
        lines += [
            f"### {protocol}",
            table(list(models.values()), E09_FIELDS[:12]),
            "Kiểm định cặp đã có: bootstrap phân tầng delta F1 so với LR. "
            "Không có kiểm định cặp riêng cho mọi cặp transformer–cổ điển.",
            table(
                [r for r in data["comparisons"] if r["protocol"] == protocol],
                (
                    "transformer",
                    "classical",
                    "same_full_test_count",
                    "f1_ci_overlap",
                    "roc_auc_ci_overlap",
                    "paired_reference",
                    "paired_delta_f1",
                    "paired_ci_low",
                    "paired_ci_high",
                    "conclusion",
                ),
            ),
        ]
    lines += [
        "## Confound nguồn và độ dài",
        "Đây là bằng chứng gián tiếp, không chứng minh mô hình chỉ học nguồn. "
        "Source predictability đo trên validation. Chỉ dùng nguồn có cả hai nhãn "
        "(ROC-AUC xác định) để gắn cờ giảm F1; F1 trên nguồn đơn nhãn không có "
        "cùng ý nghĩa. Không lấy trung bình không trọng số làm hiệu năng toàn tập.",
    ]
    for protocol, confound in data["confounds"].items():
        lines += [
            f"### {protocol}",
            table(
                confound["source_predictability"],
                ("evaluation_partition", "count", "accuracy", "majority_accuracy", "status"),
            ),
            table(confound["within_source"], ("model", "source", "count", "f1", "roc_auc")),
            "Các giảm mạnh vượt ngưỡng khai báo:",
            table(confound["strong_drops"], ("model", "source", "aggregate_minus_within_f1")),
        ]
        if confound["length_baseline"]:
            lines.append(table([confound["length_baseline"]], ("model", "f1", "roc_auc")))
    lines += [
        "## Hiệu chỉnh, độ trễ và kích thước",
        "ECE thấp hơn biểu thị sai lệch calibration nhỏ hơn theo cách chia bin E09. "
        "Độ trễ E09 đo trên validation, batch đơn, CPU, loại warmup; không là độ trễ "
        "end-to-end của chatbot. Kích thước là byte theo định nghĩa E09.",
    ]
    for protocol, models in data["evaluations"].items():
        lines += [
            f"### {protocol}",
            table(
                list(models.values()),
                (
                    "model",
                    "ece",
                    "latency_mean_ms",
                    "latency_median_ms",
                    "latency_p95_ms",
                    "model_bytes",
                ),
            ),
        ]
    lines += [
        "## Adversarial training E10",
        "E10 không gồm transformer. Before là ratio_0 cùng mô hình/kỹ thuật. "
        "Giảm bypass ở kỹ thuật đã thấy không suy ra robust với kỹ thuật chưa thấy. "
        "Held-out chỉ là họ augmentation bị giữ lại; không bảo đảm corpus gốc "
        "chưa chứa kỹ thuật đó. CI trước/sau là CI biên, không là CI của delta.",
    ]
    for protocol, group in data["e10"].items():
        lines += [
            f"### {protocol}",
            table(
                group["before_after"],
                (
                    "model",
                    "scenario",
                    "technique",
                    "held_out_generated_technique",
                    "is_held_out_technique",
                    "status",
                    "n_evaluated",
                    "before_bypass_rate",
                    "before_ci_low",
                    "before_ci_high",
                    "bypass_rate",
                    "bypass_rate_ci_low",
                    "bypass_rate_ci_high",
                    "bypass_reduction",
                ),
            ),
        ]
    lines += [
        "## Dấu hiệu bất thường",
        "Ngưỡng/quy tắc khai báo trong code và lưu trong JSON:",
        *[f"- {k}: {v}" for k, v in data["rules"].items()],
        f"Số cờ: {data['anomaly_count']}. Cờ là yêu cầu xem xét, không là kết luận lỗi.",
        "Log ít điểm ở batch LR/SVM là điểm kết thúc fit, không phải lịch sử epoch.",
        *[f"- {json.dumps(r, ensure_ascii=False)}" for r in data["anomalies"]],
        "## Điều có thể và không thể kết luận",
    ]
    worst = data["worst_drop"]["f1"]
    lines += [
        f"Có thể mô tả: {worst['model']} có delta F1 lớn nhất là "
        f"{worst['random_minus_held_out_f1']:.6g} trên các artifact đã đọc.",
        f"Có thể xác định: script gắn {data['anomaly_count']} cờ theo quy tắc đã lưu; "
        "cần đọc cùng nguồn và kích thước tập test.",
        "Không thể kết luận: chênh lệch là do riêng kiến trúc, hoặc mô hình chỉ học nguồn.",
        "Không thể kết luận: CI chồng nhau chứng minh tương đương hay hơn/kém.",
        "Không thể kết luận: guard bypass là chatbot vi phạm chính sách; chưa có live "
        "và review ngữ nghĩa trong phân tích này.",
        "Không thể kết luận: độ chính xác tổng hợp cao bảo đảm an toàn triển khai. "
        "Đây là dự án nghiên cứu/đánh giá; vẫn có rủi ro bỏ lọt và báo sai.",
    ]
    return "\n\n".join(lines) + "\n"


def run(root: Path = Path("results"), report: Path = Path("docs/ANALYSIS_cpufull.md")) -> Path:
    """Persist derived JSON first, then render every measurement from that JSON."""
    output = root / "tables/analysis_cpufull.json"
    write_json(output, analyze(root))
    data = json.loads(output.read_text(encoding="utf-8"))
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(render(data, output), encoding="utf-8")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    run()
