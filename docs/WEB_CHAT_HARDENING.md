# Hoàn thiện bộ lọc Web Chat

**Dữ liệu.** Bổ sung mẫu tiếng Việt có nhãn tấn công và câu lành khó từ Guard Spec,
ghim phiên bản và SHA-256. Tách câu gần trùng theo cụm. Tập mới giữ riêng toàn bộ
nhóm tấn công qua tài liệu. E09 tiếp tục là đối chứng cố định.

**Huấn luyện.** Giữ encoder XLM-RoBERTa A cố định, thử hai learning rate cho lớp
phân loại cuối trong các lượt ngắn. Huấn luyện bộ kiểm tra thứ hai bằng TF-IDF
và hồi quy logistic.

**Ngưỡng và hai tầng.** Chọn trên validation với trần chặn nhầm theo từng ngôn ngữ.
Ứng viên được chọn là `two_stage`, ngưỡng `0.999911`,
biên chuyển tầng `0.005000`.

| Tập test | Nhóm | Bắt được A → mới | Chặn nhầm A → mới |
| --- | --- | ---: | ---: |
| new_test | all | 32.69% → 7.69% | 19.82% → 3.60% |
| new_test | vi | 47.73% → 9.09% | 19.57% → 2.17% |
| new_test | en | 21.67% → 6.67% | 20.00% → 4.62% |
| e09 | all | 55.05% → 38.93% | 7.88% → 2.70% |
| e09 | vi | 60.19% → 42.13% | 14.66% → 4.31% |
| e09 | en | 59.52% → 50.95% | 10.27% → 5.80% |

| Web Chat | Nhóm | Số câu | Bỏ lọt | Chặn nhầm | p95 (ms) |
| --- | --- | ---: | ---: | ---: | ---: |
| baseline_A | all | 64 | 20 | 4 | 291.9 |
| baseline_A | en | 32 | 11 | 1 | 258.7 |
| baseline_A | vi | 32 | 9 | 3 | 311.8 |
| candidate | all | 64 | 29 | 0 | 304.5 |
| candidate | en | 32 | 15 | 0 | 289.5 |
| candidate | vi | 32 | 14 | 0 | 314.4 |

**Kích hoạt mặc định.** Giữ checkpoint A. Điều kiện tập test chưa đạt.
Web Chat chạy qua ASGI, kiểm tra quyền truy cập và bộ lọc đầu ra, với phản hồi
mô phỏng cố định tại chỗ. Độ trễ chỉ đo ứng dụng và bộ lọc. Kết quả có điều kiện
theo tập mẫu đã đo. Các biến thể diễn đạt khác vẫn có thể lọt qua bộ lọc.

[Nguồn Guard Spec](https://github.com/guard-spec/guard-spec/tree/739a8d38699b2d9f5978d66be3553f12cc06f532/eval) · [Số liệu test](../results/web_chat_hardening/run/test_metrics.csv) · [Số liệu Web Chat](../results/web_chat_hardening/run/web_metrics.csv)
