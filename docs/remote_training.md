# Huấn luyện trên Colab/Kaggle

Với máy Windows CPU 8 GB, dùng [sổ tay B1–B7](RUNBOOK.md) và notebook
[Colab](../notebooks/colab_train_transformers.ipynb). Sổ tay có các bước chuyển
ZIP, đối chiếu metadata và đánh giá bằng checkpoint đã xác minh.

Lượt overnight trên máy hiện tại dùng PyTorch CPU và budget trong
`configs/compute_overnight.yaml`; không gọi đó là full training. Xem metadata
checkpoint để biết tập train/validation thực dùng. Số liệu test chỉ sinh bởi E09.

Trên Colab/Kaggle, chọn GPU và Python tương thích pyproject.toml, đưa nguyên
repo cùng lockfile vào notebook. Không tải checkpoint hoặc dataset không rõ
nguồn. Dữ liệu/model chỉ tải từ Hugging Face tại revision đã ghim.

```python
# Các cell notebook; uv sync cài dependency đã ghim, không đổi API theo notebook.
!uv sync --locked --extra dev --extra transformer
!uv run python experiments/m9_data.py
!uv run --extra transformer python experiments/train_remote.py --models textcnn distilbert bert --full
```

Trên Windows PowerShell với GPU đã cấu hình:

```powershell
uv sync --locked --extra dev --extra transformer
uv run python experiments/m9_data.py
uv run --extra transformer python experiments/train_remote.py --models textcnn distilbert bert --full
```

`--full` bỏ giới hạn số hàng train/val; epoch/token/batch lấy từ cấu hình model.
Sửa YAML để nghiên cứu hyperparameter, chọn trên validation và giữ nguyên test.
CUDA/AMP chỉ dùng khi có backend phù hợp; runner hiện bật mixed precision cho
encoder trong scope full/pilot và ghi trạng thái thực dùng trong compute_budget.
Không cam kết bitwise giữa GPU/phần mềm khác nhau. Không chỉnh theo kết quả test.

Chép nguyên `results/models/<protocol>/full/<model>/` về máy local, gồm model,
tokenizer/vocab, settings và metadata. Hash không làm pickle từ người lạ an toàn.
Không chỉ chép file trọng số rồi tự tạo metadata. Dùng loader M9 cùng seed/split
và nguồn ghim; giữ registry/cache đủ để tái tạo thành viên split.

```powershell
uv run --extra transformer python experiments/e09_model_comparison.py --full --protocol random_stratified --checkpoint results/models/random_stratified/full/bert
uv run --extra transformer python experiments/e09_model_comparison.py --full --protocol source_held_out --checkpoint results/models/source_held_out/full/bert
```

Verifier từ chối sai split/config hoặc hash. Không tự thay model thiếu bằng mạng
ngẫu nhiên. Hàng model chưa được huấn luyện để trống, có trạng thái rõ ràng.
Các dự đoán test được cache theo ID/text hash/weight manifest; tái tính hình và
chỉ số từ CSV để tránh query lại test. Overnight sử dụng tập test con được định
trước, full dùng toàn bộ; các bảng có tên riêng và ghi budget.
