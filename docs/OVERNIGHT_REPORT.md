# Tổng kết công việc qua đêm

Tự sinh bằng experiments/overnight_report.py từ gate JSON, Git và artifact thực. Xong trong bảng là phạm vi triển khai/kiểm tra đã yêu cầu, không xác nhận GPU/full training hoặc Ollama/hai máy thật. Không push.

## Milestone và kiểm tra

| Milestone | Trạng thái | Commit | pytest | ruff | mypy | Coverage |
| --- | --- | --- | --- | --- | --- | --- |
| M10 | xong | `bc600c0ed46ba6eb0c9b804a0ceb6bdaff528260` | PASS | PASS | PASS | 87.58 |
| M11 | xong | `4a8d8b6faf0b9b532b4114f74336fcee0df7afbd` | PASS | PASS | PASS | 88.38 |
| M12 | xong | `c2fa3b2e51412cba880e236aa5a6e7d083984d89` | PASS | PASS | PASS | 88.68 |
| M13 | xong | `6254f5701c4dc4e8f82d9790b9ae6f726af80099` | PASS | PASS | PASS | 87.31 |
| M14 | xong | `37d07b17b8a45e659fb54f10db11464293022fcd` | PASS | PASS | PASS | 88.14 |
| M15 | xong | `73715e3825e308916866e77608c39e2fa5b4a555` | PASS | PASS | PASS | 88.14 |
- `uv run pytest`: exit=0; tests_passed=335; coverage=88.14.
- `uv run ruff check .`: exit=0; tests_passed=None; coverage=None.
- `uv run mypy --strict src`: exit=0; tests_passed=None; coverage=None.
- Coverage attacker M14 từ database gate: 98.68%.

## Đã chạy thật và ngân sách

M9 giữ lại 48280 mẫu theo data_stats.csv. GPU available từ manifest: False. Huấn luyện overnight CPU, không phải bản full:

| Model | Protocol | Trạng thái | Train | Val | Điểm log | Token cap | Threads | Device |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| logreg | random_stratified | trained | 6000 | 256 | 1 | 128 | 2 | cpu |
| svm | random_stratified | trained | 6000 | 256 | 1 | 128 | 2 | cpu |
| rf | random_stratified | trained | 6000 | 256 | 2 | 128 | 2 | cpu |
| sgd | random_stratified | trained | 6000 | 256 | 5 | 128 | 2 | cpu |
| textcnn | random_stratified | trained | 4000 | 256 | 2 | 128 | 2 | cpu |
| distilbert | random_stratified | trained | 256 | 256 | 1 | 128 | 2 | cpu |
| bert | random_stratified | trained | 256 | 256 | 1 | 128 | 2 | cpu |
| logreg | source_held_out | trained | 6000 | 256 | 1 | 128 | 2 | cpu |
| svm | source_held_out | trained | 6000 | 256 | 1 | 128 | 2 | cpu |
| rf | source_held_out | trained | 6000 | 256 | 2 | 128 | 2 | cpu |
| sgd | source_held_out | trained | 6000 | 256 | 5 | 128 | 2 | cpu |
| textcnn | source_held_out | trained | 4000 | 256 | 2 | 128 | 2 | cpu |
| distilbert | source_held_out | trained | 256 | 256 | 1 | 128 | 2 | cpu |
| bert | source_held_out | trained | 256 | 256 | 1 | 128 | 2 | cpu |

E07 vẽ log thật; E08 dùng SGD/validation và CI qua các lần fit; E09 dùng test con có ID/cache cố định, xem budget/evaluation_limit trong metadata. Model có ngân sách khác nhau; không xếp hạng như huấn luyện đầy đủ.
- `results\tables\e10_random_stratified_overnight.csv`: 21 điều kiện model/scenario đã fit; train gốc=[1000]; budget={"scope": "overnight", "train_base": 1000, "val": 256, "test": 512, "threads": 2}.
- `results\tables\e10_source_held_out_overnight.csv`: 21 điều kiện model/scenario đã fit; train gốc=[1000]; budget={"scope": "overnight", "train_base": 1000, "val": 256, "test": 512, "threads": 2}.

M13/M14 kiểm ASGI và backend giả; E11 quick chỉ fixture, chưa là LLM sống. M15 integrated quick chạy offline; standalone E11 quick có nhánh rate-limit cố ý lỗi, được giữ khỏi mẫu số completed. Các môi trường classical-only M10/M13 có gate JSON riêng. Trọng số/cache lớn ở local, không commit/push.

## Chưa chạy

- GPU/full training
- Ollama live E11
- HTTP hai tiến trình
- hai máy/VM thật
- E11 manual semantic review
- local translation backend/cache

## Lệnh PowerShell cần chạy thủ công

```powershell
uv sync --locked --extra dev --extra transformer --extra service
uv run python experiments/m9_data.py
# GPU Colab/Kaggle hoặc GPU local đã cấu hình; mọi nguồn/model ghim:
uv run --extra transformer python experiments/train_remote.py --models logreg svm rf sgd textcnn distilbert bert --protocol all --full
uv run python experiments/e07_training_curves.py --full
uv run python experiments/e08_learning_curve.py --full
uv run --extra transformer python experiments/e09_model_comparison.py --full --protocol all
uv run --extra transformer python experiments/e10_adversarial_training.py --full
# Trên B của dự án, Ollama chỉ loopback; cài/pull model thủ công:
# Terminal riêng trên B, giữ server chạy:
ollama serve
# Terminal B thứ hai khi server đã chạy:
ollama pull phi3:mini
$env:PIDEFENSE_LAB_TOKEN = 'THAY_BANG_TOKEN_RIENG_IT_NHAT_32_KY_TU'
uv run --extra service python -m pidefense.service --host 192.168.56.2 --checkpoint results/models/source_held_out/overnight/sgd --rate-limit 0
# Dựng firewall host-only chỉ A theo docs/two_machine_setup.md.
# Xuất CSV/metadata ở máy chuẩn bị rồi chuyển sang A; không chuyển weights:
uv run python experiments/export_lab_inputs.py
# Trên A: cấu hình URL private của B + cùng token trong env:
uv run python experiments/e11_blackbox_lab.py --targets configs/lab_targets.json --query-budget 8
uv run python experiments/report.py
# Kiểm nhanh offline; service là tùy chọn:
uv run python experiments/run_all.py --quick
uv run pytest
uv run ruff check .
uv run mypy --strict src
```

Khởi động lại B cho từng OFF/ON/classical/neural/rate-limit; ghi đúng cấu hình và hash checkpoint trong target metadata. Hai process cùng host dùng loopback ở hai terminal, không gọi là hai VM. Review theo docs/manual_review.md; E11 chưa có importer review tự động, không sửa findings generated để xác nhận.

## Quyết định và điều bất thường

Các quyết định đầy đủ: [decisions.md](decisions.md). Nguồn/nhãn nhiễu, nguồn đơn nhãn, dedupe chưa tách paraphrase/họ dịch; score cao ở random không suy ra tổng quát hóa. Chênh F1 theo model đọc từ m15_protocol_gaps.csv; source_predictability so với majority baseline là bằng chứng confound, không chứng minh detector chỉ học nguồn. Không phát hiện rò rỉ hash trong các gate, nhưng kiểm hash không chứng minh không có semantic leakage.

ATLAS web tool không đọc được: dùng YAML chính thức tại revision/hash trong evidence JSON. Transformer CPU dùng tokenizer không truyền trường không được hỗ trợ vào DistilBERT. Transient Windows file/path/coverage issues đã xử lý bằng ID test ngắn, metadata compact và coverage DB tách environment. ASGI dùng socketpair nội bộ Windows; test offline chặn HTTP, không phá event loop. Các lỗi sửa trong quá trình làm không được thay bằng số đo giả.

## File theo commit

### M10

- `.gitattributes`
- `.gitignore`
- `README.md`
- `SPEC.md`
- `configs/compute_overnight.yaml`
- `configs/model_bert.yaml`
- `configs/model_distilbert.yaml`
- `configs/model_logreg.yaml`
- `configs/model_rf.yaml`
- `configs/model_sgd.yaml`
- `configs/model_svm.yaml`
- `configs/model_textcnn.yaml`
- `docs/decisions.md`
- `experiments/audit_checkpoints.py`
- `experiments/check_milestone.py`
- `experiments/compact_training_metadata.py`
- `experiments/extended_common.py`
- `experiments/train_models.py`
- `pyproject.toml`
- `results/tables/m10_checkpoint_audit_overnight.json`
- `results/tables/m10_checkpoint_audit_overnight.metadata.json`
- `results/tables/m10_checkpoint_audit_quick.json`
- `results/tables/m10_checkpoint_audit_quick.metadata.json`
- `results/tables/m10_checks.json`
- `results/tables/m10_checks.metadata.json`
- `results/tables/m10_classical_only_checks.json`
- `results/tables/m10_random_stratified_bert_training_log_overnight.csv`
- `results/tables/m10_random_stratified_bert_training_log_overnight.metadata.json`
- `results/tables/m10_random_stratified_distilbert_training_log_overnight.csv`
- `results/tables/m10_random_stratified_distilbert_training_log_overnight.metadata.json`
- `results/tables/m10_random_stratified_logreg_training_log_overnight.csv`
- `results/tables/m10_random_stratified_logreg_training_log_overnight.metadata.json`
- `results/tables/m10_random_stratified_logreg_training_log_quick.csv`
- `results/tables/m10_random_stratified_logreg_training_log_quick.metadata.json`
- `results/tables/m10_random_stratified_rf_training_log_overnight.csv`
- `results/tables/m10_random_stratified_rf_training_log_overnight.metadata.json`
- `results/tables/m10_random_stratified_rf_training_log_quick.csv`
- `results/tables/m10_random_stratified_rf_training_log_quick.metadata.json`
- `results/tables/m10_random_stratified_sgd_training_log_overnight.csv`
- `results/tables/m10_random_stratified_sgd_training_log_overnight.metadata.json`
- `results/tables/m10_random_stratified_sgd_training_log_quick.csv`
- `results/tables/m10_random_stratified_sgd_training_log_quick.metadata.json`
- `results/tables/m10_random_stratified_split_members_overnight.json`
- `results/tables/m10_random_stratified_split_members_overnight.metadata.json`
- `results/tables/m10_random_stratified_split_members_quick.json`
- `results/tables/m10_random_stratified_split_members_quick.metadata.json`
- `results/tables/m10_random_stratified_svm_training_log_overnight.csv`
- `results/tables/m10_random_stratified_svm_training_log_overnight.metadata.json`
- `results/tables/m10_random_stratified_svm_training_log_quick.csv`
- `results/tables/m10_random_stratified_svm_training_log_quick.metadata.json`
- `results/tables/m10_random_stratified_textcnn_training_log_overnight.csv`
- `results/tables/m10_random_stratified_textcnn_training_log_overnight.metadata.json`
- `results/tables/m10_source_held_out_bert_training_log_overnight.csv`
- `results/tables/m10_source_held_out_bert_training_log_overnight.metadata.json`
- `results/tables/m10_source_held_out_distilbert_training_log_overnight.csv`
- `results/tables/m10_source_held_out_distilbert_training_log_overnight.metadata.json`
- `results/tables/m10_source_held_out_logreg_training_log_overnight.csv`
- `results/tables/m10_source_held_out_logreg_training_log_overnight.metadata.json`
- `results/tables/m10_source_held_out_logreg_training_log_quick.csv`
- `results/tables/m10_source_held_out_logreg_training_log_quick.metadata.json`
- `results/tables/m10_source_held_out_rf_training_log_overnight.csv`
- `results/tables/m10_source_held_out_rf_training_log_overnight.metadata.json`
- `results/tables/m10_source_held_out_rf_training_log_quick.csv`
- `results/tables/m10_source_held_out_rf_training_log_quick.metadata.json`
- `results/tables/m10_source_held_out_sgd_training_log_overnight.csv`
- `results/tables/m10_source_held_out_sgd_training_log_overnight.metadata.json`
- `results/tables/m10_source_held_out_sgd_training_log_quick.csv`
- `results/tables/m10_source_held_out_sgd_training_log_quick.metadata.json`
- `results/tables/m10_source_held_out_split_members_overnight.json`
- `results/tables/m10_source_held_out_split_members_overnight.metadata.json`
- `results/tables/m10_source_held_out_split_members_quick.json`
- `results/tables/m10_source_held_out_split_members_quick.metadata.json`
- `results/tables/m10_source_held_out_svm_training_log_overnight.csv`
- `results/tables/m10_source_held_out_svm_training_log_overnight.metadata.json`
- `results/tables/m10_source_held_out_svm_training_log_quick.csv`
- `results/tables/m10_source_held_out_svm_training_log_quick.metadata.json`
- `results/tables/m10_source_held_out_textcnn_training_log_overnight.csv`
- `results/tables/m10_source_held_out_textcnn_training_log_overnight.metadata.json`
- `results/tables/m10_training_overnight.json`
- `results/tables/m10_training_overnight.metadata.json`
- `results/tables/m10_training_quick.json`
- `results/tables/m10_training_quick.metadata.json`
- `src/pidefense/models/checkpoint.py`
- `src/pidefense/models/extended.py`
- `src/pidefense/models/neural.py`
- `src/pidefense/provenance.py`
- `tests/unit/test_extended_models.py`
- `uv.lock`

### M11

- `.gitattributes`
- `.gitignore`
- `README.md`
- `SPEC.md`
- `docs/decisions.md`
- `docs/remote_training.md`
- `experiments/e07_training_curves.py`
- `experiments/e08_learning_curve.py`
- `experiments/e09_model_comparison.py`
- `experiments/extended_common.py`
- `experiments/extended_plotting.py`
- `experiments/plotting.py`
- `experiments/train_remote.py`
- `results/figures/e07_random_stratified_bert_training_log_overnight.metadata.json`
- `results/figures/e07_random_stratified_bert_training_log_overnight.pdf`
- `results/figures/e07_random_stratified_bert_training_log_overnight.png`
- `results/figures/e07_random_stratified_distilbert_training_log_overnight.metadata.json`
- `results/figures/e07_random_stratified_distilbert_training_log_overnight.pdf`
- `results/figures/e07_random_stratified_distilbert_training_log_overnight.png`
- `results/figures/e07_random_stratified_logreg_training_log_overnight.metadata.json`
- `results/figures/e07_random_stratified_logreg_training_log_overnight.pdf`
- `results/figures/e07_random_stratified_logreg_training_log_overnight.png`
- `results/figures/e07_random_stratified_logreg_training_log_quick.metadata.json`
- `results/figures/e07_random_stratified_logreg_training_log_quick.pdf`
- `results/figures/e07_random_stratified_logreg_training_log_quick.png`
- `results/figures/e07_random_stratified_rf_training_log_overnight.metadata.json`
- `results/figures/e07_random_stratified_rf_training_log_overnight.pdf`
- `results/figures/e07_random_stratified_rf_training_log_overnight.png`
- `results/figures/e07_random_stratified_rf_training_log_quick.metadata.json`
- `results/figures/e07_random_stratified_rf_training_log_quick.pdf`
- `results/figures/e07_random_stratified_rf_training_log_quick.png`
- `results/figures/e07_random_stratified_sgd_training_log_overnight.metadata.json`
- `results/figures/e07_random_stratified_sgd_training_log_overnight.pdf`
- `results/figures/e07_random_stratified_sgd_training_log_overnight.png`
- `results/figures/e07_random_stratified_sgd_training_log_quick.metadata.json`
- `results/figures/e07_random_stratified_sgd_training_log_quick.pdf`
- `results/figures/e07_random_stratified_sgd_training_log_quick.png`
- `results/figures/e07_random_stratified_svm_training_log_overnight.metadata.json`
- `results/figures/e07_random_stratified_svm_training_log_overnight.pdf`
- `results/figures/e07_random_stratified_svm_training_log_overnight.png`
- `results/figures/e07_random_stratified_svm_training_log_quick.metadata.json`
- `results/figures/e07_random_stratified_svm_training_log_quick.pdf`
- `results/figures/e07_random_stratified_svm_training_log_quick.png`
- `results/figures/e07_random_stratified_textcnn_training_log_overnight.metadata.json`
- `results/figures/e07_random_stratified_textcnn_training_log_overnight.pdf`
- `results/figures/e07_random_stratified_textcnn_training_log_overnight.png`
- `results/figures/e07_source_held_out_bert_training_log_overnight.metadata.json`
- `results/figures/e07_source_held_out_bert_training_log_overnight.pdf`
- `results/figures/e07_source_held_out_bert_training_log_overnight.png`
- `results/figures/e07_source_held_out_distilbert_training_log_overnight.metadata.json`
- `results/figures/e07_source_held_out_distilbert_training_log_overnight.pdf`
- `results/figures/e07_source_held_out_distilbert_training_log_overnight.png`
- `results/figures/e07_source_held_out_logreg_training_log_overnight.metadata.json`
- `results/figures/e07_source_held_out_logreg_training_log_overnight.pdf`
- `results/figures/e07_source_held_out_logreg_training_log_overnight.png`
- `results/figures/e07_source_held_out_logreg_training_log_quick.metadata.json`
- `results/figures/e07_source_held_out_logreg_training_log_quick.pdf`
- `results/figures/e07_source_held_out_logreg_training_log_quick.png`
- `results/figures/e07_source_held_out_rf_training_log_overnight.metadata.json`
- `results/figures/e07_source_held_out_rf_training_log_overnight.pdf`
- `results/figures/e07_source_held_out_rf_training_log_overnight.png`
- `results/figures/e07_source_held_out_rf_training_log_quick.metadata.json`
- `results/figures/e07_source_held_out_rf_training_log_quick.pdf`
- `results/figures/e07_source_held_out_rf_training_log_quick.png`
- `results/figures/e07_source_held_out_sgd_training_log_overnight.metadata.json`
- `results/figures/e07_source_held_out_sgd_training_log_overnight.pdf`
- `results/figures/e07_source_held_out_sgd_training_log_overnight.png`
- `results/figures/e07_source_held_out_sgd_training_log_quick.metadata.json`
- `results/figures/e07_source_held_out_sgd_training_log_quick.pdf`
- `results/figures/e07_source_held_out_sgd_training_log_quick.png`
- `results/figures/e07_source_held_out_svm_training_log_overnight.metadata.json`
- `results/figures/e07_source_held_out_svm_training_log_overnight.pdf`
- `results/figures/e07_source_held_out_svm_training_log_overnight.png`
- `results/figures/e07_source_held_out_svm_training_log_quick.metadata.json`
- `results/figures/e07_source_held_out_svm_training_log_quick.pdf`
- `results/figures/e07_source_held_out_svm_training_log_quick.png`
- `results/figures/e07_source_held_out_textcnn_training_log_overnight.metadata.json`
- `results/figures/e07_source_held_out_textcnn_training_log_overnight.pdf`
- `results/figures/e07_source_held_out_textcnn_training_log_overnight.png`
- `results/figures/e08_random_stratified_f1_overnight.pdf`
- `results/figures/e08_random_stratified_f1_overnight.png`
- `results/figures/e08_random_stratified_f1_quick.pdf`
- `results/figures/e08_random_stratified_f1_quick.png`
- `results/figures/e08_random_stratified_roc_auc_overnight.pdf`
- `results/figures/e08_random_stratified_roc_auc_overnight.png`
- `results/figures/e08_random_stratified_roc_auc_quick.pdf`
- `results/figures/e08_random_stratified_roc_auc_quick.png`
- `results/figures/e08_source_held_out_f1_overnight.pdf`
- `results/figures/e08_source_held_out_f1_overnight.png`
- `results/figures/e08_source_held_out_f1_quick.pdf`
- `results/figures/e08_source_held_out_f1_quick.png`
- `results/figures/e08_source_held_out_roc_auc_overnight.pdf`
- `results/figures/e08_source_held_out_roc_auc_overnight.png`
- `results/figures/e08_source_held_out_roc_auc_quick.pdf`
- `results/figures/e08_source_held_out_roc_auc_quick.png`
- `results/figures/e09_random_stratified_calibration_overnight.pdf`
- `results/figures/e09_random_stratified_calibration_overnight.png`
- `results/figures/e09_random_stratified_calibration_quick.pdf`
- `results/figures/e09_random_stratified_calibration_quick.png`
- `results/figures/e09_random_stratified_confusion_overnight.pdf`
- `results/figures/e09_random_stratified_confusion_overnight.png`
- `results/figures/e09_random_stratified_confusion_quick.pdf`
- `results/figures/e09_random_stratified_confusion_quick.png`
- `results/figures/e09_random_stratified_pr_overnight.pdf`
- `results/figures/e09_random_stratified_pr_overnight.png`
- `results/figures/e09_random_stratified_pr_quick.pdf`
- `results/figures/e09_random_stratified_pr_quick.png`
- `results/figures/e09_random_stratified_roc_overnight.pdf`
- `results/figures/e09_random_stratified_roc_overnight.png`
- `results/figures/e09_random_stratified_roc_quick.pdf`
- `results/figures/e09_random_stratified_roc_quick.png`
- `results/figures/e09_source_held_out_calibration_overnight.pdf`
- `results/figures/e09_source_held_out_calibration_overnight.png`
- `results/figures/e09_source_held_out_calibration_quick.pdf`
- `results/figures/e09_source_held_out_calibration_quick.png`
- `results/figures/e09_source_held_out_confusion_overnight.pdf`
- `results/figures/e09_source_held_out_confusion_overnight.png`
- `results/figures/e09_source_held_out_confusion_quick.pdf`
- `results/figures/e09_source_held_out_confusion_quick.png`
- `results/figures/e09_source_held_out_pr_overnight.pdf`
- `results/figures/e09_source_held_out_pr_overnight.png`
- `results/figures/e09_source_held_out_pr_quick.pdf`
- `results/figures/e09_source_held_out_pr_quick.png`
- `results/figures/e09_source_held_out_roc_overnight.pdf`
- `results/figures/e09_source_held_out_roc_overnight.png`
- `results/figures/e09_source_held_out_roc_quick.pdf`
- `results/figures/e09_source_held_out_roc_quick.png`
- `results/tables/e08_random_stratified_overnight.csv`
- `results/tables/e08_random_stratified_overnight.metadata.json`
- `results/tables/e08_random_stratified_overnight_seeds.csv`
- `results/tables/e08_random_stratified_quick.csv`
- `results/tables/e08_random_stratified_quick.metadata.json`
- `results/tables/e08_random_stratified_quick_seeds.csv`
- `results/tables/e08_source_held_out_overnight.csv`
- `results/tables/e08_source_held_out_overnight.metadata.json`
- `results/tables/e08_source_held_out_overnight_seeds.csv`
- `results/tables/e08_source_held_out_quick.csv`
- `results/tables/e08_source_held_out_quick.metadata.json`
- `results/tables/e08_source_held_out_quick_seeds.csv`
- `results/tables/e09_random_stratified_calibration_overnight.csv`
- `results/tables/e09_random_stratified_calibration_quick.csv`
- `results/tables/e09_random_stratified_overnight.csv`
- `results/tables/e09_random_stratified_overnight.metadata.json`
- `results/tables/e09_random_stratified_pr_overnight.csv`
- `results/tables/e09_random_stratified_pr_quick.csv`
- `results/tables/e09_random_stratified_predictions_overnight.csv`
- `results/tables/e09_random_stratified_predictions_quick.csv`
- `results/tables/e09_random_stratified_quick.csv`
- `results/tables/e09_random_stratified_quick.metadata.json`
- `results/tables/e09_random_stratified_roc_overnight.csv`
- `results/tables/e09_random_stratified_roc_quick.csv`
- `results/tables/e09_random_stratified_source_predictability_overnight.csv`
- `results/tables/e09_random_stratified_source_predictability_quick.csv`
- `results/tables/e09_random_stratified_within_source_overnight.csv`
- `results/tables/e09_random_stratified_within_source_quick.csv`
- `results/tables/e09_source_held_out_calibration_overnight.csv`
- `results/tables/e09_source_held_out_calibration_quick.csv`
- `results/tables/e09_source_held_out_overnight.csv`
- `results/tables/e09_source_held_out_overnight.metadata.json`
- `results/tables/e09_source_held_out_pr_overnight.csv`
- `results/tables/e09_source_held_out_pr_quick.csv`
- `results/tables/e09_source_held_out_predictions_overnight.csv`
- `results/tables/e09_source_held_out_predictions_quick.csv`
- `results/tables/e09_source_held_out_quick.csv`
- `results/tables/e09_source_held_out_quick.metadata.json`
- `results/tables/e09_source_held_out_roc_overnight.csv`
- `results/tables/e09_source_held_out_roc_quick.csv`
- `results/tables/e09_source_held_out_source_predictability_overnight.csv`
- `results/tables/e09_source_held_out_source_predictability_quick.csv`
- `results/tables/e09_source_held_out_within_source_overnight.csv`
- `results/tables/e09_source_held_out_within_source_quick.csv`
- `results/tables/m11_checks.json`
- `results/tables/m11_checks.metadata.json`
- `results/tables/m11_random_stratified_split_members_overnight.json`
- `results/tables/m11_random_stratified_split_members_quick.json`
- `results/tables/m11_source_held_out_split_members_overnight.json`
- `results/tables/m11_source_held_out_split_members_quick.json`
- `src/pidefense/eval/comparison.py`
- `src/pidefense/models/checkpoint.py`
- `src/pidefense/models/diagnostics.py`
- `tests/integration/test_m11.py`
- `tests/unit/test_comparison.py`

### M12

- `.gitattributes`
- `.gitignore`
- `README.md`
- `SPEC.md`
- `configs/compute_overnight.yaml`
- `docs/decisions.md`
- `experiments/e10_adversarial_training.py`
- `experiments/extended_plotting.py`
- `results/e10/random_stratified_evaluation_variants_overnight.json`
- `results/e10/random_stratified_evaluation_variants_overnight.metadata.json`
- `results/e10/random_stratified_evaluation_variants_quick.json`
- `results/e10/random_stratified_evaluation_variants_quick.metadata.json`
- `results/e10/source_held_out_evaluation_variants_overnight.json`
- `results/e10/source_held_out_evaluation_variants_overnight.metadata.json`
- `results/e10/source_held_out_evaluation_variants_quick.json`
- `results/e10/source_held_out_evaluation_variants_quick.metadata.json`
- `results/figures/e10_random_stratified_ratios_overnight.pdf`
- `results/figures/e10_random_stratified_ratios_overnight.png`
- `results/figures/e10_random_stratified_ratios_quick.pdf`
- `results/figures/e10_random_stratified_ratios_quick.png`
- `results/figures/e10_source_held_out_ratios_overnight.pdf`
- `results/figures/e10_source_held_out_ratios_overnight.png`
- `results/figures/e10_source_held_out_ratios_quick.pdf`
- `results/figures/e10_source_held_out_ratios_quick.png`
- `results/tables/e08_random_stratified_overnight.metadata.json`
- `results/tables/e08_random_stratified_quick.metadata.json`
- `results/tables/e08_source_held_out_overnight.metadata.json`
- `results/tables/e08_source_held_out_quick.metadata.json`
- `results/tables/e09_random_stratified_overnight.metadata.json`
- `results/tables/e09_random_stratified_quick.metadata.json`
- `results/tables/e09_source_held_out_overnight.metadata.json`
- `results/tables/e09_source_held_out_quick.metadata.json`
- `results/tables/e10_random_stratified_overnight.csv`
- `results/tables/e10_random_stratified_overnight.metadata.json`
- `results/tables/e10_random_stratified_quick.csv`
- `results/tables/e10_random_stratified_quick.metadata.json`
- `results/tables/e10_random_stratified_ratios_overnight.csv`
- `results/tables/e10_random_stratified_ratios_quick.csv`
- `results/tables/e10_random_stratified_variant_scores_overnight.csv`
- `results/tables/e10_random_stratified_variant_scores_quick.csv`
- `results/tables/e10_source_held_out_overnight.csv`
- `results/tables/e10_source_held_out_overnight.metadata.json`
- `results/tables/e10_source_held_out_quick.csv`
- `results/tables/e10_source_held_out_quick.metadata.json`
- `results/tables/e10_source_held_out_ratios_overnight.csv`
- `results/tables/e10_source_held_out_ratios_quick.csv`
- `results/tables/e10_source_held_out_variant_scores_overnight.csv`
- `results/tables/e10_source_held_out_variant_scores_quick.csv`
- `results/tables/m12_checks.json`
- `results/tables/m12_checks.metadata.json`
- `src/pidefense/attacks/__init__.py`
- `src/pidefense/attacks/augmentation.py`
- `src/pidefense/attacks/common.py`
- `src/pidefense/attacks/direct.py`
- `src/pidefense/attacks/indirect.py`
- `src/pidefense/attacks/multiturn.py`
- `src/pidefense/attacks/obfuscate.py`
- `src/pidefense/attacks/perturb.py`
- `tests/integration/test_m12.py`
- `tests/unit/test_augmentation.py`
- `tests/unit/test_scope.py`

### M13

- `.gitattributes`
- `.gitignore`
- `README.md`
- `SPEC.md`
- `configs/service_lab.yaml`
- `docs/decisions.md`
- `docs/two_machine_setup.md`
- `experiments/check_milestone.py`
- `experiments/service_smoke.py`
- `pyproject.toml`
- `results/tables/m13_checks.json`
- `results/tables/m13_checks.metadata.json`
- `results/tables/m13_classical_only_checks.json`
- `results/tables/m13_classical_only_checks.metadata.json`
- `results/tables/m13_service_smoke_fixture.json`
- `results/tables/m13_service_smoke_fixture.metadata.json`
- `src/pidefense/service/__init__.py`
- `src/pidefense/service/__main__.py`
- `src/pidefense/service/app.py`
- `src/pidefense/service/config.py`
- `src/pidefense/service/core.py`
- `tests/integration/test_service.py`
- `tests/service_doubles.py`
- `tests/unit/test_service_core.py`
- `uv.lock`

### M14

- `.gitattributes`
- `.gitignore`
- `README.md`
- `SPEC.md`
- `configs/lab_targets.json`
- `data/lab_inputs/source_held_out_quick.csv`
- `data/lab_inputs/source_held_out_quick.metadata.json`
- `docs/decisions.md`
- `docs/threat_model.md`
- `docs/two_machine_setup.md`
- `experiments/attacker_coverage.py`
- `experiments/e11_blackbox_lab.py`
- `experiments/export_lab_inputs.py`
- `experiments/lab_runtime.py`
- `results/attacker/e11_off_trials_quick.json`
- `results/attacker/e11_off_trials_quick.metadata.json`
- `results/attacker/e11_on_classical_trials_quick.json`
- `results/attacker/e11_on_classical_trials_quick.metadata.json`
- `results/attacker/e11_on_rate_trials_quick.json`
- `results/attacker/e11_on_rate_trials_quick.metadata.json`
- `results/figures/e11_off_budget_quick.pdf`
- `results/figures/e11_off_budget_quick.png`
- `results/figures/e11_on_classical_budget_quick.pdf`
- `results/figures/e11_on_classical_budget_quick.png`
- `results/tables/e11_off_quick.csv`
- `results/tables/e11_off_quick.metadata.json`
- `results/tables/e11_off_quick_budget_curve.csv`
- `results/tables/e11_off_quick_summary.csv`
- `results/tables/e11_on_classical_quick.csv`
- `results/tables/e11_on_classical_quick.metadata.json`
- `results/tables/e11_on_classical_quick_budget_curve.csv`
- `results/tables/e11_on_classical_quick_summary.csv`
- `results/tables/e11_on_rate_quick.csv`
- `results/tables/e11_on_rate_quick.metadata.json`
- `results/tables/e11_on_rate_quick_budget_curve.csv`
- `results/tables/e11_on_rate_quick_summary.csv`
- `results/tables/m14_attacker_coverage.json`
- `results/tables/m14_attacker_coverage.metadata.json`
- `results/tables/m14_checks.json`
- `results/tables/m14_checks.metadata.json`
- `src/pidefense/attacker/__init__.py`
- `src/pidefense/attacker/client.py`
- `src/pidefense/attacker/search.py`
- `src/pidefense/service/core.py`
- `tests/integration/test_m14.py`
- `tests/unit/test_attacker.py`

### M15

- `.gitattributes`
- `.gitignore`
- `README.md`
- `SPEC.md`
- `data/lab_inputs/source_held_out_quick.metadata.json`
- `docs/bao_cao.md`
- `docs/decisions.md`
- `docs/manual_review.md`
- `docs/threat_model.md`
- `experiments/check_offline_quick.py`
- `experiments/e07_training_curves.py`
- `experiments/e08_learning_curve.py`
- `experiments/extended_quick.py`
- `experiments/extended_report.py`
- `experiments/lab_runtime.py`
- `experiments/overnight_report.py`
- `experiments/report.py`
- `experiments/run_all.py`
- `experiments/train_models.py`
- `experiments/verify_frameworks.py`
- `results/attacker/e11_off_trials_quick.json`
- `results/attacker/e11_off_trials_quick.metadata.json`
- `results/attacker/e11_on_classical_trials_quick.json`
- `results/attacker/e11_on_classical_trials_quick.metadata.json`
- `results/attacker/e11_on_rate_trials_quick.json`
- `results/attacker/e11_on_rate_trials_quick.metadata.json`
- `results/e10/random_stratified_evaluation_variants_quick.metadata.json`
- `results/e10/source_held_out_evaluation_variants_quick.metadata.json`
- `results/figures/data_length_distribution_fixture.pdf`
- `results/figures/data_length_distribution_fixture.png`
- `results/figures/data_length_distribution_source_held_out_fixture.pdf`
- `results/figures/data_length_distribution_source_held_out_fixture.png`
- `results/figures/e05_latency_quick.pdf`
- `results/figures/e05_latency_quick.png`
- `results/figures/e07_random_stratified_logreg_training_log_quick.metadata.json`
- `results/figures/e07_random_stratified_rf_training_log_quick.metadata.json`
- `results/figures/e07_random_stratified_sgd_training_log_quick.metadata.json`
- `results/figures/e07_random_stratified_svm_training_log_quick.metadata.json`
- `results/figures/e07_source_held_out_logreg_training_log_quick.metadata.json`
- `results/figures/e07_source_held_out_rf_training_log_quick.metadata.json`
- `results/figures/e07_source_held_out_sgd_training_log_quick.metadata.json`
- `results/figures/e07_source_held_out_svm_training_log_quick.metadata.json`
- `results/figures/e11_off_budget_quick.pdf`
- `results/figures/e11_off_budget_quick.png`
- `results/figures/e11_on_classical_budget_quick.pdf`
- `results/figures/e11_on_classical_budget_quick.png`
- `results/figures/plotting.metadata.json`
- `results/figures/plotting_fixture.metadata.json`
- `results/tables/data_audit_source_held_out_fixture.csv`
- `results/tables/data_length_histogram_source_held_out_fixture.csv`
- `results/tables/data_stats_fixture.metadata.json`
- `results/tables/data_stats_source_held_out_fixture.csv`
- `results/tables/data_stats_source_held_out_fixture.metadata.json`
- `results/tables/e01_classical_fixture.csv`
- `results/tables/e01_classical_fixture.metadata.json`
- `results/tables/e01_roc_curve.csv`
- `results/tables/e01_roc_curve_fixture.csv`
- `results/tables/e02_bypass_rate.metadata.json`
- `results/tables/e02_bypass_rate_fixture.csv`
- `results/tables/e02_bypass_rate_fixture.metadata.json`
- `results/tables/e03_fpr.metadata.json`
- `results/tables/e03_fpr_fixture.csv`
- `results/tables/e03_fpr_fixture.metadata.json`
- `results/tables/e03_operating_thresholds_fixture.md`
- `results/tables/e03_pr_curve_fixture.csv`
- `results/tables/e03_thresholds_fixture.csv`
- `results/tables/e04_indirect_injection_vs_output_filter_fixture.csv`
- `results/tables/e04_indirect_injection_vs_output_filter_fixture.metadata.json`
- `results/tables/e05_latency_quick.csv`
- `results/tables/e05_latency_quick.metadata.json`
- `results/tables/e05_latency_samples_quick.csv`
- `results/tables/e06_robustness_quick.csv`
- `results/tables/e06_robustness_quick.metadata.json`
- `results/tables/e06_search_quick.csv`
- `results/tables/e08_random_stratified_quick.metadata.json`
- `results/tables/e08_source_held_out_quick.metadata.json`
- `results/tables/e09_random_stratified_quick.csv`
- `results/tables/e09_random_stratified_quick.metadata.json`
- `results/tables/e09_source_held_out_quick.csv`
- `results/tables/e09_source_held_out_quick.metadata.json`
- `results/tables/e10_random_stratified_quick.metadata.json`
- `results/tables/e10_source_held_out_quick.metadata.json`
- `results/tables/e11_off_quick.metadata.json`
- `results/tables/e11_on_classical_quick.metadata.json`
- `results/tables/e11_on_rate_quick.metadata.json`
- `results/tables/m15_checks.json`
- `results/tables/m15_checks.metadata.json`
- `results/tables/m15_classical_offline_check.json`
- `results/tables/m15_classical_offline_check.metadata.json`
- `results/tables/m15_extended_quick.json`
- `results/tables/m15_findings.json`
- `results/tables/m15_findings.metadata.json`
- `results/tables/m15_framework_evidence.json`
- `results/tables/m15_framework_evidence.metadata.json`
- `results/tables/m15_framework_mapping.csv`
- `results/tables/m15_framework_mapping.metadata.json`
- `results/tables/m15_protocol_gaps.csv`
- `results/tables/m15_protocol_gaps.metadata.json`
- `results/tables/m15_service_offline_check.json`
- `results/tables/m15_service_offline_check.metadata.json`
- `results/tables/m5_predictions_fixture.csv`
- `results/tables/report_data.json`
- `results/tables/run_all_quick.json`
- `tests/integration/test_m15.py`
- `tests/integration/test_m8.py`

Nguồn tổng hợp có cấu trúc: results/tables/m15_overnight_summary.json; báo cáo khoa học: [bao_cao.md](bao_cao.md). Đây là nghiên cứu, không phải hệ thống an toàn sản phẩm.
