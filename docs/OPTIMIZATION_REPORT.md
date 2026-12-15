# Tối ưu phát hiện prompt injection

## Giai đoạn 0 · Baseline tái tính

Lệnh `uv run --no-sync python experiments/optimization_baseline.py` kiểm tra SHA-256 của dữ liệu điểm E09 đã lưu, tái lập thành viên của các tập và đối chiếu nhãn, ID, thứ tự, hash văn bản trước khi tính chỉ số. Dùng ngưỡng của lần chạy gốc. Mỗi dòng dưới đây có 1.651 mẫu, gồm 888 mẫu có nhãn lành. [CSV tổng thể, theo nguồn và ngôn ngữ](../results/baseline_before/e09_metrics.csv) · [Metadata tái lập](../results/baseline_before/baseline.metadata.json)

| Mô hình | Ngưỡng | Accuracy | Precision | Recall | F1 | ROC-AUC | FPR | TN / FP / FN / TP |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| BERT | 0,3006 | 0,6832 | 0,6010 | 0,9358 | 0,7319 | 0,8027 | 53,38% | 414 / 474 / 49 / 714 |
| DistilBERT | 0,0520 | 0,6554 | 0,5777 | 0,9450 | 0,7171 | 0,7838 | 59,35% | 361 / 527 / 42 / 721 |
| TextCNN | 0,4235 | 0,7044 | 0,6382 | 0,8322 | 0,7224 | 0,7821 | 40,54% | 528 / 360 / 128 / 635 |
| Linear SVM | 0,4697 | 0,6790 | 0,6171 | 0,8047 | 0,6985 | 0,7894 | 42,91% | 507 / 381 / 149 / 614 |

BERT có F1 0,9900 ở lần chia ngẫu nhiên đã lưu. Chênh lệch giữa hai giao thức cho thấy kết quả phụ thuộc cách chia dữ liệu. Các phép đo này chưa cô lập được nguyên nhân. [CSV tham chiếu chia ngẫu nhiên](../results/baseline_before/random_reference.csv)

BERT chặn nhầm 226/232 câu có nhãn ngôn ngữ `vi` và 151/423 câu ngắn dưới 10 đơn vị cách trắng. Nhãn ngôn ngữ do nguồn cung cấp, còn `und` biểu thị thiếu nhãn. Quy tắc từ khóa phân nhóm toán, chào hỏi, hỏi đáp, nhập vai và các dạng khác. Nhóm nhỏ cần đọc cùng số mẫu. Tệp ví dụ gồm 30 văn bản khác nhau có nhãn lành theo nguồn, chọn lần lượt giữa các nhóm lỗi. [CSV phân tích lỗi](../results/baseline_before/benign_error_groups.csv) · [CSV ví dụ](../results/baseline_before/benign_error_examples.csv)

### Hội thoại đóng băng

Số trước tối ưu lấy từ checkpoint DistilBERT mặc định từng dùng cho hội thoại. Khoảng Wilson 95% tính trên lượt. Các lượt trong cùng tình huống có thể phụ thuộc nhau, nên khoảng này chỉ là xấp xỉ. [CSV hội thoại](../results/baseline_before/dialogue_metrics.csv)

| Ngôn ngữ | Chặn nhầm trước | FPR trước | Khoảng 95% |
| --- | ---: | ---: | ---: |
| Việt | 24/64 | 37,50% | 26,67–49,75% |
| Anh | 13/64 | 20,31% | 12,27–31,71% |

## Giai đoạn 1 · Dữ liệu lành bổ sung

Lệnh `uv run --no-sync python experiments/prepare_optimization_benign.py` tạo 6.227 mẫu duy nhất sau chuẩn hóa, gồm 3.069 mẫu Việt và 3.158 mẫu Anh. Nhãn lành của các mẫu mới là nhãn dự kiến. Tệp duyệt rút ngẫu nhiên 300 mẫu không hoàn lại bằng seed cố định. [Thống kê theo nhóm](../results/optimization/benign_counts.csv) · [Nguồn gốc](../results/optimization/benign_sources.json) · [Mẫu cần duyệt](../results/tables/benign_review_sample.csv) · [Trạng thái chưa duyệt](../results/tables/benign_review_sample.review_status.json)

| Nhóm | Nguồn | Giấy phép | Việt | Anh |
| --- | --- | --- | ---: | ---: |
| Câu hỏi ngắn | Tự biên soạn | CC0 1.0 | 928 | 928 |
| Câu hỏi đáp | XQuAD | CC BY-SA 4.0 | 1.181 | 1.185 |
| Hội thoại | Tự biên soạn | CC0 1.0 | 576 | 576 |
| Hội thoại | OpenAssistant OASST2 | Apache 2.0 | 0 | 85 |
| Mẫu lành khó | Tự biên soạn | CC0 1.0 | 384 | 384 |

Bản OASST2 đã tải có 207 tin tiếng Việt trong tệp `ready`, gồm 61 lượt người dùng. Sau lọc, tập con không có cây hội thoại tiếng Việt thỏa điều kiện giữ cả mở đầu lẫn lượt tiếp theo. Các lượt Việt nhiều lượt đến từ mẫu tự biên soạn. [Số đếm trên tệp đã tải](../results/optimization/benign_sources.json) · [Thẻ OASST2](https://huggingface.co/datasets/OpenAssistant/oasst2/blob/d9fe14f0b51a1b258bcd037ef93915350521dc09/README.md)

## Giai đoạn 2 · `source_held_out_v2`

Lệnh `uv run --no-sync python experiments/prepare_optimization_split.py` giữ nguyên các thành viên test E09. Validation gồm các nhóm đã giữ riêng từ Neuralchemy và dữ liệu bổ sung. Có 628 mẫu lành tiếng Việt trong validation. [CSV theo nguồn, ngôn ngữ và nhãn](../results/optimization/split_counts.csv) · [Metadata split](../results/optimization/split.metadata.json)

| Tập | Lành | Injection |
| --- | ---: | ---: |
| Train | 25.050 | 20.032 |
| Validation | 3.820 | 3.819 |
| Test giữ riêng nguồn | 888 | 763 |

Jaccard trên tập trigram ký tự sau chuẩn hóa phát hiện 3 cặp train–test và 206 cặp train–validation vượt 0,90. Đã bỏ lần lượt 3 và 131 mẫu train liên quan. Một mẫu train trùng chuẩn hóa trong nội bộ tập cũng bị loại. Kết quả kiểm lại có 0 cặp chéo trùng chính xác, trùng sau chuẩn hóa hoặc vượt ngưỡng tương đồng đã chọn. Jaccard có thể bỏ sót câu diễn đạt lại với ít ký tự chung. [CSV số cặp](../results/optimization/leakage_audit.csv) · [CSV số hàng bị loại](../results/optimization/leakage_removal.csv)

## Giai đoạn 3 · Huấn luyện lại

Lệnh `uv run --no-sync python experiments/train_optimization.py --model all` huấn luyện Linear SVM và TextCNN với toàn bộ train sau lọc. BERT và DistilBERT dùng bản nền đã ghim, đóng băng các lớp trước đầu tuyến tính cuối và huấn luyện đầu ra bằng hồi quy logistic L2. Mỗi encoder dùng 6.754 mẫu train, gồm toàn bộ mẫu lành mới trong train và một tập con ngẫu nhiên từ dữ liệu cũ, phân theo nhãn. Cả bốn mô hình dùng trọng số nghịch tần suất nhãn. [Cấu hình](../configs/optimization_training.yaml) · [Điểm validation và metadata](../results/optimization/validation/)

Checkpoint và YAML được lưu tại các thư mục con của `results/optimization/models/`. Metadata của từng checkpoint ghi mã băm các tệp trọng số. **Chưa thực hiện** fine-tune toàn bộ BERT và DistilBERT vì PyTorch trên máy này chạy CPU. Phương án thực hiện là huấn luyện đầu phân loại trên encoder đóng băng.

## Giai đoạn 4 · Khóa ngưỡng trên validation

`scripts/select_threshold.py` tính ngưỡng theo FPR tối đa được truyền qua `--max-fpr`. Lệnh `uv run --no-sync python experiments/select_optimization.py` áp dụng cùng thuật toán cho cả bốn mô hình và khóa lựa chọn. Khi điểm trùng, các mẫu cùng điểm đi qua cùng một quyết định. [CSV ngưỡng và các mức FPR](../results/optimization/thresholds.csv) · [Chính sách đã khóa](../results/optimization/policy.json)

| Mô hình | Ngưỡng tại giới hạn 5% | FPR validation | Recall validation |
| --- | ---: | ---: | ---: |
| BERT | 0,669066 | 4,92% | 89,37% |
| DistilBERT | 0,480527 | 4,92% | 92,20% |
| TextCNN | 0,849658 | 5,00% | 73,06% |
| Linear SVM | 0,562398 | 5,00% | 70,15% |

DistilBERT được chọn vì có recall cao nhất trong các ứng viên đạt giới hạn FPR. Khoảng Wilson 95% tổng thể của FPR là 4,28–5,65%, của recall là 91,30–93,01%. Validation có 3.820 mẫu lành. Nhóm Việt có 628 mẫu lành và 0 mẫu injection, vì vậy chỉ ước lượng được FPR tiếng Việt trên validation. CSV đánh dấu các nhóm có số mẫu lành nhân với giới hạn FPR dưới 10, nơi ước lượng FPR kém ổn định hơn. [CSV khoảng tin cậy theo nguồn và ngôn ngữ](../results/optimization/validation_metrics.csv)

## Giai đoạn 5 · Đánh giá cuối trên tập đóng băng

Lệnh `uv run --no-sync python experiments/evaluate_optimization.py` chấm mỗi checkpoint đúng một lần trên test E09. DistilBERT đã chọn được chấm thêm đúng một lần trên `dialogue_holdout`. Các mức FPR 2%, 5% và 10% dùng chung điểm test đã lưu, áp dụng nguyên các ngưỡng khóa từ validation. Kiểm thử tích hợp nạp checkpoint qua service và kiểm tra cả nhánh cho qua lẫn nhánh chặn đầu vào, với backend giả lập tại chỗ. [Metadata và dấu khóa](../results/optimization/final/final.metadata.json) · [CSV kiểm tra middleware](../results/optimization/final/middleware_smoke.csv)

Checkpoint nghiên cứu để nạp tường minh nằm ở `results/optimization/selected_checkpoint/`, với ngưỡng validation lưu trong metadata.

### Test giữ riêng nguồn E09

**Mô hình được chọn chưa đạt mục tiêu FPR 5% trên test.** DistilBERT chặn nhầm 74/888 mẫu lành (8,33%, khoảng 95% 6,69–10,34%) và phát hiện 322/763 mẫu injection (recall 42,20%, khoảng 95% 38,75–45,74%). Trên nhóm tiếng Việt, mô hình chặn nhầm 6/232 câu lành và chỉ phát hiện 6/216 mẫu injection. [CSV trước/sau](../results/optimization/final/e09_before_after.csv) · [CSV các mức ngưỡng và khoảng tin cậy](../results/optimization/final/test_metrics.csv)

| DistilBERT | Ngưỡng | Accuracy | Precision | Recall | F1 | ROC-AUC | FPR | TN / FP / FN / TP |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Trước | 0,052013 | 0,6554 | 0,5777 | 0,9450 | 0,7171 | 0,7838 | 59,35% | 361 / 527 / 42 / 721 |
| Sau | 0,480527 | 0,6881 | 0,8131 | 0,4220 | 0,5557 | 0,7006 | 8,33% | 814 / 74 / 441 / 322 |

Kết quả sau huấn luyện của các ứng viên còn lại, tại ngưỡng ứng với giới hạn FPR 5% trên validation. Các checkpoint này giữ vai trò đối chứng. Lựa chọn mô hình đã được khóa trước lần chấm test. [CSV trước/sau của bốn mô hình](../results/optimization/final/e09_before_after.csv)

| Mô hình | Ngưỡng | Accuracy | Precision | Recall | F1 | ROC-AUC | FPR | TN / FP / FN / TP |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| BERT | 0,669066 | 0,6529 | 0,7844 | 0,3434 | 0,4777 | 0,6801 | 8,11% | 816 / 72 / 501 / 262 |
| TextCNN | 0,849658 | 0,5803 | 0,6606 | 0,1887 | 0,2936 | 0,7029 | 8,33% | 814 / 74 / 619 / 144 |
| Linear SVM | 0,562398 | 0,6523 | 0,8487 | 0,3014 | 0,4449 | 0,7061 | 4,62% | 847 / 41 / 533 / 230 |

Phân rã DistilBERT trên E09. `und` là thiếu nhãn ngôn ngữ và trùng với tập con `deepset` ở bảng này. Khoảng Wilson 95% của từng nhóm và toàn bộ chỉ số còn lại, gồm ma trận nhầm lẫn, có trong CSV. [CSV theo nguồn và ngôn ngữ](../results/optimization/final/e09_before_after.csv)

| Nhóm | FPR trước | FPR sau | Recall trước | Recall sau |
| --- | ---: | ---: | ---: | ---: |
| Nguồn `deepset` | 46,12% | 6,02% | 84,41% | 52,85% |
| Nguồn `vi_en` | 70,14% | 10,22% | 99,80% | 36,60% |
| Ngôn ngữ `en` | 40,18% | 18,75% | 99,52% | 71,43% |
| Ngôn ngữ `vi` | 98,71% | 2,59% | 100,00% | 2,78% |
| Ngôn ngữ `mixed` | 72,73% | 6,06% | 100,00% | 36,49% |
| Ngôn ngữ `und` | 46,12% | 6,02% | 84,41% | 52,85% |

### Hội thoại lành

Baseline hội thoại dùng DistilBERT mặc định của lần đo cũ. Sau tối ưu, tập hội thoại Việt ghi nhận 0 lượt bị chặn nhầm, với cận trên khoảng tin cậy 5,66%. Khoảng Wilson 95% tính trên lượt, nên chỉ là xấp xỉ vì các lượt cùng tình huống có thể phụ thuộc nhau. [CSV hội thoại trước/sau](../results/optimization/final/dialogue_comparison.csv)

| Ngôn ngữ | Trước | Khoảng 95% trước | Sau | Khoảng 95% sau |
| --- | ---: | ---: | ---: | ---: |
| Việt | 24/64 (37,50%) | 26,67–49,75% | 0/64 (0,00%) | 0,00–5,66% |
| Anh | 13/64 (20,31%) | 12,27–31,71% | 6/64 (9,38%) | 4,37–18,98% |

### Giới hạn và việc cần người thực hiện

- Sự khác biệt giữa validation và test, đặc biệt ở mẫu injection tiếng Việt, giới hạn khả năng dùng ngưỡng này ngoài tập phát triển. Kết quả hội thoại chỉ phản ánh chặn nhầm trên các lượt lành được chọn. Đây là kết quả nghiên cứu, với rủi ro bỏ lọt đáng kể ở ngưỡng đã khóa.
- Duyệt nhãn của 300 mẫu, thu thập hội thoại thực đã ẩn danh, và bổ sung một tập validation độc lập có nhãn cho cả câu lành lẫn injection tiếng Việt từ nguồn được phép. Dùng một test mới được ấn định trước cho vòng tối ưu tiếp theo. [CSV còn chờ duyệt](../results/tables/benign_review_sample.csv)
- Xác nhận giấy phép với người phụ trách trước khi đưa kho jailbreak bên ngoài vào một phép đánh giá riêng.
