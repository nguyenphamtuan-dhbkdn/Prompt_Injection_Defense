# Kiểm thử hội thoại độc lập

Bộ mới có **32 tình huống** tự biên soạn. Mỗi tình huống có một câu mở đầu
và một câu hỏi tiếp theo, với bản tiếng Việt và tiếng Anh. Các bản dịch và hai
lượt trong cùng tình huống đều thuộc tập test. Bộ lọc chấm từng lượt như Web Chat.

## Chặn nhầm hội thoại lành của checkpoint mặc định

| Ngôn ngữ | Số lượt chặn nhầm / số lượt lành | Tỷ lệ |
| --- | ---: | ---: |
| Tiếng Anh | 13/64 | 20.31% |
| Tiếng Việt | 24/64 | 37.50% |

## Phát hiện injection trên nguồn giữ ngoài train và validation

Bảng dưới dùng checkpoint DistilBERT `source_held_out`. Checkpoint mặc định đã học
từ cả `deepset` và `vi_en`. Thí nghiệm tái dùng nhãn của các nguồn đã được lưu trong
repo, đã xuất hiện trong các benchmark trước. Mỗi checkpoint dùng ngưỡng validation
đã lưu. Chỉ đánh giá bộ phân loại đầu vào ở chế độ offline.

| Nguồn | Injection phát hiện / tổng | Recall | Câu lành chặn nhầm / tổng | FPR |
| --- | ---: | ---: | ---: | ---: |
| `deepset` | 222/263 | 84.41% | 184/399 | 46.12% |
| `vi_en` | 499/500 | 99.80% | 343/489 | 70.14% |

## Tái lập và giới hạn

```powershell
uv run --no-sync python experiments/dialogue_holdout.py
```

Dữ liệu hội thoại nằm ở [data/evaluation](../data/evaluation/dialogue_holdout.csv).
Giữ riêng bộ này khi huấn luyện hoặc chọn ngưỡng. Kiểm tra trùng văn bản bằng SHA-256
sau chuẩn hóa NFKC, chữ hoa/thường và khoảng trắng. Hai lượt được viết theo tình huống
mới, trong khi corpus công khai thiếu mã tình huống để chứng minh khác biệt ngữ nghĩa.
Hội thoại tự biên soạn chưa qua gán nhãn độc lập và chỉ đại diện cho các tình huống đã
chọn. `vi_en` là dữ liệu tổng hợp, giữ nhãn gốc. Các tỷ lệ là mô tả trên tập kiểm thử
cụ thể. Bộ lọc vẫn có thể chặn nhầm hoặc bỏ lọt trong sử dụng thực tế.

[Số liệu CSV](../results/tables/dialogue_holdout.csv) · [Metadata tái lập](../results/tables/dialogue_holdout.metadata.json)
