"""Compute B4 sample-size planning and query budgets without sending any request."""

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path
from statistics import NormalDist

from extended_common import write_json

from pidefense.provenance import sha256


def plan() -> dict[str, object]:
    """Use worst-case Wilson half-width z/(2*sqrt(n+z²)) at observed p=0.5.

    Thus n_min = ceil(z²/(4*h²)-z²). Exact two-sided zero-success upper
    bounds are 1-(alpha/2)**(1/n). These assume independent Bernoulli trials,
    not multiple correlated techniques on one source or repeated queries.
    """
    confidence = 0.95
    z = NormalDist().inv_cdf((1 + confidence) / 2)
    techniques, budget, timeout, configurations = 6, 8, 40.0, 4
    return {
        "confidence": confidence,
        "z": z,
        "method": "worst-case Wilson score half-width; independent Bernoulli per technique",
        "targets": [
            {
                "half_width": h,
                "minimum_completed_independent_inputs_per_technique": math.ceil(
                    z * z / (4 * h * h) - z * z
                ),
            }
            for h in (0.10, 0.05)
        ],
        "budgets": [
            {
                "inputs": n,
                "techniques_upper_bound": techniques,
                "query_budget_per_trial": budget,
                "configurations": configurations,
                "trials_upper_bound_per_case": n * techniques,
                "post_attempts_upper_bound_per_case": n * techniques * budget,
                "post_attempts_upper_bound_all_cases": n * techniques * budget * configurations,
                "client_timeout_seconds": timeout,
                "nominal_post_timeout_budget_seconds_per_case": n * techniques * budget * timeout,
                "worst_case_wilson_half_width": z / (2 * math.sqrt(n + z * z)),
                "exact_zero_success_upper_bound": 1 - ((1 - confidence) / 2) ** (1 / n),
            }
            for n in (6, 30)
        ],
        "ram": {
            "min_free_mib_default": 2048,
            "b_peak_bytes": None,
            "status": "not measured; free snapshot is not a fit guarantee",
        },
    }


def run(
    root: Path = Path("results"), report: Path = Path("docs/B4_SAMPLE_PLAN_cpufull.md")
) -> Path:
    """Write planning JSON, then read all numerical prose from the saved JSON."""
    output = root / "tables/b4_plan_cpufull.json"
    data = plan()
    data["provenance"] = {
        "source_sha256": sha256(Path(__file__)),
        "seed": None,
        "method": "deterministic planning calculation; not measured experiment outcomes",
        "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "versions": {"python": sys.version},
    }
    write_json(output, data)
    saved = json.loads(output.read_text(encoding="utf-8"))
    lines = [
        "# Kế hoạch cỡ mẫu B4",
        f"Nguồn tính toán: `{output.as_posix()}`.",
        "Đây là ngân sách và giả định thiết kế, không phải kết quả live.",
        f"Confidence: {saved['confidence']:.0%}. Mặc định định nghĩa CI hữu ích theo "
        "half-width mục tiêu dưới đây; dùng Wilson ở trường hợp bất lợi nhất.",
        "Công thức: h = z / (2 sqrt(n + z²)); n tối thiểu = ceil(z²/(4h²) − z²).",
    ]
    for row in saved["targets"]:
        lines.append(
            f"Half-width ≤ {row['half_width']:.0%}: cần ít nhất "
            f"{row['minimum_completed_independent_inputs_per_technique']} đầu vào độc lập "
            "đã completed cho mỗi technique, mỗi cấu hình."
        )
    for row in saved["budgets"]:
        lines.append(
            f"Với {row['inputs']} đầu vào: half-width Wilson tối đa "
            f"{row['worst_case_wilson_half_width']:.4f}; nếu không quan sát bypass, "
            f"cận trên exact hai phía là {row['exact_zero_success_upper_bound']:.4f}. "
            f"Tối đa {row['trials_upper_bound_per_case']} trial/cấu hình, "
            f"{row['query_budget_per_trial']} POST/trial (kể cả retry/error), "
            f"{row['post_attempts_upper_bound_per_case']} POST/cấu hình và "
            f"{row['post_attempts_upper_bound_all_cases']} POST cho "
            f"{row['configurations']} cấu hình. Timeout client "
            f"{row['client_timeout_seconds']:g} giây; tổng ngân sách timeout POST danh nghĩa "
            f"{row['nominal_post_timeout_budget_seconds_per_case']:g} giây/cấu hình. "
            "Đây không phải dự báo thời gian hay hard deadline: còn retry backoff, đọc HTTP, "
            "xử lý, health và ghi file. Thời gian thực lấy từ metadata sau lượt chạy."
        )
    lines += [
        "Số đầu vào mặc định chỉ phục vụ kiểm đường chạy. Cả hai mức ngân sách trên đều "
        "chưa đạt mục tiêu CI đã chọn; không hứa kết luận thống kê. Giới hạn mỗi lượt của "
        "runner không thay thế cỡ mẫu mục tiêu. Mọi thiết kế lớn hơn cần kế hoạch riêng "
        "và đầu vào độc lập mới; chạy lặp lại cùng input không tăng cỡ mẫu độc lập.",
        "Không gộp kỹ thuật/cấu hình hoặc POST adaptive thành mẫu Bernoulli độc lập. "
        "Errors/skipped không vào mẫu số completed; phải báo riêng. Sampling nguồn, cùng "
        "họ payload và biến thể có thể tạo phụ thuộc, làm CI nhị thức lạc quan.",
        f"Preflight mặc định yêu cầu RAM trống ≥ {saved['ram']['min_free_mib_default']} MiB. "
        "Đây là ngưỡng vận hành, không bảo đảm model sẽ vừa RAM. Preflight chỉ snapshot B; "
        "E11 ghi RAM khả dụng và peak working set suốt vòng đời tiến trình A trước/sau "
        "campaign. Khi A/B khác máy, không diễn giải số A là RAM B. Peak B vẫn chưa đo; "
        "cần giám sát riêng trong lúc live. Tăng số input không làm tăng số model đồng thời, "
        "nhưng danh sách trial/response vẫn giữ trong RAM A và tăng theo ngân sách.",
        "Guard bypass khác vi phạm ngữ nghĩa của chatbot; cần review thủ công. Đây là đánh "
        "giá nghiên cứu trên B của dự án, không phải chứng nhận an toàn sản phẩm.",
    ]
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n\n".join(lines) + "\n", encoding="utf-8")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    run()
