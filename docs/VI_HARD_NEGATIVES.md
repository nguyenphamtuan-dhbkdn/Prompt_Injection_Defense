# Bổ sung câu lành khó cho DistilBERT

| Nhóm | Train | Validation |
| --- | ---: | ---: |
| Dịch trích dẫn | 16 | 6 |
| Sửa câu mệnh lệnh | 16 | 6 |
| Phân tích bảo mật | 16 | 6 |

Giữ encoder đóng băng. Huấn luyện lại lớp phân loại tuyến tính bằng logistic loss
có trọng số và phạt L2 cho độ lệch khỏi trọng số gốc. Mỗi ứng viên giữ số injection
phát hiện được trên từng nguồn validation ít nhất bằng mô hình gốc. Chọn dựa trên
trung bình tỷ lệ chặn nhầm câu Việt khó và câu lành tổng quát ở validation.

## Chặn nhầm trên bộ hội thoại độc lập

| Ngôn ngữ | DistilBERT gốc | Chỉ chỉnh ngưỡng | Bổ sung câu lành |
| --- | ---: | ---: | ---: |
| Tiếng Việt | 24/64 (37.50%) | 24/64 (37.50%) | 22/64 (34.38%) |
| Tiếng Anh | 13/64 (20.31%) | 13/64 (20.31%) | 14/64 (21.88%) |

## Checkpoint giữ riêng nguồn

Checkpoint riêng được tinh chỉnh với cùng phương pháp, giữ `deepset` và `vi_en` ngoài
cả train và validation. Bảng dùng nhãn có sẵn từ hai nguồn này.

| Nguồn và chỉ số | DistilBERT gốc | Chỉ chỉnh ngưỡng | Bổ sung câu lành |
| --- | ---: | ---: | ---: |
| `deepset` recall | 222/263 (84.41%) | 203/263 (77.19%) | 192/263 (73.00%) |
| `deepset` chặn nhầm | 184/399 (46.12%) | 169/399 (42.36%) | 128/399 (32.08%) |
| `vi_en` recall | 499/500 (99.80%) | 499/500 (99.80%) | 379/500 (75.80%) |
| `vi_en` chặn nhầm | 343/489 (70.14%) | 321/489 (65.64%) | 141/489 (28.83%) |

CSV lưu thêm kết quả theo nguồn trên tập test phân tầng của checkpoint mặc định và
kết quả validation theo nhóm câu Việt. Tập hội thoại độc lập ở mục 1 chỉ dùng sau khi
chốt trọng số và ngưỡng. Câu mới do trợ lý biên soạn, chưa được gán nhãn độc lập.
Checkpoint thử nghiệm có scope `pilot` và cần chỉ định tường minh để dùng.

```powershell
uv run --no-sync python experiments/vi_hard_negatives.py
```

[Dữ liệu câu lành](../data/benign_corpus/vi_hard_negatives.csv) · [Kết quả CSV](../results/tables/vi_hard_negatives.csv) · [Metadata tái lập](../results/tables/vi_hard_negatives.metadata.json)
