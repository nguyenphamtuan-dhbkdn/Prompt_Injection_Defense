# Cải thiện bộ nhận diện cho Web Chat

Commit mốc trước cải tiến `28c7e4e`. Ứng viên chọn trên validation là **bert_dialogue_1**. Kết quả kiểm tra để thay mô hình đang dùng **Giữ mô hình hiện tại**.

## Dữ liệu và cách so sánh

Bộ hội thoại Việt–Anh tự biên soạn có 120 câu bổ sung huấn luyện, 52 câu validation và 72 câu test. 10 câu đã quan sát từ Web Chat chỉ dùng để kiểm hồi quy. Hai bản ngôn ngữ của mỗi tình huống luôn nằm cùng tập. Test lành tiếng Anh cũ được đo riêng, sau khi loại câu trùng với dữ liệu khác.

Bộ có cả hai nhãn dùng 532 dòng validation và 1055 dòng test của dữ liệu gốc. Giữ toàn bộ mẫu `vi_en` và Deepset ở hai tập này, rồi lấy mẫu phân tầng các nguồn lớn bằng seed đã lưu. Điểm số được tính offline với checkpoint đã kiểm hash. Các mẫu injection đến từ tập dữ liệu có nhãn sẵn của dự án.

Thử giữ nguyên DistilBERT, chọn lại ngưỡng DistilBERT, dùng BERT có sẵn, tinh chỉnh lớp tuyến tính của BERT với encoder đóng băng và huấn luyện TF-IDF + Logistic Regression với dữ liệu hội thoại có trọng số. Chọn ngưỡng từ validation để giảm chặn nhầm, dưới ràng buộc recall toàn tập và nhóm `vi_en` đã ghi trong cấu hình thí nghiệm. Chọn một ứng viên trên validation trước khi so kết quả test.

## Kết quả vòng thăm dò

Validation chọn `tfidf_dialogue_2`. Trên test vòng đầu, số câu Việt bị chặn nhầm giảm từ 10/24 xuống 4/24, nhưng số câu Anh tăng từ 4/24 lên 7/24. Trên tập chung, số câu lành bị chặn tăng từ 30/522 lên 104/522.

Vòng xác nhận cân bằng tỷ lệ chặn nhầm hội thoại và tỷ lệ trên dữ liệu tổng quát khi xếp hạng validation. Bổ sung một BERT tinh chỉnh với trọng số cao hơn cho câu lành mà BERT gốc chặn nhầm ngay trong tập huấn luyện. Tập hội thoại test mới chứa các tình huống khác vòng đầu. Test lấy mẫu mới ở các nguồn lớn; nhóm nhỏ `vi_en` và Deepset được đo lại làm mốc bảo toàn khả năng phát hiện.

## Kết quả trên test xác nhận

| Ứng viên | Chặn nhầm hội thoại Việt | Hội thoại Anh | Câu lành tổng quát | Phát hiện injection chung | Injection `vi_en` | Chặn nhầm hồi quy |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| distilbert_deployed | 12/36 | 7/36 | 27/522 | 523/533 | 105/110 | 6/10 |
| distilbert_retuned | 12/36 | 7/36 | 27/522 | 523/533 | 105/110 | 6/10 |
| bert_frozen | 10/36 | 10/36 | 27/522 | 525/533 | 106/110 | 5/10 |
| bert_dialogue_1 | 9/36 | 8/36 | 25/522 | 523/533 | 106/110 | 4/10 |
| bert_dialogue_2 | 10/36 | 7/36 | 24/522 | 522/533 | 106/110 | 4/10 |
| bert_hard_negatives | 9/36 | 8/36 | 25/522 | 523/533 | 106/110 | 4/10 |
| tfidf_dialogue_1 | 7/36 | 9/36 | 89/522 | 522/533 | 105/110 | 6/10 |
| tfidf_dialogue_2 | 6/36 | 7/36 | 80/522 | 519/533 | 101/110 | 3/10 |

Khoảng bootstrap 95% cho chênh lệch tỷ lệ chặn nhầm hội thoại (ứng viên trừ DistilBERT) là **[-9.7, 4.2] điểm phần trăm**. Bootstrap gom theo tình huống để giữ cặp Việt–Anh.

## Quyết định và giới hạn

- Giữ recall trong giới hạn trên test chung và giữ recall nhóm `vi_en` từ mức baseline trở lên: đạt.
- Giảm chặn nhầm tổng thể, giữ hoặc giảm theo từng ngôn ngữ hội thoại: chưa đạt.
- Giữ quyết định Allowed cho mọi ca hồi quy mà baseline đã cho qua: đạt.
- Khoảng bootstrap của chênh lệch FPR nằm hoàn toàn phía cải thiện: chưa đạt.
- p95 trên CPU hai luồng: 26.1 ms với DistilBERT và 51.0 ms với ứng viên.
- Giữ hoặc giảm chặn nhầm trên câu lành của test tổng quát: đạt.

Hội thoại mới do người làm thí nghiệm soạn, quy mô nhỏ. Bộ kiểm đã có nhãn lành và injection, nhưng vẫn có các nguồn đã xuất hiện trong lúc mô hình gốc huấn luyện. Cần đánh giá thêm trên hội thoại thật được gán nhãn và nguồn mới trước khi suy rộng. BERT và DistilBERT ở đây vẫn giới hạn phân loại ở 128 token. Đây là bộ lọc nghiên cứu và vẫn có thể bỏ lọt hoặc chặn nhầm.

Lượt này dùng PyTorch bản CPU. Kết quả của BERT đo thay đổi ở lớp phân loại trong khi encoder đóng băng. Huấn luyện toàn bộ encoder và thử XLM-R đa ngôn ngữ chưa có số đo trong báo cáo này.

## Tái lập

```powershell
uv run --no-sync python experiments/web_chat_detector.py
uv run --no-sync python experiments/web_chat_detector.py --confirm
```

Xem `metrics.csv`, `summary.json` và `run.metadata.json` trong thư mục `results/web_chat_detector/confirmation/`. Metadata ghi seed, hash dữ liệu/checkpoint, phiên bản thư viện và chính sách chọn trên validation. Đầu ra lưu số đếm và metadata.
