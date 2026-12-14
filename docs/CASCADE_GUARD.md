# Bộ lọc DistilBERT hai tầng

DistilBERT chấm mọi tin nhắn. Trong khoảng quanh ngưỡng đã hiệu chỉnh, BERT
chấm lại và quyết định nhãn. Ngoài khoảng đó, kết quả đến từ DistilBERT.
Validation giữ số ca injection phát hiện được theo từng nguồn ít nhất bằng tầng đầu
và dùng chặn nhầm trên hai nhóm câu lành để chọn khoảng. Tập kiểm thử giữ riêng
chỉ dùng sau khi chốt cấu hình.

| Tập đo | Chặn nhầm DistilBERT | Chặn nhầm hai tầng | Bỏ lọt DistilBERT | Bỏ lọt hai tầng |
| --- | ---: | ---: | ---: | ---: |
| Hội thoại tiếng Việt | 24/64 | 24/64 | — | — |
| Hội thoại tiếng Anh | 13/64 | 13/64 | — | — |
| Test phân tầng | 27/412 | 27/412 | 7/283 | 7/283 |
| Nguồn giữ riêng `deepset` | 184/399 | 181/399 | 41/263 | 45/263 |
| Nguồn giữ riêng `vi_en` | 343/489 | 334/489 | 1/500 | 1/500 |

P95 đo `guard.check()` cho từng tin nhắn trên CPU 2 luồng sau khởi động
ấm. Thời gian gồm tokenizer, DistilBERT, định tuyến và BERT khi được gọi. Mỗi tin
nhắn được đo ở cả hai phương án, luân phiên thứ tự giữa các tin. Phép đo loại trừ
thời gian tải checkpoint, HTTP và Ollama.

| Tập đo | Lượt gọi tầng hai | P95 DistilBERT | P95 hai tầng |
| --- | ---: | ---: | ---: |
| Hội thoại độc lập | 2/128 | 31.62 ms | 32.02 ms |
| Hội thoại và test phân tầng | 2/823 | 67.66 ms | 68.76 ms |
| Nguồn giữ riêng | 31/1651 | 45.38 ms | 49.89 ms |

Hai nguồn giữ riêng dùng cặp checkpoint đã được huấn luyện riêng ngoài hai nguồn
này. Các tỷ lệ phụ thuộc tập dữ liệu nghiên cứu. Policy sinh ra là tùy chọn thử nghiệm
cho đúng cặp checkpoint mặc định đã đo, có kiểm hash khi khởi động.

```powershell
uv run --no-sync python experiments/cascade_guard.py
```

[Kết quả CSV](../results/tables/cascade_guard.csv) · [Metadata](../results/tables/cascade_guard.metadata.json) · [Policy](../results/tables/cascade_policy.json)
