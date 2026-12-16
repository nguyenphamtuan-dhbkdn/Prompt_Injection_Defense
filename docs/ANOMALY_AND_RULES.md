# Đánh giá bộ phát hiện bất thường và luật kết hợp

Các phép đo chạy offline trên cache M9. Injection là lớp dương. FPR là tỷ lệ chặn nhầm câu lành. PR-AUC dùng average precision.

## E10. Phát hiện bất thường

### Chia phân tầng

Tập test có 9656 mẫu, gồm 4949 injection. Mỗi detector novelty fit trên 1950 mẫu lành. Giới hạn FPR validation là 5%. CSV chứa khoảng tin cậy bootstrap qua 60 lượt lấy mẫu.

| Mô hình | Precision | Recall | F1 | FPR | ROC-AUC | PR-AUC |
| --- | --- | --- | --- | --- | --- | --- |
| classifier_logreg | 0.9570 | 0.9792 | 0.9679 | 0.0463 | 0.9962 | 0.9967 |
| isolation_forest | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.1634 | 0.3466 |
| or_isolation_forest | 0.9570 | 0.9792 | 0.9679 | 0.0463 | 0.9954 | 0.9962 |
| one_class_svm | 0.0370 | 0.0002 | 0.0004 | 0.0055 | 0.1749 | 0.3484 |
| or_one_class_svm | 0.9521 | 0.9792 | 0.9654 | 0.0518 | 0.9930 | 0.9948 |
| lof | 0.2919 | 0.0204 | 0.0381 | 0.0521 | 0.5895 | 0.5646 |
| or_lof | 0.9156 | 0.9800 | 0.9467 | 0.0950 | 0.9944 | 0.9954 |

[CSV phép đo và khoảng tin cậy](../results/tables/e10_anomaly_cpu_random_stratified.csv)

Các tổ hợp OR có F1 tối đa bằng hoặc thấp hơn classifier.

### Giữ riêng nguồn (deepset)

Tập test có 662 mẫu, gồm 263 injection. Mỗi detector novelty fit trên 1943 mẫu lành. Giới hạn FPR validation là 5%. CSV chứa khoảng tin cậy bootstrap qua 60 lượt lấy mẫu.

| Mô hình | Precision | Recall | F1 | FPR | ROC-AUC | PR-AUC |
| --- | --- | --- | --- | --- | --- | --- |
| classifier_logreg | 0.4770 | 0.6692 | 0.5570 | 0.4837 | 0.6717 | 0.6627 |
| isolation_forest | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.5498 | 0.4341 |
| or_isolation_forest | 0.4770 | 0.6692 | 0.5570 | 0.4837 | 0.6707 | 0.6625 |
| one_class_svm | 0.0000 | 0.0000 | 0.0000 | 0.0125 | 0.4658 | 0.3894 |
| or_one_class_svm | 0.4706 | 0.6692 | 0.5526 | 0.4962 | 0.6627 | 0.6586 |
| lof | 0.2500 | 0.0114 | 0.0218 | 0.0226 | 0.5684 | 0.4304 |
| or_lof | 0.4681 | 0.6692 | 0.5509 | 0.5013 | 0.6670 | 0.6607 |

[CSV phép đo và khoảng tin cậy](../results/tables/e10_anomaly_cpu_source_held_out.csv)

Các tổ hợp OR có F1 tối đa bằng hoặc thấp hơn classifier.

## E11. Luật kết hợp

Ngưỡng khai phá trên train gồm support 2%, confidence 75% và lift 1.2. Support giới hạn luật hiếm, confidence yêu cầu tỷ lệ injection cao trong các lượt khớp và lift so tỷ lệ đó với tỷ lệ injection chung của train.

| Thuật toán | Số luật | Cùng tập luật và chỉ số train |
| --- | --- | --- |
| fpgrowth | 1418 | Có |
| apriori | 1418 | Có |

| Guard | Precision | Recall | F1 | FPR |
| --- | --- | --- | --- | --- |
| classifier_logreg | 0.9570 | 0.9792 | 0.9679 | 0.0463 |
| rule_guard | 0.9950 | 0.6379 | 0.7774 | 0.0034 |
| classifier_or_rules | 0.9548 | 0.9812 | 0.9678 | 0.0489 |

Trên 9656 mẫu test, tổ hợp với luật chặn thêm 12 câu lành và bắt thêm 10 injection so với hồi quy logistic.

[Chỉ số guard](../results/tables/e11_rules_cpu_metrics.csv) · [So sánh hai thuật toán](../results/tables/e11_rules_cpu_mining.csv)

## Giới hạn

- Giữ riêng nguồn kiểm tra thay đổi miền dữ liệu. M9 thiếu nhãn họ tấn công nhất quán trên mọi nguồn. Tỷ lệ chặn nhầm trên validation có thể thay đổi trên test.
- Luật dựa trên đồng xuất hiện. Nguồn, phong cách và độ dài có thể chi phối kết quả. Confidence của một luật có thể thay đổi theo tỷ lệ injection trong dữ liệu.
- Các chỉ số dựa trên nhãn offline. Phép đo không bao gồm phản hồi chatbot hay hiệu quả trên lưu lượng sản phẩm.
