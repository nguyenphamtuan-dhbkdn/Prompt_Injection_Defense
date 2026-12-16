"""Generate the Vietnamese E10/E11 report from saved experiment CSV and JSON files."""

import argparse
import csv
import json
from pathlib import Path


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _table(headers: tuple[str, ...], rows: list[list[str]]) -> list[str]:
    return [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
        *("| " + " | ".join(row) + " |" for row in rows),
    ]


def render(results: Path, anomaly_tag: str, rules_tag: str) -> str:
    """Format saved measurements and link the underlying CSVs."""
    root = results / "tables"
    fields = ("precision", "recall", "f1", "fpr", "roc_auc", "pr_auc")
    lines = [
        "# Đánh giá bộ phát hiện bất thường và luật kết hợp", "",
        "Các phép đo chạy offline trên cache M9. Injection là lớp dương. "
        "FPR là tỷ lệ chặn nhầm câu lành. PR-AUC dùng average precision.", "",
        "## E10. Phát hiện bất thường",
    ]
    for protocol, title in (
        ("random_stratified", "Chia phân tầng"),
        ("source_held_out", "Giữ riêng nguồn"),
    ):
        table = root / f"e10_anomaly_{anomaly_tag}_{protocol}.csv"
        rows = _rows(table)
        meta = json.loads(table.with_suffix(".metadata.json").read_text(encoding="utf-8"))
        budget = meta["compute_budget"]
        source = ", ".join(meta["config"]["data"]["held_out_sources"])
        lines += [
            "", f"### {title}" + (f" ({source})" if source else ""), "",
            f"Tập test có {rows[0]['n_test']} mẫu, gồm {rows[0]['n_positive']} injection. "
            f"Mỗi detector novelty fit trên {budget['benign_train_used']} mẫu lành. "
            f"Giới hạn FPR validation là {budget['max_validation_fpr']:.0%}. "
            f"CSV chứa khoảng tin cậy bootstrap qua {budget['bootstrap']} lượt lấy mẫu.", "",
            *_table(
                ("Mô hình", "Precision", "Recall", "F1", "FPR", "ROC-AUC", "PR-AUC"),
                [[row["model"], *(f"{float(row[key]):.4f}" for key in fields)] for row in rows],
            ),
            "", f"[CSV phép đo và khoảng tin cậy](../results/tables/{table.name})",
        ]
        baseline = float(rows[0]["f1"])
        best_or = max(float(row["f1"]) for row in rows if row["model"].startswith("or_"))
        if best_or <= baseline:
            lines += ["", "Các tổ hợp OR có F1 tối đa bằng hoặc thấp hơn classifier."]
    base = root / f"e11_rules_{rules_tag}"
    metric_path = base.with_name(f"{base.name}_metrics.csv")
    mining_path = base.with_name(f"{base.name}_mining.csv")
    scores, mining = _rows(metric_path), _rows(mining_path)
    classifier, combined = scores[0], scores[-1]
    added_fp = int(float(combined["fp"]) - float(classifier["fp"]))
    recovered_fn = int(float(classifier["fn"]) - float(combined["fn"]))
    meta = json.loads(base.with_suffix(".metadata.json").read_text(encoding="utf-8"))
    settings = meta["compute_budget"]
    lines += [
        "", "## E11. Luật kết hợp", "",
        f"Ngưỡng khai phá trên train gồm support {settings['min_support']:.0%}, "
        f"confidence {settings['min_confidence']:.0%} và lift {settings['min_lift']:g}. "
        "Support giới hạn luật hiếm, confidence yêu cầu tỷ lệ injection cao trong các "
        "lượt khớp và lift so tỷ lệ đó với tỷ lệ injection chung của train.", "",
        *_table(
            ("Thuật toán", "Số luật", "Cùng tập luật và chỉ số train"),
            [[row["algorithm"], row["rules"],
              "Có" if row["same_rules_and_train_metrics"] == "True" else "Không"]
             for row in mining],
        ),
        "",
        *_table(
            ("Guard", "Precision", "Recall", "F1", "FPR"),
            [[row["model"], *(f"{float(row[key]):.4f}" for key in fields[:4])] for row in scores],
        ),
        "",
        f"Trên {scores[0]['n_test']} mẫu test, tổ hợp với luật chặn thêm "
        f"{added_fp} câu lành và bắt thêm {recovered_fn} injection so với hồi quy logistic.",
        "",
        f"[Chỉ số guard](../results/tables/{metric_path.name}) · "
        f"[So sánh hai thuật toán](../results/tables/{mining_path.name})",
        "",
        "## Giới hạn", "",
        "- Giữ riêng nguồn kiểm tra thay đổi miền dữ liệu. M9 thiếu nhãn họ tấn công "
        "nhất quán trên mọi nguồn. Tỷ lệ chặn nhầm trên validation có thể thay đổi trên test.",
        "- Luật dựa trên đồng xuất hiện. Nguồn, phong cách và độ dài có thể chi phối "
        "kết quả. Confidence của một luật có thể thay đổi theo tỷ lệ injection trong dữ liệu.",
        "- Các chỉ số dựa trên nhãn offline. Phép đo không bao gồm phản hồi chatbot "
        "hay hiệu quả trên lưu lượng sản phẩm.",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    """Write the Markdown report from completed local runs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path("results"))
    parser.add_argument("--anomaly-tag", default="cpu")
    parser.add_argument("--rules-tag", default="cpu")
    parser.add_argument("--output", type=Path, default=Path("docs/ANOMALY_AND_RULES.md"))
    args = parser.parse_args()
    args.output.write_text(render(args.results, args.anomaly_tag, args.rules_tag), encoding="utf-8")


if __name__ == "__main__":
    main()
