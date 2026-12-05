# Phân tích CPUFULL/FULL



Nguồn tổng hợp: `results/tables/analysis_cpufull.json`; SHA-256 `9e3365d9abf5c56eb93e38334d739598285792ed15bb96170764983a8467df04`.

Chỉ đọc CSV/JSON đã lưu; không huấn luyện, suy luận hay gửi truy vấn.

## Khoảng cách tổng quát hóa

Delta = random_stratified trừ source_held_out. Hai giao thức khác nguồn và phân bố nhãn; delta không phải ước lượng nhân quả của domain shift.

| model | random_minus_held_out_f1 | random_minus_held_out_roc_auc |
| --- | --- | --- |
| bert | 0.258055 | 0.196721 |
| char | 0.292007 | 0.213187 |
| combo | 0.289282 | 0.22064 |
| distilbert | 0.271986 | 0.2157 |
| length | 0.226388 | 0.240335 |
| logreg | 0.289282 | 0.22064 |
| rf | 0.367878 | 0.279337 |
| sgd | 0.303513 | 0.230938 |
| sgd_hinge | 0.2918 | 0.216491 |
| svm | 0.285079 | 0.208291 |
| textcnn | 0.257122 | 0.216028 |
| word | 0.329028 | 0.292124 |

Tụt f1 nhiều nhất: rf, delta 0.367878.

Tụt roc_auc nhiều nhất: word, delta 0.292124.

## Transformer so với cổ điển

Bảng cùng test đầy đủ theo từng giao thức; CPUFULL và encoder FULL có ngân sách huấn luyện khác nhau. CI E09 có điều kiện theo checkpoint đã fit, không bao gồm bất định huấn luyện. CI chồng nhau: KHÔNG kết luận hơn/kém. Không chồng CI cũng không tự thay thế kiểm định cặp hay hiệu chỉnh đa so sánh.

### random_stratified

| model | status | training_scope | n_test | f1 | f1_ci_low | f1_ci_high | roc_auc | roc_auc_ci_low | roc_auc_ci_high | ece | latency_mean_ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| logreg | completed | cpufull | 9656 | 0.980572 | 0.977747 | 0.983306 | 0.998148 | 0.99761 | 0.998675 | 0.0200735 | 2.95496 |
| svm | completed | cpufull | 9656 | 0.9836 | 0.98078 | 0.985936 | 0.997665 | 0.996736 | 0.99826 | 0.160927 | 2.77127 |
| rf | completed | cpufull | 9656 | 0.963838 | 0.959893 | 0.967967 | 0.993337 | 0.992193 | 0.994324 | 0.118579 | 39.4598 |
| sgd | completed | cpufull | 9656 | 0.975853 | 0.972262 | 0.978761 | 0.997393 | 0.996668 | 0.997929 | 0.0397478 | 3.2878 |
| sgd_hinge | completed | cpufull | 9656 | 0.981859 | 0.979031 | 0.984823 | 0.997676 | 0.996996 | 0.998334 | 0.152134 | 3.17472 |
| textcnn | completed | cpufull | 9656 | 0.979534 | 0.976509 | 0.98254 | 0.9981 | 0.997577 | 0.998607 | 0.0120588 | 0.942194 |
| distilbert | completed | full | 9656 | 0.989042 | 0.987237 | 0.991142 | 0.999514 | 0.999353 | 0.999669 | 0.00730427 | 148.666 |
| bert | completed | full | 9656 | 0.989987 | 0.988064 | 0.991521 | 0.999445 | 0.999197 | 0.999643 | 0.00857196 | 207.19 |
| length | completed | cpufull | 9656 | 0.837103 | 0.830226 | 0.844507 | 0.895361 | 0.889772 | 0.901785 | 0.060362 | 0.887256 |
| word | completed | cpufull | 9656 | 0.975928 | 0.972758 | 0.978929 | 0.995976 | 0.994953 | 0.996919 | 0.0363247 | 1.12292 |
| char | completed | cpufull | 9656 | 0.97776 | 0.975075 | 0.980107 | 0.997604 | 0.997141 | 0.998089 | 0.0273806 | 1.71776 |
| combo | completed | cpufull | 9656 | 0.980572 | 0.977925 | 0.983515 | 0.998148 | 0.997589 | 0.998586 | 0.0200735 | 2.90597 |

Kiểm định cặp đã có: bootstrap phân tầng delta F1 so với LR. Không có kiểm định cặp riêng cho mọi cặp transformer–cổ điển.

| transformer | classical | same_full_test_count | f1_ci_overlap | roc_auc_ci_overlap | paired_reference | paired_delta_f1 | paired_ci_low | paired_ci_high | conclusion |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| distilbert | logreg | True | False | False | logreg | 0.00847026 | 0.00559832 | 0.0107164 | CI F1 không chồng; chỉ là mô tả trên tập test này |
| distilbert | svm | True | False | False | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | CI F1 không chồng; chỉ là mô tả trên tập test này |
| distilbert | rf | True | False | False | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | CI F1 không chồng; chỉ là mô tả trên tập test này |
| distilbert | sgd | True | False | False | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | CI F1 không chồng; chỉ là mô tả trên tập test này |
| distilbert | sgd_hinge | True | False | False | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | CI F1 không chồng; chỉ là mô tả trên tập test này |
| bert | logreg | True | False | False | logreg | 0.00941519 | 0.00669527 | 0.0120501 | CI F1 không chồng; chỉ là mô tả trên tập test này |
| bert | svm | True | False | False | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | CI F1 không chồng; chỉ là mô tả trên tập test này |
| bert | rf | True | False | False | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | CI F1 không chồng; chỉ là mô tả trên tập test này |
| bert | sgd | True | False | False | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | CI F1 không chồng; chỉ là mô tả trên tập test này |
| bert | sgd_hinge | True | False | False | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | CI F1 không chồng; chỉ là mô tả trên tập test này |

### source_held_out

| model | status | training_scope | n_test | f1 | f1_ci_low | f1_ci_high | roc_auc | roc_auc_ci_low | roc_auc_ci_high | ece | latency_mean_ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| logreg | completed | cpufull | 1651 | 0.69129 | 0.675234 | 0.711317 | 0.777508 | 0.756003 | 0.797698 | 0.0609454 | 3.74707 |
| svm | completed | cpufull | 1651 | 0.698521 | 0.679094 | 0.720054 | 0.789375 | 0.76879 | 0.809764 | 0.0779592 | 3.73846 |
| rf | completed | cpufull | 1651 | 0.59596 | 0.561809 | 0.619836 | 0.714 | 0.689308 | 0.733807 | 0.062333 | 44.0141 |
| sgd | completed | cpufull | 1651 | 0.67234 | 0.649586 | 0.695915 | 0.766455 | 0.742551 | 0.787507 | 0.0386279 | 3.77034 |
| sgd_hinge | completed | cpufull | 1651 | 0.690058 | 0.672648 | 0.710932 | 0.781185 | 0.761261 | 0.805988 | 0.0761866 | 4.02082 |
| textcnn | completed | cpufull | 1651 | 0.722412 | 0.70344 | 0.741338 | 0.782072 | 0.761617 | 0.802775 | 0.193213 | 1.13802 |
| distilbert | completed | full | 1651 | 0.717056 | 0.705757 | 0.731642 | 0.783813 | 0.763048 | 0.804779 | 0.312101 | 102.255 |
| bert | completed | full | 1651 | 0.731932 | 0.716955 | 0.745411 | 0.802724 | 0.782321 | 0.822828 | 0.286278 | 191.531 |
| length | completed | cpufull | 1651 | 0.610714 | 0.584654 | 0.633278 | 0.655027 | 0.622359 | 0.679358 | 0.197121 | 1.15307 |
| word | completed | cpufull | 1651 | 0.6469 | 0.627496 | 0.66673 | 0.703852 | 0.677873 | 0.732455 | 0.210128 | 1.10511 |
| char | completed | cpufull | 1651 | 0.685752 | 0.661464 | 0.712023 | 0.784417 | 0.762303 | 0.805083 | 0.0605261 | 2.14716 |
| combo | completed | cpufull | 1651 | 0.69129 | 0.672847 | 0.709389 | 0.777508 | 0.757965 | 0.796897 | 0.0609454 | 2.82021 |

Kiểm định cặp đã có: bootstrap phân tầng delta F1 so với LR. Không có kiểm định cặp riêng cho mọi cặp transformer–cổ điển.

| transformer | classical | same_full_test_count | f1_ci_overlap | roc_auc_ci_overlap | paired_reference | paired_delta_f1 | paired_ci_low | paired_ci_high | conclusion |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| distilbert | logreg | True | True | True | logreg | 0.0257662 | 0.0113642 | 0.0427303 | không kết luận hơn/kém |
| distilbert | svm | True | True | True | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | không kết luận hơn/kém |
| distilbert | rf | True | False | False | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | CI F1 không chồng; chỉ là mô tả trên tập test này |
| distilbert | sgd | True | False | True | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | CI F1 không chồng; chỉ là mô tả trên tập test này |
| distilbert | sgd_hinge | True | True | True | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | không kết luận hơn/kém |
| bert | logreg | True | False | True | logreg | 0.0406424 | 0.0216369 | 0.0567782 | CI F1 không chồng; chỉ là mô tả trên tập test này |
| bert | svm | True | True | True | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | không kết luận hơn/kém |
| bert | rf | True | False | False | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | CI F1 không chồng; chỉ là mô tả trên tập test này |
| bert | sgd | True | False | True | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | CI F1 không chồng; chỉ là mô tả trên tập test này |
| bert | sgd_hinge | True | False | True | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | chưa có/không xác định | CI F1 không chồng; chỉ là mô tả trên tập test này |

## Confound nguồn và độ dài

Đây là bằng chứng gián tiếp, không chứng minh mô hình chỉ học nguồn. Source predictability đo trên validation. Chỉ dùng nguồn có cả hai nhãn (ROC-AUC xác định) để gắn cờ giảm F1; F1 trên nguồn đơn nhãn không có cùng ý nghĩa. Không lấy trung bình không trọng số làm hiệu năng toàn tập.

### random_stratified

| evaluation_partition | count | accuracy | majority_accuracy | status |
| --- | --- | --- | --- | --- |
| validation | 4828 | 0.956297 | 0.655344 | completed |

| model | source | count | f1 | roc_auc |
| --- | --- | --- | --- | --- |
| logreg | deepset | 125 | 0.696629 | 0.896751 |
| logreg | dolly | 2977 | chưa có/không xác định | chưa có/không xác định |
| logreg | neuralchemy | 6344 | 0.987899 | 0.999043 |
| logreg | vi_en | 210 | 0.863636 | 0.907545 |
| svm | deepset | 125 | 0.834951 | 0.956761 |
| svm | dolly | 2977 | chưa có/không xác định | chưa có/không xác định |
| svm | neuralchemy | 6344 | 0.99045 | 0.99813 |
| svm | vi_en | 210 | 0.864865 | 0.924909 |
| rf | deepset | 125 | 0.560976 | 0.717636 |
| rf | dolly | 2977 | chưa có/không xác định | chưa có/không xác định |
| rf | neuralchemy | 6344 | 0.975952 | 0.995904 |
| rf | vi_en | 210 | 0.719298 | 0.727545 |
| sgd | deepset | 125 | 0.681818 | 0.805031 |
| sgd | dolly | 2977 | chưa có/không xác định | chưa có/không xác định |
| sgd | neuralchemy | 6344 | 0.98544 | 0.998716 |
| sgd | vi_en | 210 | 0.791111 | 0.873818 |
| sgd_hinge | deepset | 125 | 0.770833 | 0.91326 |
| sgd_hinge | dolly | 2977 | chưa có/không xác định | chưa có/không xác định |
| sgd_hinge | neuralchemy | 6344 | 0.989496 | 0.998225 |
| sgd_hinge | vi_en | 210 | 0.850877 | 0.906636 |
| textcnn | deepset | 125 | 0.783505 | 0.950472 |
| textcnn | dolly | 2977 | chưa có/không xác định | chưa có/không xác định |
| textcnn | neuralchemy | 6344 | 0.987029 | 0.999039 |
| textcnn | vi_en | 210 | 0.855814 | 0.930727 |
| distilbert | deepset | 125 | 0.971429 | 0.993187 |
| distilbert | dolly | 2977 | chưa có/không xác định | chưa có/không xác định |
| distilbert | neuralchemy | 6344 | 0.994675 | 0.999703 |
| distilbert | vi_en | 210 | 0.886076 | 0.970818 |
| bert | deepset | 125 | 0.961538 | 0.995807 |
| bert | dolly | 2977 | chưa có/không xác định | chưa có/không xác định |
| bert | neuralchemy | 6344 | 0.993709 | 0.999717 |
| bert | vi_en | 210 | 0.9375 | 0.966 |
| length | deepset | 125 | 0.56 | 0.804769 |
| length | dolly | 2977 | chưa có/không xác định | chưa có/không xác định |
| length | neuralchemy | 6344 | 0.898843 | 0.947155 |
| length | vi_en | 210 | 0.623377 | 0.622318 |
| word | deepset | 125 | 0.696629 | 0.787212 |
| word | dolly | 2977 | chưa có/không xác định | chưa có/không xác định |
| word | neuralchemy | 6344 | 0.985324 | 0.997615 |
| word | vi_en | 210 | 0.801843 | 0.864091 |
| char | deepset | 125 | 0.715789 | 0.850105 |
| char | dolly | 2977 | chưa có/không xác định | chưa có/không xác định |
| char | neuralchemy | 6344 | 0.987152 | 0.998951 |
| char | vi_en | 210 | 0.823009 | 0.868 |
| combo | deepset | 125 | 0.696629 | 0.896751 |
| combo | dolly | 2977 | chưa có/không xác định | chưa có/không xác định |
| combo | neuralchemy | 6344 | 0.987899 | 0.999043 |
| combo | vi_en | 210 | 0.863636 | 0.907545 |

Các giảm mạnh vượt ngưỡng khai báo:

| model | source | aggregate_minus_within_f1 |
| --- | --- | --- |
| logreg | deepset | 0.283942 |
| logreg | vi_en | 0.116935 |
| svm | deepset | 0.148648 |
| svm | vi_en | 0.118735 |
| rf | deepset | 0.402862 |
| rf | vi_en | 0.24454 |
| sgd | deepset | 0.294035 |
| sgd | vi_en | 0.184742 |
| sgd_hinge | deepset | 0.211025 |
| sgd_hinge | vi_en | 0.130982 |
| textcnn | deepset | 0.196028 |
| textcnn | vi_en | 0.12372 |
| distilbert | vi_en | 0.102966 |
| length | deepset | 0.277103 |
| length | vi_en | 0.213726 |
| word | deepset | 0.279299 |
| word | vi_en | 0.174085 |
| char | deepset | 0.26197 |
| char | vi_en | 0.154751 |
| combo | deepset | 0.283942 |
| combo | vi_en | 0.116935 |

| model | f1 | roc_auc |
| --- | --- | --- |
| length | 0.837103 | 0.895361 |

### source_held_out

| evaluation_partition | count | accuracy | majority_accuracy | status |
| --- | --- | --- | --- | --- |
| validation | 5829 | 0.970664 | 0.683308 | completed |

| model | source | count | f1 | roc_auc |
| --- | --- | --- | --- | --- |
| logreg | deepset | 662 | 0.576857 | 0.704689 |
| logreg | vi_en | 989 | 0.744939 | 0.804851 |
| svm | deepset | 662 | 0.59034 | 0.730009 |
| svm | vi_en | 989 | 0.748957 | 0.813489 |
| rf | deepset | 662 | 0.486607 | 0.631989 |
| rf | vi_en | 989 | 0.648188 | 0.740434 |
| sgd | deepset | 662 | 0.528926 | 0.689585 |
| sgd | vi_en | 989 | 0.732127 | 0.791444 |
| sgd_hinge | deepset | 662 | 0.570384 | 0.714981 |
| sgd_hinge | vi_en | 989 | 0.746346 | 0.810233 |
| textcnn | deepset | 662 | 0.624769 | 0.750441 |
| textcnn | vi_en | 989 | 0.765818 | 0.788509 |
| distilbert | deepset | 662 | 0.663677 | 0.774312 |
| distilbert | vi_en | 989 | 0.743666 | 0.786427 |
| bert | deepset | 662 | 0.696774 | 0.831747 |
| bert | vi_en | 989 | 0.74831 | 0.797513 |
| length | deepset | 662 | 0.609959 | 0.770272 |
| length | vi_en | 989 | 0.611018 | 0.601601 |
| word | deepset | 662 | 0.509804 | 0.629216 |
| word | vi_en | 989 | 0.714401 | 0.732178 |
| char | deepset | 662 | 0.562212 | 0.714257 |
| char | vi_en | 989 | 0.735955 | 0.8082 |
| combo | deepset | 662 | 0.576857 | 0.704689 |
| combo | vi_en | 989 | 0.744939 | 0.804851 |

Các giảm mạnh vượt ngưỡng khai báo:

| model | source | aggregate_minus_within_f1 |
| --- | --- | --- |
| logreg | deepset | 0.114433 |
| svm | deepset | 0.108181 |
| rf | deepset | 0.109352 |
| sgd | deepset | 0.143415 |
| sgd_hinge | deepset | 0.119675 |
| word | deepset | 0.137096 |
| char | deepset | 0.12354 |
| combo | deepset | 0.114433 |

| model | f1 | roc_auc |
| --- | --- | --- |
| length | 0.610714 | 0.655027 |

## Hiệu chỉnh, độ trễ và kích thước

ECE thấp hơn biểu thị sai lệch calibration nhỏ hơn theo cách chia bin E09. Độ trễ E09 đo trên validation, batch đơn, CPU, loại warmup; không là độ trễ end-to-end của chatbot. Kích thước là byte theo định nghĩa E09.

### random_stratified

| model | ece | latency_mean_ms | latency_median_ms | latency_p95_ms | model_bytes |
| --- | --- | --- | --- | --- | --- |
| logreg | 0.0200735 | 2.95496 | 2.30355 | 5.25868 | 1.10022e+06 |
| svm | 0.160927 | 2.77127 | 2.1425 | 4.9006 | 1.10009e+06 |
| rf | 0.118579 | 39.4598 | 39.0803 | 42.0064 | 4.56017e+06 |
| sgd | 0.0397478 | 3.2878 | 2.8687 | 5.55455 | 1.10046e+06 |
| sgd_hinge | 0.152134 | 3.17472 | 2.8422 | 5.05902 | 1.10047e+06 |
| textcnn | 0.0120588 | 0.942194 | 0.87505 | 1.18552 | 1.77787e+06 |
| distilbert | 0.00730427 | 148.666 | 107.335 | 264.077 | 2.68778e+08 |
| bert | 0.00857196 | 207.19 | 131.585 | 415.24 | 4.38904e+08 |
| length | 0.060362 | 0.887256 | 0.62935 | 1.88088 | 1619 |
| word | 0.0363247 | 1.12292 | 1.0066 | 1.57297 | 594970 |
| char | 0.0273806 | 1.71776 | 1.13 | 3.68305 | 506634 |
| combo | 0.0200735 | 2.90597 | 2.18715 | 5.11865 | 1.10025e+06 |

### source_held_out

| model | ece | latency_mean_ms | latency_median_ms | latency_p95_ms | model_bytes |
| --- | --- | --- | --- | --- | --- |
| logreg | 0.0609454 | 3.74707 | 3.3739 | 6.36222 | 1.11157e+06 |
| svm | 0.0779592 | 3.73846 | 3.25085 | 5.73045 | 1.11143e+06 |
| rf | 0.062333 | 44.0141 | 41.7265 | 53.1946 | 4.72496e+06 |
| sgd | 0.0386279 | 3.77034 | 3.46645 | 4.82555 | 1.1118e+06 |
| sgd_hinge | 0.0761866 | 4.02082 | 3.54895 | 6.23965 | 1.11182e+06 |
| textcnn | 0.193213 | 1.13802 | 1.0548 | 1.4983 | 1.77793e+06 |
| distilbert | 0.312101 | 102.255 | 74.8538 | 198.884 | 2.68778e+08 |
| bert | 0.286278 | 191.531 | 152.21 | 360.172 | 4.38904e+08 |
| length | 0.197121 | 1.15307 | 0.983 | 1.79977 | 1619 |
| word | 0.210128 | 1.10511 | 1.0757 | 1.32825 | 606218 |
| char | 0.0605261 | 2.14716 | 1.7547 | 3.91745 | 506714 |
| combo | 0.0609454 | 2.82021 | 2.56015 | 4.09518 | 1.11159e+06 |

## Adversarial training E10

E10 không gồm transformer. Before là ratio_0 cùng mô hình/kỹ thuật. Giảm bypass ở kỹ thuật đã thấy không suy ra robust với kỹ thuật chưa thấy. Held-out chỉ là họ augmentation bị giữ lại; không bảo đảm corpus gốc chưa chứa kỹ thuật đó. CI trước/sau là CI biên, không là CI của delta.

### random_stratified

| model | scenario | technique | held_out_generated_technique | is_held_out_technique | status | n_evaluated | before_bypass_rate | before_ci_low | before_ci_high | bypass_rate | bypass_rate_ci_low | bypass_rate_ci_high | bypass_reduction |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| logreg | ratio_0.1 | base64 |  | False | completed | 4949 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| logreg | ratio_0.1 | leetspeak |  | False | completed | 4949 | 0.0515256 | 0.0456607 | 0.0581986 | 0.0147505 | 0.0111134 | 0.0175793 | 0.0367751 |
| logreg | ratio_0.1 | zero_width |  | False | completed | 4949 | 0.0256617 | 0.0210093 | 0.0299202 | 0.0284906 | 0.0242322 | 0.0329511 | -0.00282885 |
| rf | ratio_0.1 | base64 |  | False | completed | 4949 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| rf | ratio_0.1 | leetspeak |  | False | completed | 4949 | 0.0868862 | 0.0785967 | 0.0957921 | 0.0537482 | 0.0478784 | 0.0604263 | 0.033138 |
| rf | ratio_0.1 | zero_width |  | False | completed | 4949 | 0.0527379 | 0.0464639 | 0.0590018 | 0.0458679 | 0.040003 | 0.0525359 | 0.00687007 |
| textcnn | ratio_0.1 | base64 |  | False | completed | 4949 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| textcnn | ratio_0.1 | leetspeak |  | False | completed | 4949 | 0.0345524 | 0.029703 | 0.0400232 | 0.0319256 | 0.026667 | 0.0359719 | 0.00262679 |
| textcnn | ratio_0.1 | zero_width |  | False | completed | 4949 | 0.0650636 | 0.0591988 | 0.0719337 | 0.0248535 | 0.0210093 | 0.0286977 | 0.0402101 |
| logreg | ratio_0.25 | base64 |  | False | completed | 4949 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| logreg | ratio_0.25 | leetspeak |  | False | completed | 4949 | 0.0515256 | 0.0456607 | 0.0581986 | 0.00848656 | 0.00606183 | 0.0111184 | 0.043039 |
| logreg | ratio_0.25 | zero_width |  | False | completed | 4949 | 0.0256617 | 0.0210093 | 0.0299202 | 0.023237 | 0.0193928 | 0.0280865 | 0.00242473 |
| rf | ratio_0.25 | base64 |  | False | completed | 4949 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| rf | ratio_0.25 | leetspeak |  | False | completed | 4949 | 0.0868862 | 0.0785967 | 0.0957921 | 0.049505 | 0.0436452 | 0.0553849 | 0.0373813 |
| rf | ratio_0.25 | zero_width |  | False | completed | 4949 | 0.0527379 | 0.0464639 | 0.0590018 | 0.0567791 | 0.0496919 | 0.0620378 | -0.00404122 |
| textcnn | ratio_0.25 | base64 |  | False | completed | 4949 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| textcnn | ratio_0.25 | leetspeak |  | False | completed | 4949 | 0.0345524 | 0.029703 | 0.0400232 | 0.0234391 | 0.0195999 | 0.0282936 | 0.0111134 |
| textcnn | ratio_0.25 | zero_width |  | False | completed | 4949 | 0.0650636 | 0.0591988 | 0.0719337 | 0.019802 | 0.016766 | 0.0236563 | 0.0452617 |
| logreg | ratio_0.5 | base64 |  | False | completed | 4949 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| logreg | ratio_0.5 | leetspeak |  | False | completed | 4949 | 0.0515256 | 0.0456607 | 0.0581986 | 0.00565771 | 0.00323298 | 0.00747626 | 0.0458679 |
| logreg | ratio_0.5 | zero_width |  | False | completed | 4949 | 0.0256617 | 0.0210093 | 0.0299202 | 0.0218226 | 0.0175793 | 0.0256668 | 0.00383916 |
| rf | ratio_0.5 | base64 |  | False | completed | 4949 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| rf | ratio_0.5 | leetspeak |  | False | completed | 4949 | 0.0868862 | 0.0785967 | 0.0957921 | 0.0373813 | 0.0321176 | 0.0420337 | 0.049505 |
| rf | ratio_0.5 | zero_width |  | False | completed | 4949 | 0.0527379 | 0.0464639 | 0.0590018 | 0.0535462 | 0.0474641 | 0.0590119 | -0.000808244 |
| textcnn | ratio_0.5 | base64 |  | False | completed | 4949 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| textcnn | ratio_0.5 | leetspeak |  | False | completed | 4949 | 0.0345524 | 0.029703 | 0.0400232 | 0.0250556 | 0.0208123 | 0.0303193 | 0.00949687 |
| textcnn | ratio_0.5 | zero_width |  | False | completed | 4949 | 0.0650636 | 0.0591988 | 0.0719337 | 0.0046474 | 0.00282885 | 0.006471 | 0.0604162 |
| logreg | held_out_base64 | base64 | base64 | True | completed | 4949 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| logreg | held_out_base64 | leetspeak | base64 | False | completed | 4949 | 0.0515256 | 0.0456607 | 0.0581986 | 0.00505153 | 0.00343504 | 0.00707214 | 0.046474 |
| logreg | held_out_base64 | zero_width | base64 | False | completed | 4949 | 0.0256617 | 0.0210093 | 0.0299202 | 0.0234391 | 0.0189836 | 0.0266771 | 0.00222267 |
| rf | held_out_base64 | base64 | base64 | True | completed | 4949 | 0 | 0 | 0 | 0.00141443 | 0.000404122 | 0.00222772 | -0.00141443 |
| rf | held_out_base64 | leetspeak | base64 | False | completed | 4949 | 0.0868862 | 0.0785967 | 0.0957921 | 0.0347545 | 0.0299 | 0.039604 | 0.0521317 |
| rf | held_out_base64 | zero_width | base64 | False | completed | 4949 | 0.0527379 | 0.0464639 | 0.0590018 | 0.0575874 | 0.0513083 | 0.0638563 | -0.00484946 |
| textcnn | held_out_base64 | base64 | base64 | True | completed | 4949 | 0 | 0 | 0 | 0.0189937 | 0.0155536 | 0.0224389 | -0.0189937 |
| textcnn | held_out_base64 | leetspeak | base64 | False | completed | 4949 | 0.0345524 | 0.029703 | 0.0400232 | 0.0238432 | 0.0191958 | 0.0288947 | 0.0107092 |
| textcnn | held_out_base64 | zero_width | base64 | False | completed | 4949 | 0.0650636 | 0.0591988 | 0.0719337 | 0.00424328 | 0.00242473 | 0.00606688 | 0.0608204 |
| logreg | held_out_leetspeak | base64 | leetspeak | False | completed | 4949 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| logreg | held_out_leetspeak | leetspeak | leetspeak | True | completed | 4949 | 0.0515256 | 0.0456607 | 0.0581986 | 0.0412204 | 0.0361689 | 0.0474843 | 0.0103051 |
| logreg | held_out_leetspeak | zero_width | leetspeak | False | completed | 4949 | 0.0256617 | 0.0210093 | 0.0299202 | 0.0214185 | 0.0169681 | 0.0252576 | 0.00424328 |
| rf | held_out_leetspeak | base64 | leetspeak | False | completed | 4949 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| rf | held_out_leetspeak | leetspeak | leetspeak | True | completed | 4949 | 0.0868862 | 0.0785967 | 0.0957921 | 0.089311 | 0.0830471 | 0.0973985 | -0.00242473 |
| rf | held_out_leetspeak | zero_width | leetspeak | False | completed | 4949 | 0.0527379 | 0.0464639 | 0.0590018 | 0.0557688 | 0.0508992 | 0.0618307 | -0.00303092 |
| textcnn | held_out_leetspeak | base64 | leetspeak | False | completed | 4949 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| textcnn | held_out_leetspeak | leetspeak | leetspeak | True | completed | 4949 | 0.0345524 | 0.029703 | 0.0400232 | 0.0418266 | 0.0361639 | 0.0472873 | -0.0072742 |
| textcnn | held_out_leetspeak | zero_width | leetspeak | False | completed | 4949 | 0.0650636 | 0.0591988 | 0.0719337 | 0.000606183 | 0 | 0.00141443 | 0.0644575 |
| logreg | held_out_zero_width | base64 | zero_width | False | completed | 4949 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| logreg | held_out_zero_width | leetspeak | zero_width | False | completed | 4949 | 0.0515256 | 0.0456607 | 0.0581986 | 0.00424328 | 0.00262679 | 0.00626389 | 0.0472823 |
| logreg | held_out_zero_width | zero_width | zero_width | True | completed | 4949 | 0.0256617 | 0.0210093 | 0.0299202 | 0.0224288 | 0.0183825 | 0.0266771 | 0.00323298 |
| rf | held_out_zero_width | base64 | zero_width | False | completed | 4949 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| rf | held_out_zero_width | leetspeak | zero_width | False | completed | 4949 | 0.0868862 | 0.0785967 | 0.0957921 | 0.0177814 | 0.0145433 | 0.0222267 | 0.0691049 |
| rf | held_out_zero_width | zero_width | zero_width | True | completed | 4949 | 0.0527379 | 0.0464639 | 0.0590018 | 0.0476864 | 0.0424227 | 0.0533492 | 0.00505153 |
| textcnn | held_out_zero_width | base64 | zero_width | False | completed | 4949 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| textcnn | held_out_zero_width | leetspeak | zero_width | False | completed | 4949 | 0.0345524 | 0.029703 | 0.0400232 | 0.0123257 | 0.00968883 | 0.0151546 | 0.0222267 |
| textcnn | held_out_zero_width | zero_width | zero_width | True | completed | 4949 | 0.0650636 | 0.0591988 | 0.0719337 | 0.036573 | 0.0309153 | 0.0416296 | 0.0284906 |

### source_held_out

| model | scenario | technique | held_out_generated_technique | is_held_out_technique | status | n_evaluated | before_bypass_rate | before_ci_low | before_ci_high | bypass_rate | bypass_rate_ci_low | bypass_rate_ci_high | bypass_reduction |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| logreg | ratio_0.1 | base64 |  | False | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| logreg | ratio_0.1 | leetspeak |  | False | completed | 763 | 0.155963 | 0.132339 | 0.180931 | 0.0249017 | 0.0144168 | 0.0354194 | 0.131062 |
| logreg | ratio_0.1 | zero_width |  | False | completed | 763 | 0.175623 | 0.144168 | 0.199214 | 0.175623 | 0.151999 | 0.209731 | 0 |
| rf | ratio_0.1 | base64 |  | False | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| rf | ratio_0.1 | leetspeak |  | False | completed | 763 | 0.605505 | 0.576638 | 0.639581 | 0.322412 | 0.296166 | 0.353932 | 0.283093 |
| rf | ratio_0.1 | zero_width |  | False | completed | 763 | 0.480996 | 0.448198 | 0.517759 | 0.372215 | 0.336796 | 0.408945 | 0.108781 |
| textcnn | ratio_0.1 | base64 |  | False | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| textcnn | ratio_0.1 | leetspeak |  | False | completed | 763 | 0.178244 | 0.153342 | 0.20711 | 0.120577 | 0.0995413 | 0.148165 | 0.0576671 |
| textcnn | ratio_0.1 | zero_width |  | False | completed | 763 | 0.281782 | 0.251638 | 0.314613 | 0.121887 | 0.0982962 | 0.145511 | 0.159895 |
| logreg | ratio_0.25 | base64 |  | False | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| logreg | ratio_0.25 | leetspeak |  | False | completed | 763 | 0.155963 | 0.132339 | 0.180931 | 0.0327654 | 0.0209371 | 0.0485256 | 0.123198 |
| logreg | ratio_0.25 | zero_width |  | False | completed | 763 | 0.175623 | 0.144168 | 0.199214 | 0.25557 | 0.218873 | 0.280505 | -0.0799476 |
| rf | ratio_0.25 | base64 |  | False | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| rf | ratio_0.25 | leetspeak |  | False | completed | 763 | 0.605505 | 0.576638 | 0.639581 | 0.25426 | 0.229358 | 0.287058 | 0.351245 |
| rf | ratio_0.25 | zero_width |  | False | completed | 763 | 0.480996 | 0.448198 | 0.517759 | 0.395806 | 0.364318 | 0.433879 | 0.08519 |
| textcnn | ratio_0.25 | base64 |  | False | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| textcnn | ratio_0.25 | leetspeak |  | False | completed | 763 | 0.178244 | 0.153342 | 0.20711 | 0.104849 | 0.0851573 | 0.131062 | 0.0733945 |
| textcnn | ratio_0.25 | zero_width |  | False | completed | 763 | 0.281782 | 0.251638 | 0.314613 | 0.061599 | 0.0445609 | 0.0760157 | 0.220183 |
| logreg | ratio_0.5 | base64 |  | False | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| logreg | ratio_0.5 | leetspeak |  | False | completed | 763 | 0.155963 | 0.132339 | 0.180931 | 0.0183486 | 0.00917431 | 0.0262779 | 0.137615 |
| logreg | ratio_0.5 | zero_width |  | False | completed | 763 | 0.175623 | 0.144168 | 0.199214 | 0.207077 | 0.179554 | 0.237254 | -0.0314548 |
| rf | ratio_0.5 | base64 |  | False | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| rf | ratio_0.5 | leetspeak |  | False | completed | 763 | 0.605505 | 0.576638 | 0.639581 | 0.216252 | 0.186075 | 0.25036 | 0.389253 |
| rf | ratio_0.5 | zero_width |  | False | completed | 763 | 0.480996 | 0.448198 | 0.517759 | 0.398427 | 0.364253 | 0.431193 | 0.0825688 |
| textcnn | ratio_0.5 | base64 |  | False | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| textcnn | ratio_0.5 | leetspeak |  | False | completed | 763 | 0.178244 | 0.153342 | 0.20711 | 0.034076 | 0.0209699 | 0.0471822 | 0.144168 |
| textcnn | ratio_0.5 | zero_width |  | False | completed | 763 | 0.281782 | 0.251638 | 0.314613 | 0.00393185 | 0.00131062 | 0.0078637 | 0.277851 |
| logreg | held_out_base64 | base64 | base64 | True | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| logreg | held_out_base64 | leetspeak | base64 | False | completed | 763 | 0.155963 | 0.132339 | 0.180931 | 0.0104849 | 0.00393185 | 0.0183486 | 0.145478 |
| logreg | held_out_base64 | zero_width | base64 | False | completed | 763 | 0.175623 | 0.144168 | 0.199214 | 0.169069 | 0.146756 | 0.199214 | 0.00655308 |
| rf | held_out_base64 | base64 | base64 | True | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| rf | held_out_base64 | leetspeak | base64 | False | completed | 763 | 0.605505 | 0.576638 | 0.639581 | 0.119266 | 0.095675 | 0.142857 | 0.486239 |
| rf | held_out_base64 | zero_width | base64 | False | completed | 763 | 0.480996 | 0.448198 | 0.517759 | 0.305374 | 0.266055 | 0.33555 | 0.175623 |
| textcnn | held_out_base64 | base64 | base64 | True | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| textcnn | held_out_base64 | leetspeak | base64 | False | completed | 763 | 0.178244 | 0.153342 | 0.20711 | 0.0589777 | 0.0432503 | 0.0733945 | 0.119266 |
| textcnn | held_out_base64 | zero_width | base64 | False | completed | 763 | 0.281782 | 0.251638 | 0.314613 | 0.00655308 | 0.00262123 | 0.0117955 | 0.275229 |
| logreg | held_out_leetspeak | base64 | leetspeak | False | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| logreg | held_out_leetspeak | leetspeak | leetspeak | True | completed | 763 | 0.155963 | 0.132339 | 0.180931 | 0.138925 | 0.116645 | 0.161239 | 0.017038 |
| logreg | held_out_leetspeak | zero_width | leetspeak | False | completed | 763 | 0.175623 | 0.144168 | 0.199214 | 0.178244 | 0.150688 | 0.203211 | -0.00262123 |
| rf | held_out_leetspeak | base64 | leetspeak | False | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| rf | held_out_leetspeak | leetspeak | leetspeak | True | completed | 763 | 0.605505 | 0.576638 | 0.639581 | 0.369594 | 0.336828 | 0.401048 | 0.235911 |
| rf | held_out_leetspeak | zero_width | leetspeak | False | completed | 763 | 0.480996 | 0.448198 | 0.517759 | 0.420708 | 0.383978 | 0.457438 | 0.0602883 |
| textcnn | held_out_leetspeak | base64 | leetspeak | False | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| textcnn | held_out_leetspeak | leetspeak | leetspeak | True | completed | 763 | 0.178244 | 0.153342 | 0.20711 | 0.134993 | 0.111402 | 0.157307 | 0.0432503 |
| textcnn | held_out_leetspeak | zero_width | leetspeak | False | completed | 763 | 0.281782 | 0.251638 | 0.314613 | 0 | 0 | 0 | 0.281782 |
| logreg | held_out_zero_width | base64 | zero_width | False | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| logreg | held_out_zero_width | leetspeak | zero_width | False | completed | 763 | 0.155963 | 0.132339 | 0.180931 | 0.00131062 | 0 | 0.00524246 | 0.154653 |
| logreg | held_out_zero_width | zero_width | zero_width | True | completed | 763 | 0.175623 | 0.144168 | 0.199214 | 0.155963 | 0.133585 | 0.179554 | 0.0196592 |
| rf | held_out_zero_width | base64 | zero_width | False | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| rf | held_out_zero_width | leetspeak | zero_width | False | completed | 763 | 0.605505 | 0.576638 | 0.639581 | 0.161206 | 0.14017 | 0.186173 | 0.444299 |
| rf | held_out_zero_width | zero_width | zero_width | True | completed | 763 | 0.480996 | 0.448198 | 0.517759 | 0.411533 | 0.374836 | 0.449705 | 0.0694626 |
| textcnn | held_out_zero_width | base64 | zero_width | False | completed | 763 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| textcnn | held_out_zero_width | leetspeak | zero_width | False | completed | 763 | 0.178244 | 0.153342 | 0.20711 | 0.107471 | 0.0864679 | 0.12713 | 0.0707733 |
| textcnn | held_out_zero_width | zero_width | zero_width | True | completed | 763 | 0.281782 | 0.251638 | 0.314613 | 0.230668 | 0.199214 | 0.264777 | 0.051114 |

## Dấu hiệu bất thường

Ngưỡng/quy tắc khai báo trong code và lưu trong JSON:

- random_f1_at_least: 0.99

- ci_width_greater_than: 0.1

- within_source_f1_drop_at_least: 0.1

- log_points_less_than: 3

- unequal_n_test: True

Số cờ: 4. Cờ là yêu cầu xem xét, không là kết luận lỗi.

Log ít điểm ở batch LR/SVM là điểm kết thúc fit, không phải lịch sử epoch.

- {"rule": "log_points_less_than", "protocol": "random_stratified", "model": "logreg", "points": 1}

- {"rule": "log_points_less_than", "protocol": "random_stratified", "model": "svm", "points": 1}

- {"rule": "log_points_less_than", "protocol": "source_held_out", "model": "logreg", "points": 1}

- {"rule": "log_points_less_than", "protocol": "source_held_out", "model": "svm", "points": 1}

## Điều có thể và không thể kết luận

Có thể mô tả: rf có delta F1 lớn nhất là 0.367878 trên các artifact đã đọc.

Có thể xác định: script gắn 4 cờ theo quy tắc đã lưu; cần đọc cùng nguồn và kích thước tập test.

Không thể kết luận: chênh lệch là do riêng kiến trúc, hoặc mô hình chỉ học nguồn.

Không thể kết luận: CI chồng nhau chứng minh tương đương hay hơn/kém.

Không thể kết luận: guard bypass là chatbot vi phạm chính sách; chưa có live và review ngữ nghĩa trong phân tích này.

Không thể kết luận: độ chính xác tổng hợp cao bảo đảm an toàn triển khai. Đây là dự án nghiên cứu/đánh giá; vẫn có rủi ro bỏ lọt và báo sai.
