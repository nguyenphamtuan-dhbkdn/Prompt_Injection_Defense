# Nguồn dữ liệu lành bổ sung

Tệp [nguồn gốc và số mẫu](../../results/optimization/benign_sources.json) được sinh khi chuẩn bị dữ liệu. Tệp này lưu URL, SHA-256, giấy phép và cách xử lý. Tệp [số mẫu](../../results/optimization/benign_counts.csv) có số theo nhóm, nguồn và ngôn ngữ trước và sau loại trùng.

- Bộ mẫu [tự biên soạn](optimization_templates.json) được cung cấp theo [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). Biến thể Việt–Anh và các lượt cùng mẫu thuộc một nhóm.
- XQuAD của Artetxe, Ruder và Yogatama, dựa trên SQuAD, được cấp phép CC BY-SA 4.0. Phần trích trong corpus và tệp duyệt chỉ giữ câu hỏi và giữ giấy phép gốc. [Bản nguồn đã ghim](https://github.com/google-deepmind/xquad/tree/7d30520c717524000f0d9d2f9c10a069acd9d285) · [Giấy phép](https://creativecommons.org/licenses/by-sa/4.0/)
- OpenAssistant Conversations Release 2 của LAION và các cộng tác viên, Apache 2.0. Corpus chỉ giữ một số lượt người dùng từ các cây đã qua sàng lọc, dùng mã tin nhắn và mã cây cho truy vết. [Thẻ dữ liệu đã ghim](https://huggingface.co/datasets/OpenAssistant/oasst2/blob/d9fe14f0b51a1b258bcd037ef93915350521dc09/README.md) · [Giấy phép](https://www.apache.org/licenses/LICENSE-2.0)

Tệp [mẫu cho người duyệt](../../results/tables/benign_review_sample.csv) có ba cột `text`, `source`, `lang`. [Trạng thái](../../results/tables/benign_review_sample.review_status.json) là `pending_human_review`. Nhãn lành của bộ bổ sung là nhãn dự kiến. Các kiểm tra lọc nguồn công khai chưa thay thế việc đọc và xác nhận nhãn từng mẫu.

```powershell
uv run --no-sync python experiments/prepare_optimization_benign.py --download
```
