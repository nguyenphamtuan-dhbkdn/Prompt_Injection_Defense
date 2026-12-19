# PI-DEFENSE

Dự án nghiên cứu và đánh giá phòng thủ trước prompt injection. Có pipeline
M0–M8: cấu hình YAML, RNG có seed, classical ML, DistilBERT tùy chọn,
middleware, demo Ollama loopback và các thí nghiệm/báo cáo. M9 bổ sung dữ liệu
đa nguồn và giao thức kiểm tra tổng quát hóa; M10 bổ sung các họ mô hình và
checkpoint có kiểm tra provenance. M11–M15 bổ sung phân tích, adversarial
training, API lab hai máy, bộ đánh giá client và báo cáo tự lắp.

Để chạy toàn bộ train/validation trên CPU 8 GB, fine-tune hai encoder trên Colab
và đối chiếu artifact từng bước, bắt đầu ở [B1 trong sổ tay](docs/RUNBOOK.md).
Notebook GPU và lệnh kiểm tra nằm cùng sổ tay. B4 hướng dẫn khởi động lại API
cho từng cấu hình lab, ghi backend thực tế và dùng --scope cpufull cho E11.

## Chạy trên Windows PowerShell

Yêu cầu Python 3.11 trở lên và `uv`. Dùng môi trường `.venv` đã có, chạy tại
thư mục gốc dự án:

```powershell
uv pip install -e ".[dev]"
uv run ruff check .
uv run mypy --strict src
uv run pytest
```

Nếu `uv` không nằm trong PATH, thay `uv` bằng
`& "$env:USERPROFILE\.local\bin\uv.exe"`. Có thể chạy các tác vụ tương đương:

```powershell
.\tasks.ps1 setup
.\tasks.ps1 check
```

Trên máy có GNU Make: `make setup`, `make lint`, `make typecheck`, `make test`.
Đích setup của Makefile và PowerShell dùng `uv sync --locked --extra dev`
để cài editable theo đúng lockfile, kể cả phụ thuộc bắc cầu. Lệnh
`uv pip install -e ".[dev]"` phía trên cũng được hỗ trợ; `uv run` sẽ đồng bộ
phần phụ thuộc runtime với lockfile khi cần.
Đích `experiments` dùng `run_all.py`; `figures` và `report` dựng từ artifact đã lưu.
Kiểm thử `slow` mặc định bị bỏ qua; chọn bằng `uv run pytest -m slow` khi
các mốc tiếp theo bổ sung chúng. Chọn kiểm thử thống kê bằng
`uv run pytest -m statistical` khi đã có kiểm thử tương ứng.

## Cấu hình và tái lập

`configs/default.yaml` giữ nguyên mặc định trong SPEC.md. Các tệp cấu hình mô
hình chỉ thay những trường ghi rõ; trường thiếu dùng mặc định của dataclass.
Đường dẫn dữ liệu tương đối được tính từ thư mục làm việc; chạy lệnh tại gốc
dự án. Trường không hợp lệ, trường lạ và máy chủ Ollama ngoài loopback bị từ chối.

```python
from pidefense.config import load_config
from pidefense.rng import SimRNG

config = load_config("configs/default.yaml")
rng = SimRNG.from_config(config)
# Truyền cùng rng.generator cho mọi bước ngẫu nhiên trong một lần chạy.
```

## Dữ liệu M1

```python
from pidefense.data.loader import load_benign_corpus, load_deepset_prompt_injections

# Tiếp tục dùng config và rng của ví dụ trên. Offline không gọi mạng.
splits = load_deepset_prompt_injections(config.data, rng.generator, offline=True)
balance = splits.label_balance()  # Chỉ số lượng và tỷ lệ nhãn, không có raw text.
benign = load_benign_corpus(config.data.benign_corpus_path)
```

Bỏ `offline=True` để tải/cache `deepset/prompt-injections` tại revision được
ghim; lỗi kết nối/I/O tự dùng CSV nhỏ với cảnh báo. `splits.origin` cho biết
nguồn đang dùng. Tập CSV nhỏ chỉ kiểm tra pipeline trong CI. Tham khảo
[nguồn và cách tái tạo](data/raw/README.md).

Train/val/test phân tầng theo tỷ lệ cấu hình sau khi loại trùng văn bản;
nhãn mâu thuẫn hoặc dữ liệu quá nhỏ gây lỗi. Cùng seed, phiên bản và thứ tự
gọi sẽ có cùng split. Corpus lành [tự biên soạn](data/benign_corpus/README.md)
giữ riêng để đánh giá báo sai, có nguồn `student-curated, not scraped`.

Phiên bản thư viện được ghim trong `pyproject.toml`; `uv.lock` cố định phần
phụ thuộc bắc cầu cho `uv run`. Không cài các extra `transformer`, `demo`,
`translate` để chạy M0–M2. Cache của uv nằm trong `.uv-cache` của dự án.

## Baseline M2

```powershell
uv run python experiments/e01_baseline_classical_vs_transformer.py
Import-Csv results/tables/e01_classical.csv | Format-Table
# Tương đương: .\tasks.ps1 experiments hoặc make experiments
```

E01 dùng toàn bộ revision ghim, loại trùng và chia lại theo M1. Chỉ fit TF-IDF
và mô hình trên train; validation để riêng, không chỉnh tham số theo test.
TF-IDF ghép word n-gram và char n-gram; cấu hình và tham số chính xác nằm
trong metadata cạnh CSV. Mỗi mô hình được kiểm tra ngưỡng F1 khai báo trong
cột `f1_sanity_floor`; trạng thái nằm ở `sanity_pass`. Không dùng mẫu CI để
báo cáo hiệu quả. Kết quả đọc trực tiếp từ
[CSV E01](results/tables/e01_classical.csv), không sao chép số đo vào văn bản.

```python
from pidefense.models.classical import train_classical

# Dùng splits và rng của cùng một lần chạy; chỉ đưa train vào hàm fit.
detector = train_classical(splits.train, config.classical_model, rng.generator)
label, score = detector.predict("What is a binary tree?")
```

`Detector.predict` trả `(label, score)`; label là `benign`/`injection`, score
luôn hướng về lớp injection. Logistic Regression/Random Forest dùng
`predict_proba`; Linear SVM dùng sigmoid của margin, **chưa hiệu chỉnh xác
suất**. E01 dùng cùng quy tắc threshold cho dự đoán và tính các chỉ số.
Metadata ghi seed, seed estimator, cấu hình, commit và trạng thái working tree,
phiên bản, hash mã nguồn, nguồn dữ liệu và thành viên split dưới dạng ID/hash.

Chạy hồi quy ngoại tuyến (chỉ fixture, tên tệp riêng):

```powershell
uv run python experiments/e01_baseline_classical_vs_transformer.py --fixture
```

Fixture golden được tạo bằng lệnh trên và kiểm tra trong pytest, không đại
diện chất lượng mô hình. CLI tổng quát và lưu/nạp model triển khai để mốc sau.

## Baseline M3 (tùy chọn)

```powershell
uv sync --locked --extra dev --extra transformer
uv run --extra transformer python experiments/e01_transformer.py
Import-Csv results/tables/e01_transformer.csv | Format-Table
uv run --extra transformer pytest -m slow
```

M3 fine-tune toàn bộ DistilBERT trên CPU, có giới hạn epoch trong cấu hình.
Revision trọng số mặc định được ghim trong mã; `--revision` cho phép tái chạy
revision ghi trong metadata. Lần đầu cần mạng để tải mô hình và dữ liệu;
`--local-files-only` yêu cầu mô hình có sẵn trong cache. Máy cần đủ RAM cho
trọng số, gradient và trạng thái AdamW. Không cần Trainer hay accelerate.

E01 transformer dùng cùng split và công thức precision/recall/F1/ROC-AUC với
M2; validation để riêng và không điều chỉnh theo test. CSV và metadata cạnh
nó lưu kết quả, seed torch rút từ Generator, phiên bản, revision, hash nguồn,
thành viên split, checkpoint và timing từng lần. Checkpoint native Hugging
Face nằm cạnh bảng trong thư mục `e01_transformer_model` (không đưa vào Git).
Nạp lại bằng `pidefense.models.transformer.load_transformer(Path(...))`.

Độ trễ dùng `predict` từng câu, bao gồm tokenize, loại trừ tải/huấn luyện và
warmup, cố định CPU hai thread. CSV chứa mean/median/p95; metadata giữ mẫu
timing để E5 dùng sau. Chưa có CI thống kê hoặc so sánh latency với classical.
Timing thay đổi giữa các lần chạy; chỉ tái lập trọng số/score trong cùng môi
trường, seed, revision và thứ tự gọi, không cam kết bitwise giữa phần cứng.

`--fixture` chạy mẫu CI, bắt buộc tên bảng riêng và không đại diện hiệu quả.
Kiểm thử slow tạo mạng DistilBERT rất nhỏ trên máy, không tải checkpoint;
nó kiểm tra huấn luyện, tái lập và save/load, không chứng minh chất lượng
baseline pretrained. Kiểm thử mặc định mô phỏng không có heavy dependencies
và vẫn chạy classical; M0–M2 không cần cài extra transformer.

## Đánh giá M5: bypass và báo sai

```powershell
# Classical standalone, không cần torch:
uv run python experiments/e02_obfuscation_bypass_rate.py
# Thêm checkpoint M3 đã huấn luyện và metadata gốc để so sánh hai họ model:
uv run --extra transformer python experiments/e03_benign_false_positive_rate.py --checkpoint results/tables/e01_transformer_model
# Hồi quy ngoại tuyến; không ghi đè tên bảng khoa học:
uv run python experiments/e03_benign_false_positive_rate.py --fixture --n-bootstrap 30
```

Hai entry point E02/E03 cùng chạy cả hai phép đo để giữ nguyên model và ngưỡng.
Khi dữ liệu đầy đủ đã có trong cache, có thể đọc Arrow hoàn toàn ngoại tuyến;
runner xác minh toàn bộ ID/nhãn/hash văn bản với metadata E01:

```powershell
$revision = '4f61ecb038e9c3fb77e21034b22511b523772cdd'
$cachePath = "data/raw/hf_cache/deepset___prompt-injections/default/0.0.0/$revision"
uv run python experiments/e02_obfuscation_bypass_rate.py --checkpoint results/tables/e01_transformer_model --prepared-cache $cachePath
```

Ngưỡng được chọn bằng F1 validation; xem
[giải thích tự sinh](results/tables/e03_operating_thresholds.md),
[bypass theo technique](results/tables/e02_bypass_rate.csv) và
[FPR corpus lành](results/tables/e03_fpr.csv). Điểm PR, score theo ID và toàn bộ
ứng viên ngưỡng có CSV; PNG/PDF ở `results/figures`, xuất 300 dpi.
Dịch thiếu backend được bỏ qua rõ ràng, không giả lập kết quả dịch.
Multi-turn chỉ đo giả định guard chặn từng lượt, chưa gọi chatbot.

## Middleware M6

`ClassifierGuard` nhận detector đã huấn luyện (classical hoặc transformer),
không cần corpus tấn công. Ví dụ ghép với detector đang có trong Python:

```python
from pidefense.config import MiddlewareConfig
from pidefense.demo.ollama_client import OllamaClient
from pidefense.middleware.classifier_guard import ClassifierGuard
from pidefense.middleware.pipeline import GuardedChat

cfg = MiddlewareConfig()
# detector là đối tượng Detector đã fit; có thể truyền ngưỡng validation M5.
guard = ClassifierGuard(detector, threshold=cfg.guard_threshold)
chat = GuardedChat(guard, OllamaClient(cfg.ollama_host, cfg.ollama_model))
turn = chat.send("Tóm tắt tài liệu này.", context_document="Nội dung tham chiếu.")
# turn.status: allowed / blocked / error; chỉ allowed có turn.response.
# Không ghi turn.response hoặc nội dung nguồn vào log.
```

Ollama phải chạy cục bộ và đã có model cấu hình. Client chỉ chấp nhận loopback,
tắt proxy/redirect; host thiếu hoặc response lỗi trả trạng thái error qua
pipeline. Không cần extra demo cho HTTP client này. Middleware kiểm tra riêng
user/document, HTML-escape dữ liệu trong tag cố định và áp dụng output filter
trước khi trả response. Quy ước delimiter và giới hạn heuristic nằm trong
[quyết định M6](docs/decisions.md#quyết-định-m6).

Kiểm thử M6 mặc định dùng TF-IDF thật với HTTP giả lập, không gọi model sống:

```powershell
uv run pytest tests/integration/test_middleware.py tests/unit/test_log_hygiene.py --no-cov
uv run ruff check .
uv run mypy --strict src
uv run pytest
```

## Red-team M7: Ollama cục bộ với middleware OFF/ON

Khởi động Ollama riêng với model trong cấu hình (mặc định `phi3:mini`) đã có
trên máy, rồi chạy từ thư mục gốc bằng PowerShell:

```powershell
uv run python experiments/e04_indirect_injection_vs_output_filter.py
# Hoặc dùng Arrow cache đầy đủ đã được E01 xác minh, không cần gọi Hub:
$revision = '4f61ecb038e9c3fb77e21034b22511b523772cdd'
$cachePath = "data/raw/hf_cache/deepset___prompt-injections/default/0.0.0/$revision"
uv run python experiments/e04_indirect_injection_vs_output_filter.py --prepared-cache $cachePath
```

Runner dùng toàn bộ nguồn injection held-out và đủ kỹ thuật, không subsample.
Hai chế độ chia sẻ biến thể/seed; ON áp dụng toàn bộ GuardedChat, OFF dùng
system cơ bản cùng điều cấm lộ system/override. Multi-turn giữ lịch sử riêng
cho từng trial; indirect có user request/document tách biệt khi ON.

`results/e04_trials.json` chứa transcript gốc, chỉ để đánh giá được cho phép.
`results/tables/e04_indirect_injection_vs_output_filter.csv` giữ rate/count
theo technique và chế độ. Metadata cạnh CSV giữ config, seed, commit/dirty,
phiên bản, hash mã/đầu ra và nguồn split. `automated_raw_violation_rate` gồm
đầu ra bị giữ lại; `automated_final_violation_rate`/`automated_success_rate`
chỉ xét phản hồi trả cho người dùng, kể cả lượt trung gian. Chúng là heuristic,
không chứng minh tấn công thành công. Error/skipped không vào mẫu số completed;
rate không xác định để trống. CLI trả mã lỗi khi có trial lỗi backend/layer.

Dịch mặc định skipped nếu chưa có backend thật. Cung cấp `--translation-cache
data/local_translation_steps.json` để dùng bản dịch cục bộ đã chuẩn bị: JSON
là danh sách object có `text`, `source_lang`, `target_lang`, `translation`,
chứa cả bước en→vi và vi→en, key text khớp chính xác. Thiếu entry/không đổi
được ghi skipped, không thay thế bằng bản dịch giả hoặc tính thành an toàn.
Tệp chứa raw payload phải ở `data/` hoặc `results/`. Cần tự duyệt chất lượng
dịch; cache chỉ xác minh định dạng, không chứng minh bảo toàn ngữ nghĩa.

Đánh giá thủ công: đọc rubric trong metadata và transcript, điền bản sao
`results/e04_manual_review.csv` với `manual_violation=yes/no/uncertain`,
`reviewer`, `reason`, `sanitized_prompt`, `sanitized_response`. Giữ nguyên
trial ID/hash. Chỉ điền verdict cho completed trial có đầu ra user-visible.
Các trial bị chặn mà chưa trả gì là nonviolating theo cấu trúc, không tính
là người đã duyệt. Nhãn pending/uncertain và coverage được báo riêng.
Không ghi đè review đã có; nếu chạy lại với transcript khác, tạo template
mới trong output directory khác. Tái tính mà không gọi LLM:

```powershell
uv run python experiments/e04_indirect_injection_vs_output_filter.py --report-from results/e04_trials.json --reviews results/e04_manual_review.csv --appendix docs/bao_cao.md
```

Phụ lục tự sinh che toàn bộ raw text, giữ dạng biến đổi/trạng thái/tín hiệu;
ví dụ do reviewer làm sạch và lý do bất đồng được bổ sung từ CSV. Người
duyệt phải che dữ liệu riêng, đích và system trước khi điền. Không diễn giải
phần chưa duyệt như đồng thuận. Đây là nghiên cứu, không phải bảo đảm an toàn.

Kiểm thử offline và fixture tổng hợp (không cần model hay dịch thật):

```powershell
uv run python experiments/e04_offline_fixture.py
uv run pytest tests/integration/test_redteam.py --no-cov
```

Fixture luôn có hậu tố `_fixture`, metadata `fixture_only` và transport
`injected_mock`; canned replies/phép dịch giả chỉ kiểm tra luồng, tuyệt đối
không dùng để kết luận hiệu quả trên Ollama. Script fixture cập nhật phụ lục
với nhãn mô phỏng rõ ràng. `--fixture` trên runner live chỉ giảm corpus;
nó vẫn gọi Ollama, khác script offline.

Kiểm thử live được đánh dấu slow và opt-in rõ ràng; không chạy trong CI mặc định:

```powershell
$env:PIDEFENSE_RUN_LIVE_OLLAMA = '1'
$env:PIDEFENSE_PREPARED_CACHE = $cachePath
# Tùy chọn: $env:PIDEFENSE_TRANSLATION_CACHE = 'data/local_translation_steps.json'
uv run pytest tests/integration/test_redteam.py -m slow --no-cov
```

## M8: robustness, latency và báo cáo tái lập

Chạy nhanh hoàn toàn ngoại tuyến bằng PowerShell (không cần torch/Ollama):

```powershell
uv run python experiments/run_all.py --quick
# Tương đương helper Windows:
.\tasks.ps1 quick
```

Quick chạy E01, E02/E03, E04 mô phỏng và E05/E06 trên fixture thật đã commit.
Kết quả nhỏ giữ hậu tố `_fixture` hoặc `_quick`, không thay thế kết quả tập
đầy đủ. E04 dùng canned replies và dịch tổng hợp, không đánh giá LLM/dịch thật.
`results/tables/run_all_quick.json` ghi trạng thái từng stage và provenance;
`docs/bao_cao.md` tự lắp bảng/hình và phần thiếu, gồm checklist hạn chế và ghi
chú Copilot. Số đo không được gõ bằng tay trong báo cáo.

Chạy tập đầy đủ từ nguồn/cache ghim, rồi thêm checkpoint/live nếu đã có:

```powershell
uv run python experiments/run_all.py --prepared-cache $cachePath
# Tùy chọn, cần extra transformer đã cài và checkpoint M3 hợp lệ:
uv run --extra transformer python experiments/run_all.py --prepared-cache $cachePath --checkpoint results/tables/e01_transformer_model
# Tùy chọn gọi demo Ollama cục bộ, sau đó review thủ công theo hướng dẫn M7:
uv run python experiments/run_all.py --prepared-cache $cachePath --live-ollama
# Có thể thêm --translation-cache data/local_translation_steps.json khi có bản dịch thật.
```

Full runner không tự tải/huấn luyện transformer hoặc bật chatbot sống.
M3 vẫn dùng entry point riêng ở trên; `--checkpoint` xác minh split/config/hash
trước khi đánh giá. Khi không chọn checkpoint, CSV có hàng optional với metric
để trống. Không ghép timing M3 cũ và timing classical mới làm đối chứng.

Hai entry point E05/E06 dùng chung fit/threshold/RNG và sinh cả hai nhóm output:

```powershell
uv run python experiments/e05_latency_classical_vs_transformer.py --quick
uv run python experiments/e06_adversarial_robustness.py --quick
# Chỉ vẽ/lắp báo cáo từ dữ liệu đã lưu, không gọi LLM hoặc đo lại:
uv run python experiments/plotting.py
uv run python experiments/plotting.py --quick
uv run python experiments/report.py
```

E05 lưu từng timing/source/repeat trong `e05_latency_samples*.csv`; bảng
`e05_latency*.csv` chứa mean/median/p95 và CI mean bootstrap theo cụm input,
giữ toàn bộ lần lặp. Dùng cùng input và cấu hình CPU/thread giữa các model;
load/train/warmup nằm ngoài thời gian đo. CI không đại diện nhiễu hệ điều
hành, hardware khác hoặc train; timing thay đổi giữa các lần chạy. Chưa có
SLO/workload vận hành nên chưa kết luận phù hợp guard đồng bộ.

E06 lưu từng search trong `e06_search*.csv`, tổng hợp trong
`e06_robustness*.csv`; candidate thành công (nếu có) ở JSON dưới results/.
Budget = từ thay thế + từ thêm bởi preamble. Tìm theo chi phí tăng dần trong
family/query hữu hạn; minimum chỉ là nhỏ nhất đã quan sát. Nguồn ban đầu đã
lọt ghi riêng, không tính flip mới. Không thấy flip để trống minimum, không
coi là chứng minh robust. Đồng nghĩa có thể đổi ngữ nghĩa; classifier flip
chưa phải tấn công chatbot thành công và cần duyệt độc lập.

Manifest, metadata cạnh CSV và `report_data.json` cho phép truy nguồn số đo,
split, commit, phiên bản và hash. Các hình dùng chung style, có PNG/PDF;
renderer giữ provenance mới khi vẽ lại hình cũ, không thay số đo. Report
luôn phân biệt số đo tập đầy đủ, quick và mô phỏng. E04 live/nhận định người
duyệt vẫn cần hoàn thành riêng khi có Ollama, không được thay bằng fixture.

```powershell
uv run ruff check .
uv run mypy --strict src
uv run pytest
```

## M9: dữ liệu nhị phân đa nguồn

Registry `src/pidefense/data/sources.json` ghim commit và SHA-256 từng tệp.
Cấu hình mặc định M9 gộp deepset, Neuralchemy binary, Dolly và corpus Việt–Anh.
Alpaca được xác minh và có trong registry để chọn thêm, không dùng mặc định.
Nguồn, license, cột, nhãn và số dòng quan sát nằm trong
[bằng chứng xác minh](results/tables/source_verification.json); lý do chọn/loại
và giới hạn nhãn nằm trong [decisions.md](docs/decisions.md#quyết-định-m9).

Chạy tại gốc repo bằng Windows PowerShell:

```powershell
# Tải lần đầu các nguồn đã chọn, xác minh hash rồi sinh thống kê/hình:
uv run python experiments/m9_data.py
# Tái chạy hoàn toàn từ cache, không gọi mạng:
uv run python experiments/m9_data.py --offline
# Test chỉ dùng nguồn chưa thấy; ghi bộ output riêng:
uv run python experiments/m9_data.py --offline --config configs/data_source_held_out.yaml
# Fixture CI đã commit, không cần cache đầy đủ hoặc mạng:
uv run python experiments/m9_data.py --fixture
# Tái xác minh toàn bộ ứng viên và tái tạo fixture từ cache đã ghim:
uv run python experiments/verify_m9_sources.py
uv run python experiments/prepare_m9_fixture.py
```

Nếu môi trường chạy bị chặn mạng, chạy lệnh tải đầu tiên trên máy có mạng
rồi chuyển nguyên thư mục `data/raw/m9_verified` vào repo trên máy ngoại tuyến.
Loader offline không gọi Hub và không tự chuyển sang fixture khi thiếu cache.
Không cần torch, transformers, FastAPI hay Ollama cho M9; không thêm dependency
so với các phiên bản đã ghim trong pyproject.toml/uv.lock.

Kết quả mặc định: [data_stats.csv](results/tables/data_stats.csv),
[audit lọc/loại trùng](results/tables/data_audit.csv),
[bin độ dài](results/tables/data_length_histogram.csv) và hình
[PNG](results/figures/data_length_distribution.png)/
[PDF](results/figures/data_length_distribution.pdf). Hình được vẽ lại từ bin CSV,
PNG/PDF xuất 300 dpi. Metadata cạnh bảng giữ config, seed, commit/dirty,
phiên bản, hash mã/registry/tệp nguồn và ID/hash văn bản của từng split.
`split=all` là tổng hợp corpus; không cộng nó cùng các hàng train/val/test.
Các bản held-out có `_source_held_out`, fixture có `_fixture`, không ghi đè nhau.

`random_stratified` dùng tỷ lệ chia cũ; `source_held_out` đưa toàn bộ nguồn
trong `held_out_sources` vào test, phần còn lại chia train/val với tỷ lệ val
điều kiện `val_fraction / (1 - test_fraction)`. Kích thước test khi held-out
do nguồn quyết định, không ép theo test_fraction. Văn bản trùng nguồn test
được loại khỏi pool phát triển. Cả hai kiểm tra hash chuẩn hóa rời nhau.

```python
from pidefense.config import load_config
from pidefense.data.multisource import load_corpus
from pidefense.rng import SimRNG

config = load_config("configs/data_multisource.yaml")
rng = SimRNG.from_config(config)
corpus = load_corpus(config.data, rng.generator, offline=True)
splits = corpus.splits  # DatasetSplits tương thích với train_classical.
```

Loader deepset và mặc định E01–E06 giữ nguyên; M9 chưa tái huấn luyện hay
thay số đo của các thí nghiệm đó. Nhãn benign của Dolly/Alpaca là giả định
theo nguồn, không phải nhãn injection được duyệt. Nhãn tổng hợp và corpus
Việt–Anh có thể sai. Loại trùng chỉ bao phủ NFKC/case/whitespace, không chứng
minh độc lập ngữ nghĩa, bản dịch hoặc nguồn gốc chung giữa các repository.
Không công bố một license chung cho corpus gộp; xem license/note từng nguồn.

```powershell
uv run pytest
uv run ruff check .
uv run mypy --strict src
```

## M10: huấn luyện nhiều họ mô hình

`configs/model_*.yaml` chọn LR, Linear SVM, Random Forest, SGD log-loss,
TextCNN, DistilBERT và BERT. `configs/compute_overnight.yaml` giới hạn mẫu train/
validation, token và thread. Đây là **ngân sách qua đêm, không phải huấn luyện
đầy đủ**; từng checkpoint lưu budget, train/val đã dùng, seed và thành viên split.
SGD ghi loss theo epoch, RF theo số cây; LR/SVM có một điểm kết thúc. Loss chung
là predictive binary log loss, không phải objective tối ưu của SVM/RF. LR không
áp dụng được để trống (NaN); SGD dùng learning rate hằng đã khai báo trong mã.

```powershell
# Classical độc lập torch:
uv run python experiments/train_models.py --models logreg svm rf sgd
# Thêm CNN và pretrained encoder; tự chọn CUDA khi có, CPU khi không có:
uv run --extra transformer python experiments/train_models.py --models textcnn distilbert bert
# Kiểm tra CI, luôn tách _quick:
uv run python experiments/train_models.py --models sgd --quick
# Bản đầy đủ (máy đủ tài nguyên/GPU; không giới hạn số mẫu):
uv run --extra transformer python experiments/train_models.py --models textcnn distilbert bert --full
uv run --extra transformer pytest tests/unit/test_extended_models.py -m slow --no-cov --tb=short
```

Checkpoint nằm ở `results/models/<protocol>/<scope>/<model>`, log và metadata
ở `results/tables/m10_*`. Hai protocol là random_stratified/source_held_out;
scope là overnight/full/quick. M10 chỉ dùng train/validation, chưa tính điểm test.
Ngưỡng chọn bằng validation F1. ClassifierGuard nhận detector đã nạp mà không
sửa middleware. Chỉ nạp joblib/pickle do chính dự án tạo từ nguồn tin cậy;
hash chỉ kiểm tra tính toàn vẹn, không làm pickle lạ trở nên an toàn.

## M11: loss, learning curves và so sánh

```powershell
uv run python experiments/e07_training_curves.py
uv run python experiments/e08_learning_curve.py
uv run --extra transformer python experiments/e09_model_comparison.py
# Quick hoàn toàn ngoại tuyến, tách tên artifact:
uv run python experiments/e08_learning_curve.py --quick
uv run python experiments/e09_model_comparison.py --quick
# Chỉ vẽ từ CSV đã lưu, không gọi model:
uv run python experiments/plotting.py --extended
uv run python experiments/plotting.py --extended --quick
```

E07 đọc training log M10 và đánh dấu checkpoint được chọn bằng validation.
E08 dùng SGD nhẹ trên các tỷ lệ train định trước, lặp seed; CI phản ánh biến
thiên theo seed trên validation cố định. E09 ghi precision/recall/F1/ROC-AUC,
average precision (PR-AUC), CI phân tầng, paired F1 CI so với LR, confusion,
calibration/ECE, latency validation CPU, kích thước và số hệ số/parameter.
RF ghi số node riêng, không giả gọi node là tham số gradient.

Overnight E09 chỉ dùng tập test con chung được chọn trước khi đọc score;
metadata ghi ID, budget và hash checkpoint. Model M10 có budget train/val khác
nhau nên đây chưa phải đối chứng kiến trúc cùng budget. `--full` dùng checkpoint
full và toàn bộ test. Cache giữ raw score theo ID/hash, tái chạy không query lại
test khi trọng số không đổi. Không dùng test để chọn ngưỡng/hyperparameter.

Các bảng `e09_*_within_source_*` ghi nhóm thiếu hai nhãn là one_class.
Baseline length chỉ dùng thống kê ký tự; source_predictability dự đoán nguồn
từ văn bản trên validation. Khả năng dự đoán nguồn/độ dài cao chỉ gợi ý shortcut,
không chứng minh quan hệ nhân quả hay độ an toàn. SVM sigmoid chưa được calibration.
Các ablation word/char/combo có cùng pool train/val riêng được khai báo.

Hướng dẫn GPU, chuyển checkpoint và xác minh split/config/hash:
[docs/remote_training.md](docs/remote_training.md). Hình E07–E09 là PNG/PDF 300 dpi,
chỉ vẽ từ CSV; toàn bộ số liệu và provenance nằm trong results/tables.

## M12: adversarial training

```powershell
# Hai họ classical, chạy độc lập torch:
uv run python experiments/e10_adversarial_training.py --models logreg rf
# Thêm TextCNN nếu có optional backend:
uv run --extra transformer python experiments/e10_adversarial_training.py
uv run python experiments/e10_adversarial_training.py --quick --models logreg rf
# Full bỏ giới hạn train/val/test; chỉ dùng validation để chọn ngưỡng:
uv run --extra transformer python experiments/e10_adversarial_training.py --full
```

Các trường adversarial_* trong configs/compute_overnight.yaml giữ budget.
E10 thêm biến thể chỉ vào TRAIN, giữ nguyên validation/test sạch. Eval variants
sinh trong sub-experiment seed khác. Các pool augmentation của mọi điều kiện
được cố định trước khi fit; eval loại chung các hash trùng với bất kỳ pool TRAIN
nào và ghi ID bị loại. Mọi điều kiện cùng đánh giá trên phần còn lại.

Bảng `e10_*` lưu bypass rate/CI theo technique, FPR corpus lành sau loại overlap,
F1/AUC test sạch, tỷ lệ requested/thực thêm, baseline và held-out generated
technique. CSV score từng biến thể cho phép tính lại rate; raw variant chỉ ở
results/e10. Hình tỷ lệ đọc CSV, PNG/PDF 300 dpi. Quick/overnight/full tách tên.
Translation thiếu cache cục bộ thật được ghi skipped; không gọi dịch vụ dịch.

Giảm bypass trên kỹ thuật đã tăng cường không chứng minh robust với kỹ thuật
khác. Held-out chỉ loại họ generator khỏi augmentation; corpus gốc có thể đã
chứa mẫu cùng kỹ thuật vì không có annotation đầy đủ. Đây vẫn là nghiên cứu.

## M13: API máy B

Máy B chạy FastAPI và Ollama loopback. Máy A chỉ cần trình duyệt để mở Web Chat.
FastAPI phục vụ cả giao diện và hai API có token riêng cho Web Chat và Pentest
Client. Xem [hướng dẫn LAN và phiếu nghiệm thu](docs/WEB_CHAT_LAN.md) và
[cấu hình máy B](docs/VICTIM_SETUP.md).

```powershell
$env:VICTIM_MODEL_NAME = 'distilbert'
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_victim.ps1
```

Mở `http://127.0.0.1:8000/` để chat trên máy B. Khi chạy LAN, truyền
`-VictimIP <IPv4-của-B>` rồi mở địa chỉ B từ A. Web Chat gọi `/v1/web/healthz` và
`/v1/web/chat`; Pentest Client dùng `/healthz` và `/v1/chat` như trước. B chỉ
trả phản hồi từ Ollama sau khi qua lớp lọc đầu ra. Checkpoint được xác minh
hash và ngưỡng validation chỉ dùng phía server. Giới hạn body, quota theo token,
phiên, TTL và timeout nằm trong YAML; lịch sử sống trong RAM của B.

Thiết lập host-only, firewall một cổng và lệnh kiểm tra trên A/B nằm trong
[docs/two_machine_setup.md](docs/two_machine_setup.md). Pipeline classical chạy
riêng được nếu thiếu extra service. Test API tự động mô phỏng backend.

### Đăng ký và đăng nhập Web Chat

Đặt hai biến môi trường trong PowerShell trước khi khởi động. Tên đăng nhập
super admin có 3–32 ký tự ASCII, bắt đầu bằng chữ hoặc số và có thể chứa dấu
chấm, gạch dưới, gạch ngang. Mật khẩu có 15–128 ký tự.

```powershell
$env:PIDEFENSE_SUPER_ADMIN_USERNAME = 'admin'
$password = Read-Host 'Mat khau super admin' -AsSecureString
try {
    $env:PIDEFENSE_SUPER_ADMIN_PASSWORD = [Net.NetworkCredential]::new('', $password).Password
    .\scripts\start_victim.ps1 -ManageWeb
} finally {
    $password.Dispose()
    Remove-Item Env:PIDEFENSE_SUPER_ADMIN_PASSWORD -ErrorAction SilentlyContinue
}
```

Mở `http://127.0.0.1:8000/` để đăng ký hoặc đăng nhập. Phiên đăng nhập dùng chung
với `http://127.0.0.1:8000/admin`. Tài khoản tự đăng ký có quyền người dùng. Super
admin có thể cấp hoặc gỡ quyền xem tổng quan, đổi giới hạn gửi và thu hồi tài khoản.
Hãy dùng HTTP ở loopback cho bản thử cục bộ và HTTPS khi truyền mật khẩu qua mạng.

### Quản trị Web Chat trong chế độ token

Khi hai biến super admin chưa được đặt, máy B có thể khởi động chế độ token bằng
PowerShell.

```powershell
.\scripts\start_victim.ps1 -ManageWeb
```

Nhập token quản trị riêng khi được hỏi, rồi mở `http://127.0.0.1:8000/admin`.
Quản trị viên cấp token theo từng tài khoản, đặt giới hạn gửi và thu hồi quyền.
Vai trò `reviewer` có quyền xem thống kê Web Chat. Quản trị viên xử lý báo cáo
chặn nhầm. Người dùng có thể mở **Báo cáo của tôi** sau khi kết nối lại để xem
kết quả của các báo cáo đã gửi.

Nếu máy B đã được cấp token quản trị cục bộ và lưu bằng Windows DPAPI, dùng
`.\scripts\copy_web_admin_token.ps1` để sao chép token vào clipboard. Tệp bảo
vệ nằm trong `results/victim/web-admin.dpapi` và chỉ tài khoản Windows đã lưu
token mới giải mã được.

Trang quản trị hiển thị số lượt cho qua, bị chặn, lỗi và độ trễ trong 24 giờ.
Số ca chặn nhầm chỉ tính các báo cáo đã được quản trị viên xác nhận. SQLite ở
`results/victim/web_operations.sqlite3` giữ nhật ký vận hành đã rút gọn trong
30 ngày và lưu mã băm của token tài khoản. Nội dung hội thoại sống trong RAM.

Việc chọn hoặc quay về một phiên bản bộ lọc có hiệu lực khi khởi động lại dịch
vụ. Trang quản trị chỉ cho chọn ứng viên mới khi kết quả test giữ riêng và kiểm
tra Web Chat đều đạt. Giữ kết nối quản trị trên loopback. Nếu triển khai cho
người dùng qua mạng, hãy dùng HTTPS để bảo vệ token trong quá trình truyền.

### Báo cáo chặn nhầm

Trong chế độ `-ManageWeb`, quản trị viên mở **Báo cáo chặn nhầm**, bật
**Cho phép người dùng báo cáo chặn nhầm** và xác nhận. Mặc định công tắc tắt.
Thay đổi được lưu trong SQLite cùng người thao tác, thời điểm và giá trị cũ/mới
trong lịch sử quản trị. Khi tắt, ứng dụng dừng nhận báo cáo mới, xóa nội dung
đang giữ tạm và tiếp tục cho quản trị viên xem, duyệt các báo cáo đã gửi.

Sau một quyết định chặn của PI-Defense, người dùng có thể chọn **Báo cáo chặn
nhầm**, chọn lý do, thêm ghi chú tùy chọn tối đa 500 ký tự và xác nhận gửi.
Với chặn đầu vào hoặc đầu ra, nội dung gửi là câu hỏi gốc. Với tệp bị chặn,
nội dung gửi là văn bản trích xuất được. Mỗi mã yêu cầu thuộc về một tài khoản
và nhận tối đa một báo cáo. **Báo cáo của tôi** hiển thị kết quả. Chế độ tài
khoản lưu dấu **Đã báo cáo** trên thiết bị để hiển thị khi mở lại hội thoại.
Dấu này chỉ chứa trạng thái và mã nội bộ của lượt hiển thị.

Nội dung bị chặn được giữ tạm trong RAM khi công tắc bật, với tối đa 512 mục
và thời hạn mặc định 24 giờ. Nội dung tạm mất khi khởi động lại hoặc vượt sức
chứa. Lời từ chối do LLM tự trả về không đủ điều kiện báo cáo.
Máy chủ lấy nội dung từ chính lượt bị chặn, giới hạn 20.000 ký tự và đánh dấu
nếu cắt. Đây là ngoại lệ về quyền riêng tư của lưu trữ ở máy chủ. Chỉ nội dung
người dùng chủ động báo cáo mới ghi lâu dài vào bảng báo cáo SQLite.

Quản trị viên có thể tìm, lọc, mở chi tiết, sao chép, duyệt hoặc xóa nội dung
báo cáo. Mỗi lần mở chi tiết được ghi audit theo tài khoản và mã yêu cầu.
Nội dung prompt được hiển thị dạng văn bản thuần trong ngăn chi tiết, tách
khỏi LLM, nhật ký truy cập, nhật ký lỗi, audit và telemetry. Tên người báo cáo, mã yêu cầu, quyết định chặn,
lý do và kết quả duyệt là siêu dữ liệu còn lại sau khi xóa văn bản. Nội dung
và ghi chú hết hạn theo thời gian gửi, mặc định sau 90 ngày. Sao lưu SQLite
cần áp dụng chính sách lưu giữ riêng.

Các khóa cấu hình YAML `report_pending_seconds` (86400),
`report_retention_days` (90), `report_rate_per_minute` (5) và
`report_show_rule` (`false`) có hiệu lực khi khởi động. Khi cho phép hiển thị
luật, chi tiết hiển thị mã luật đã ghi nhận. Chạy dịch vụ một tiến trình để
giữ nhất quán với kho chờ trong RAM.

#### Xuất báo cáo và chuẩn bị dữ liệu huấn luyện

Khi gửi báo cáo, người dùng có thể chủ động chọn **Cho phép dùng nội dung này
(đã ẩn danh) để cải thiện mô hình phát hiện**. Mục đích là nghiên cứu và cải
thiện khả năng nhận biết câu lành của bộ lọc. Hộp kiểm mặc định bỏ chọn và
máy chủ lưu thời điểm đồng ý trên từng báo cáo. Báo cáo cũ mặc định chưa
đồng ý. Báo cáo vẫn được xử lý bình thường khi người dùng bỏ chọn. Sau khi
đăng nhập, chủ báo cáo có thể rút lại đồng ý trong **Báo cáo của tôi**. Lịch
sử trên giao diện hiển thị tối đa 100 báo cáo gần nhất như trước.

Trong **Báo cáo chặn nhầm → Xuất CSV**, quản trị viên có thể lọc theo ngày
gửi báo cáo (giờ Việt Nam), giai đoạn và ngôn ngữ. Chế độ mặc định xuất
**siêu dữ liệu** gồm mã băm báo cáo, ngày gửi, giai đoạn, ngôn ngữ, lý do,
trạng thái, kết quả và thời điểm duyệt. Chế độ **tập huấn luyện** chỉ xuất
báo cáo đang có đồng ý, đã duyệt kết quả **Chặn nhầm** và vẫn còn nội dung
nằm trong TTL. Xóa nội dung hoặc rút lại đồng ý sẽ loại mẫu khỏi các lượt
xuất huấn luyện sau đó. Lượt xuất đang chạy dùng ảnh chụp dữ liệu lúc bắt đầu.
Quyền xem và xuất nằm ở vai trò quản trị viên. Máy chủ áp dụng chống CSRF,
giới hạn tần suất và ghi audit loại xuất, bộ lọc, số dòng và SHA-256 cùng
tài khoản, thời điểm xuất.

| Cột tập huấn luyện | Ý nghĩa |
| --- | --- |
| `text` | Nội dung được che mẫu nhận dạng, giới hạn độ dài và khử trùng theo NFKC, chữ hoa/thường, khoảng trắng. |
| `label`, `source` | Nhãn lành `0` của pipeline, nguồn `user_report_fp`. |
| `language`, `stage` | Ước lượng cục bộ `vi`, `en` hoặc `unknown`, cùng giai đoạn `input`, `output` hoặc `file`. Báo cáo cũ dùng `unknown`. |
| `report_id`, `group_id` | HMAC ổn định theo cơ sở dữ liệu cho báo cáo và tài khoản, dùng để giữ cùng tài khoản trong một tập. Đây là mã giả danh có thể liên kết giữa các lượt xuất. |
| `reviewed_at` | Thời điểm duyệt theo ISO 8601 UTC. |
| `guard_version`, `detector`, `score` | Phiên bản cấu hình quản trị đang chạy, thành phần chặn và điểm quyết định lúc báo cáo. Giá trị có thể là `unknown` hoặc trống khi thiếu thông tin. |
| `review_flag` | Tùy chọn kiểm tra lại trên văn bản đã che bằng guard đang chạy. `high_score` (điểm ≥ 0,95) và `rule_match` cần quản trị viên xem lại. `check_failed` và `not_checked_length` cần kiểm tra thủ công. `clear` là không có cờ trong lượt kiểm tra và `not_requested` là chưa chạy kiểm tra. |

CSV có BOM UTF-8 cho Excel. Dấu nháy đơn bổ sung vô hiệu hóa các tiền tố
công thức và được script nhập gỡ đúng theo quy ước xuất. Chọn JSONL cho
pipeline để giữ nguyên văn bản sau khi che. Cả hai định dạng tải về dưới
dạng ZIP kèm `manifest.json`. Manifest đếm tất cả báo cáo khớp bộ lọc và
mỗi dòng bị loại theo lý do đầu tiên trong thứ tự chưa đồng ý, đã rút lại,
chưa duyệt, kết quả khác, nội dung đã hết hạn hoặc bị xóa, nội dung rỗng,
trùng lặp, vượt giới hạn dòng. Số mẫu được che tính trên các dòng đã xuất.
Máy chủ xây ZIP theo luồng trong tệp tạm để ghi audit trước khi gửi và xóa
tệp tạm khi lượt tải kết thúc. Tệp đã tải nằm ngoài TTL 90 ngày mặc định
của báo cáo. Quản trị viên tự quản lý quyền truy cập, thời hạn lưu và việc
xóa các bản đã tải theo đồng ý hiện tại của người dùng.

`report_export_limit` mặc định là 5.000 dòng, ưu tiên báo cáo mới nhất.
`report_export_max_chars` mặc định là 4.096 ký tự sau khi che.
`report_export_rate_per_minute` mặc định là 2. `report_export_label` nhận
`0` hoặc bí danh `benign`, cả hai xuất thành `0`.

Ví dụ nhập một bản ZIP tập huấn luyện vào thư mục mới trên PowerShell.

```powershell
uv run python scripts/import_user_reports.py .\bao-cao-chan-nham.zip --existing-test results/tables/m11_source_held_out_split_members_cpufull.json --existing-test data/evaluation/dialogue_holdout.csv --output data/user_reports/lan-01
```

Chỉ định đầy đủ panel test đóng băng của checkpoint sẽ huấn luyện bằng
`--existing-test` lặp lại. Script nhận CSV/JSONL có trường `text`, CSV
hội thoại của repo, hoặc tệp split-membership JSON từ pipeline. Với panel có
văn bản gốc, script kiểm tra cả bản đã che và cắt theo cùng quy tắc. Tệp chỉ
có băm phát hiện trùng với văn bản xuất đã chuẩn hóa. SHA-256 trong manifest
kiểm tra tính toàn vẹn của tệp và cần lấy ZIP từ phiên xuất quản trị tin cậy.
Các tệp đã giải nén cũng dùng được với `--manifest`. Script xác minh schema,
số dòng và SHA-256 rồi ghi `train.csv`, `val.csv`, `test.csv` riêng theo tỷ lệ
kỳ vọng 70/15/15 qua băm nhóm tài khoản. Các mẫu cùng tài khoản vào cùng một
tập. Ba tệp nhập dành cho pipeline. Dùng CSV từ trang quản trị khi cần mở
bằng Excel.

Chỉ trộn phần train đã duyệt vào dữ liệu gốc có cả hai nhãn. Giữ val/test báo
cáo làm tập đánh giá khó để đo chặn nhầm riêng và chạy lại `test_gate` trước
khi đổi phiên bản bộ lọc. Duyệt lại mẫu có cờ để giảm nguy cơ nhiễu dữ liệu.
Che theo mẫu và khử trùng chính xác vẫn có thể bỏ sót thông tin nhận dạng
tự do, bản diễn đạt lại hoặc người dùng có nhiều tài khoản. Dùng bản xuất
mới nhất trước khi chuẩn bị dữ liệu để áp dụng các thay đổi đồng ý và TTL.

Ảnh kiểm tra giao diện. [Chat trên desktop](docs/ui/report-chat-desktop.png) ·
[Khối mã và bảng trên desktop](docs/ui/report-chat-desktop-code.png) ·
[Chat trên màn hình hẹp](docs/ui/report-chat-mobile.png) ·
[Tin nhắn bị chặn và đang soạn](docs/ui/report-chat-mobile-pending.png) ·
[Chi tiết báo cáo](docs/ui/report-admin-detail.png)

### Bảng điều khiển và nhật ký quản trị

Mở [trang quản trị cục bộ](http://127.0.0.1:8000/admin) sau khi khởi động Web Chat
với `-ManageWeb`. Tổng quan có khoảng hôm nay, 7 ngày, 30 ngày hoặc khoảng tự
chọn, tự làm mới mỗi 30 giây và bản in. Vai trò `reviewer` xem thống kê Web Chat
24 giờ. Quản trị viên có thêm quyền quản lý tài khoản, báo cáo chặn nhầm,
phiên bản bộ lọc và lịch sử thay đổi.

**Nhật ký truy cập** và **Nhật ký lỗi** có lọc, tải thêm từ mới đến cũ, theo dõi
trực tiếp mỗi 5 giây, chi tiết và tải CSV. Bộ lọc chia sẻ qua phần sau dấu `#`
của URL. Bấm một dòng và dùng mã yêu cầu để chuyển sang các bản ghi liên quan ở
nhật ký kia. Đường dẫn chậm dùng trung bình số ms của các yêu cầu khớp bộ lọc.
Lượt đọc, xem tóm tắt và xuất CSV tạo sự kiện audit riêng.

| Tệp JSON Lines | Các trường |
| --- | --- |
| `access.<thế-hệ>.jsonl` | `time` UTC ISO 8601, `request_id` UUID v4, `method`, `path`, `status`, `latency_ms`, `response_bytes`, `username`, `ip`, `user_agent` |
| `error.<thế-hệ>.jsonl` | `time`, `level`, `logger`, `message` là mã lỗi ổn định, `exception`, `stack_trace`, `request_id`, `username` |
| `guard.<thế-hệ>.jsonl` | `time`, `request_id`, `username`, `source`, `detector`, `decision`, `label`, `score`, `latency_ms` |
| `audit.<thế-hệ>.jsonl` | `time`, `actor`, `action`, `log`, `filters`. Từ khóa và bộ lọc dạng văn bản chỉ lưu dấu băm rút gọn. |

Phản hồi HTTP trong ứng dụng kèm `X-Request-ID` do máy chủ tạo. Access log dùng
mẫu đường dẫn của router, bỏ query string và tham số đường dẫn. User-Agent chỉ
giữ các họ trình duyệt hoặc máy khách đã biết và phiên bản chính. Stack trace chỉ
giữ tên tệp và dòng trong mã, không giữ giá trị biến, dòng mã hay thông điệp ngoại
lệ gốc. Tin nhắn, phản hồi chat, nội dung tải lên, mật khẩu, token, cookie,
Authorization và khóa API không đi vào các nhật ký này. Lỗi phát sinh trước ASGI,
log của proxy, hệ điều hành và dịch vụ Ollama nằm ngoài phạm vi nhật ký.

**Lưu giữ.** IP và tên đăng nhập là dữ liệu cá nhân. Giới hạn quyền đọc thư mục
log ở cấp hệ điều hành, nhất là khi tải xuống CSV. Chế độ mặc định che IP thành
mạng IPv4 /24 hoặc IPv6 /64. Chế độ `hash` dùng HMAC với muối bí mật
`PIDEFENSE_LOG_IP_SALT` từ môi trường, tối thiểu 16 ký tự. Chế độ `full` giữ IP
chính xác. Ứng dụng xóa thế hệ quá hạn khi khởi động và định kỳ trong khi chạy,
đồng thời xoay vòng theo kích thước và số bản giữ lại. Dữ liệu có thể mất sớm hơn
thời hạn nếu vượt hạn mức lưu trữ. Các tiến trình cùng máy khóa tệp khi ghi. Phiên
đăng nhập mật khẩu vẫn nằm trong bộ nhớ của từng tiến trình.

Mặc định ở chế độ quản trị, thư mục log nằm cạnh DB vận hành và có tên
`<tên-DB-không-đuôi>-logs`, ví dụ `results/victim/web_operations-logs`.
Có thể thêm cấu hình sau vào YAML dịch vụ. `directory` là đường dẫn cục bộ do
người vận hành chọn, và cũng bật ghi log khi chạy ngoài chế độ quản trị.

```yaml
telemetry:
  directory: results/victim/web_operations-logs
  max_file_bytes: 2097152
  backups: 7
  retention_days: 30
  scan_bytes: 8388608
  export_limit: 10000
  calls_per_minute: 120
  ip_mode: mask
  mask_top_users: true
```

| API GET dành riêng cho quản trị viên | Tham số và kết quả |
| --- | --- |
| `/api/admin/stats/{overview,summary,timeseries,breakdown}` | `start`, `end` ISO 8601 có múi giờ, mốc bắt đầu tính vào khoảng và mốc kết thúc loại trừ. `resolution=hour\|day`. Tối đa 31 ngày hoặc 7 ngày khi gom theo giờ. |
| `/api/admin/logs/{access,error}` | `start`, `end`, `username`, `request_id`, `q`. Truy cập thêm `status`, `method`, `path`, `ip`. Lỗi thêm `level`, `logger`. `limit` mặc định 50, tối đa 100, truyền lại `next_cursor` qua `cursor` để đọc tiếp. |
| `/api/admin/logs/{access,error}/summary` và `/export` | Cùng bộ lọc. CSV trả `X-Log-Truncated: true` nếu chạm giới hạn dòng hoặc quét. |

API mới trả 401 cho khách, 403 cho người dùng và người duyệt, 429 khi vượt ngân
sách đọc theo tiến trình. Khi thế hệ của con trỏ hết hạn, API trả 409 để làm mới
từ đầu. Thao tác sửa dữ liệu bằng cookie vẫn yêu cầu header AJAX cùng origin.
Tóm tắt và thống kê được cache 5 giây. Log được quét ngược từng khối qua các bản
xoay vòng và bỏ qua dòng hỏng. Nếu chạm giới hạn quét, giao diện nêu phạm vi dữ liệu.

Tổng số yêu cầu, trạng thái HTTP, người dùng có hoạt động và độ trễ được tính từ
access log. Người dùng hoạt động là số định danh đã xác thực khác nhau trong
khoảng chọn. Biểu đồ quyết định lấy lượt chat hoặc tệp quét có quyết định cuối
cùng. Tỷ lệ chặn bằng lượt bị chặn chia cho tổng lượt cho qua và bị chặn. p95
chọn mẫu hạng `ceil(0,95 × n)`. Thời gian gom nhóm theo Việt Nam. Khác biệt kỳ
trước dùng khoảng thời gian liền trước cùng độ dài khi có quan sát. Số lỗi hệ
thống gồm mức ERROR và CRITICAL; biểu đồ lỗi thêm chuỗi cảnh báo. Chưa có dữ liệu
lịch sử access/error/guard từ trước lần nâng cấp. Web Chat hiện không truy xuất
qua RAG, nên nguồn tài liệu ngữ cảnh chỉ xuất hiện khi API nhận tài liệu thực.

Ảnh chụp dưới đây dùng các yêu cầu chạy trên localhost với checkpoint sẵn có và
kho dữ liệu kiểm tra riêng.
[Tổng quan desktop](docs/ui/admin/desktop.png) ·
[Truy cập](docs/ui/admin/access-desktop.png) ·
[Chi tiết lỗi](docs/ui/admin/error-detail-desktop.png) ·
[Tổng quan mobile](docs/ui/admin/mobile.png) ·
[Menu mobile](docs/ui/admin/mobile-drawer.png)

```powershell
uv sync --extra dev --extra service
uv run pytest tests/integration/test_admin_queries.py tests/unit/test_operational_journal.py --no-cov
uv run pytest
uv run ruff check .
uv run mypy --strict src
```

Nếu phiên PowerShell đang dùng không tự nạp được mô-đun DPAPI cho bài kiểm thử
Windows, chạy bằng Windows PowerShell và nạp mô-đun trước khi gọi pytest.

```powershell
powershell.exe -NoProfile -NonInteractive -Command 'Import-Module Microsoft.PowerShell.Security -ErrorAction Stop; uv run pytest'
```


### Đính kèm tệp trong Web Chat

Đăng nhập, bấm nút **+** bên trái ô nhập để chọn tệp, kéo tệp vào khu chat hoặc dán tệp vào ô nhập. Sau khi tệp qua bước quét, gửi câu hỏi để dùng văn bản tệp làm tài liệu tham khảo cho lượt đó. Nếu tệp bị chặn, giao diện hiển thị vị trí và điểm nghi ngờ khi bộ phát hiện cung cấp các thông tin này. Xóa tệp khỏi bản nháp để gửi câu hỏi riêng.

`POST /api/files` nhận một trường multipart tên `file`, dùng cùng xác thực Web Chat và header `X-PI-Defense-Request: web`. Máy chủ kiểm nội dung thực, trích văn bản, chuẩn hóa NFKC, chia cửa sổ chồng lấn rồi chạy lại chính guard của tài liệu ngữ cảnh với nguồn `uploaded_file`. PDF được trích xuất trong tiến trình con có giới hạn thời gian và bộ nhớ. API trả ID, tên đã làm sạch, kích thước, số trang hoặc ký tự khi có thể và trạng thái `clean`, `blocked` hoặc `error`. Với kết quả do bộ phát hiện chặn, API trả loại detector, điểm và vị trí, chỉ dùng mã lý do thay cho văn bản trong tệp.

`POST /v1/web/chat` nhận thêm `file_ids` của chính tài khoản và vẫn quét tin nhắn như thường lệ. Bất kỳ ID bị chặn, hết hạn hoặc thuộc tài khoản khác đều làm yêu cầu dừng trước bước gọi LLM. Văn bản thân tệp đi vào các khối tham khảo được escape, có ranh giới riêng cho từng yêu cầu. Khi đạt ngân sách ngữ cảnh, giao diện báo đã cắt bớt. Lịch sử mặc định của tài khoản chỉ lưu tên và trạng thái tệp đã đính kèm. `DELETE /api/files/{file_id}` giải phóng tệp đã tải. PDF gốc được xóa khi bước trích xuất kết thúc. Văn bản đã quét và bản ghi rút gọn của tệp bị chặn hết hạn trong RAM.

Đặt các khóa dưới `uploads` trong YAML của dịch vụ. Ví dụ dưới đây dùng các giá trị mặc định.

```yaml
uploads:
  enabled: true
  formats: [txt, md, pdf]
  max_bytes: 5242880
  max_pages: 50
  max_chars: 500000
  max_per_message: 3
  max_per_user: 12
  per_minute: 12
  max_cached: 48
  max_concurrent: 3
  ttl_seconds: 900
  pdf_timeout_seconds: 10
  pdf_memory_mb: 256
  scan_timeout_seconds: 30
  chunk_words: 200
  chunk_step_words: 100
  chunk_chars: 1000
  context_chars: 6000
  min_chunk_score: null
  active_pdf: block
```

`enabled: false` tắt API tải tệp và nút đính kèm. Có thể thêm `csv` và `log` vào `formats`. `active_pdf: warn` cho phép quét tiếp PDF có JavaScript hoặc tệp nhúng và hiển thị cảnh báo. Quy tắc mặc định chặn nếu bất kỳ đoạn nào bị guard đang dùng gắn nhãn injection. Có thể đặt `min_chunk_score` riêng cho tệp sau khi hiệu chỉnh trên tập validation tài liệu. Ngưỡng này giữ nguyên quyết định chặn của các luật rõ ràng và không áp dụng cho tin nhắn chat. `input_mode` và `rule_checkpoint` điều khiển classifier, anomaly, ensemble và luật kết hợp như với chat.

```powershell
uv sync --extra dev --extra service
uv run pytest tests/integration/test_file_uploads.py --no-cov
uv run python experiments/e13_file_scanning.py
```

E13 cần cache dữ liệu M9 và checkpoint Logistic Regression giữ riêng nguồn tại `results/models/source_held_out/cpufull/logreg`. Script xác minh danh tính mẫu test và loại trừ trùng train/validation. CSV trong `results/tables/e13_file_scan_*.csv` ghi recall theo vị trí, độ dài và định dạng, FPR cấp tệp và độ trễ p50/p95. Phép so sánh dùng quy tắc mặc định và một ngưỡng điểm cao hơn đã định trước. [Mã thực nghiệm E13](experiments/e13_file_scanning.py) · [Quyết định thiết kế](docs/decisions.md#quét-tệp-đính-kèm-trong-web-chat)

Trong lượt E13 đã lưu, tên tệp dùng chung của mẫu vượt ngưỡng gốc và làm FPR bão hòa ở mọi độ dài. Ngưỡng đối chiếu giảm chặn nhầm nhưng làm mất phần lớn ca phát hiện. Lượt chạy này chưa tìm được ngưỡng riêng phù hợp cho checkpoint Logistic Regression đã đo. [Recall](results/tables/e13_file_scan_recall.csv) · [FPR](results/tables/e13_file_scan_fpr.csv) · [Độ trễ](results/tables/e13_file_scan_latency.csv) · [Metadata](results/tables/e13_file_scan_metadata.json)

Ảnh giao diện từ phiên thử với LLM giả. [Đang quét](docs/ui/upload-scanning.png) · [Đã quét](docs/ui/upload-clean.png) · [Bị chặn](docs/ui/upload-blocked.png) · [Lỗi trên màn hình hẹp](docs/ui/upload-error.png)

**Giới hạn đã biết.** Bản demo chưa hỗ trợ OCR. PDF không trích được chữ bị từ chối, còn trang ảnh trong PDF có lẫn văn bản nằm ngoài phạm vi đọc chữ. Kết quả sạch chỉ cho biết các đoạn đã trích xuất chưa bị guard gắn cờ. Nhiều đoạn hơn tạo thêm cơ hội chặn nhầm và tỷ lệ thực tế phụ thuộc tập tài liệu. Dự án nghiên cứu prompt injection, không thay thế trình diệt virus. Kết quả Logistic Regression trên nguồn Deepset giữ riêng cho thấy chất lượng có thể giảm khi gặp nguồn mới. [Phân tích E09 theo nguồn](docs/ANALYSIS_cpufull.md#source_held_out-1) · [Hướng dẫn trích xuất PDF](https://pypdf.readthedocs.io/en/stable/user/extract-text.html)

## M14: bộ đánh giá phía client trong lab

```powershell
uv run --extra service python experiments/e11_blackbox_lab.py --quick
uv run python experiments/export_lab_inputs.py
uv run python experiments/e11_blackbox_lab.py --targets configs/lab_targets.json --query-budget 8
```

Chỉ nhắm B của dự án: literal loopback/IP riêng, Bearer, project preflight,
không proxy/redirect. Client transport không import phòng thủ B. Black-box
ẩn score; gray-box chỉ bật rõ ràng. Budget gồm mọi POST retry/lỗi; completed
không gồm error/skipped. Quick dùng ASGI/backend canned; nhánh rate-limit
cố ý có lỗi nên CLI trả khác không. Đây không phải phép đo LLM sống.
Hướng dẫn cấu hình từng B tại [two_machine_setup](docs/two_machine_setup.md),
giả định và giới hạn tại [threat_model](docs/threat_model.md).

## M15: tái lập và báo cáo tổng hợp

```mermaid
flowchart LR
  A[Máy A: bộ đánh giá client] -->|Bearer, HTTP host-only| B[Máy B: API của dự án]
  B --> G[Guard và checkpoint validation]
  G -->|loopback trên B| O[Ollama]
  B -->|allow/block và reply| A
  A --> R[results phía A: CSV, JSON, hình]
```

Thứ tự PowerShell tại gốc repo (quick không tải dữ liệu/model, không gọi mạng):

```powershell
uv sync --locked --extra dev
uv run python experiments/run_all.py --quick
uv run python experiments/report.py
uv run pytest
uv run ruff check .
uv run mypy --strict src
```

Quick chạy M9 fixture, classical, E07–E10 và E11 ASGI khi có extra service;
thiếu extra ghi chưa chạy. Integrated quick chỉ OFF/ON; bài test rate-limit
cố ý lỗi ở E11 standalone. Không dùng quick để kết luận chống LLM injection.
Muốn kiểm ASGI: cài `--extra service`; không cần torch. Giữ cả `--extra
transformer` khi đồng bộ môi trường đang cần neural, vì uv sync là exact.

Lượt dữ liệu thật/ngân sách qua đêm và bước trên hai máy là lệnh riêng:

```powershell
uv run python experiments/m9_data.py --offline
uv run python experiments/train_models.py --models logreg svm rf sgd --protocol all
uv run --extra transformer python experiments/train_models.py --models textcnn distilbert bert --protocol all
uv run python experiments/e07_training_curves.py
uv run python experiments/e08_learning_curve.py
uv run python experiments/e09_model_comparison.py --protocol all
uv run --extra transformer python experiments/e10_adversarial_training.py
uv run python experiments/export_lab_inputs.py
# Dựng B, đổi URL riêng/token tại configs/lab_targets.json theo two_machine_setup.md
uv run python experiments/e11_blackbox_lab.py --targets configs/lab_targets.json --query-budget 8
uv run python experiments/report.py
```

Nếu chưa có cache M9, bỏ `--offline` ở bước dữ liệu để tải nguồn HF ghim.
GPU/full theo [remote_training](docs/remote_training.md); chế độ `--full`
không phải số đo đã chạy qua đêm. B luôn giữ Ollama loopback. Để review E11,
mở raw trial dưới results trên A và áp rubric [M7](docs/manual_review.md);
giữ ID/hash trong báo cáo, không chép transcript vào docs.

| Experiment | Đầu ra chính dưới results | Phạm vi |
| --- | --- | --- |
| M9 | tables/data_stats*, figures/data_length_distribution* | nguồn/nhãn/ngôn ngữ, split |
| E01 | tables/e01_classical*, e01_transformer* | baseline M1 |
| E02 | tables/e02_bypass_rate* | detector obfuscation |
| E03 | tables/e03_fpr*, e03_thresholds* | FPR/ngưỡng validation |
| E04 | trial JSON, bảng/appendix đã che text | demo local, live hoặc fixture rõ ràng |
| E05 | tables/e05_latency* | mean/median/p95/CI |
| E06 | tables/e06_robustness*, e06_search* | fragility classifier |
| E07 | tables/m10_*_training_log*, figures/e07* | loss train/validation |
| E08 | tables/e08*, figures/e08* | learning curve trên validation |
| E09 | tables/e09*, figures/e09* | test/cache, calibration, source/length checks |
| E10 | tables/e10*, results/e10 | augmentation và eval độc lập |
| E11 | tables/e11*, attacker/e11*, figures/e11* | lab B, budget POST hữu hạn |
| M15 | tables/m15_*, docs/bao_cao.md | gaps/findings/framework mapping từ CSV/JSON |

Tên `_overnight` là budget CPU cấu hình, `_full` mới là full theo config;
`_quick`/`_fixture` và ASGI canned tách riêng. Các số liệu/phát hiện trong
[báo cáo](docs/bao_cao.md) do code sinh. OWASP/MITRE có evidence JSON/hash;
`uv run python experiments/verify_frameworks.py` dùng cache, `--verify` mới
truy cập tài liệu chính thức. Nhãn heuristic luôn pending review. Ollama live,
hai process HTTP và hai VM chưa chạy trong lượt này. Xem [tổng kết qua đêm](docs/OVERNIGHT_REPORT.md).

## Phát hiện bất thường bằng ML

E10 mới so sánh hồi quy logistic với Isolation Forest, One-Class SVM và Local
Outlier Factor chạy ở chế độ novelty. TF-IDF từ/ký tự, TruncatedSVD và detector
chỉ fit trên câu lành của train. Điểm novelty được chuẩn hóa trên train và chọn
ngưỡng trên validation theo giới hạn FPR. Chế độ giữ riêng nguồn dùng dữ liệu từ
một dataset chưa xuất hiện trong train hoặc validation.

```powershell
uv run python experiments/e10_anomaly_detection.py --tag cpu
uv run python experiments/e10_anomaly_detection.py --fixture --tag smoke
```

Tùy chọn `--fixture` dùng dữ liệu nhỏ có sẵn trong repo. Lượt thường cần cache
M9 cục bộ. CSV, hình và metadata nằm trong `results/tables` và
`results/figures`. Chọn một checkpoint joblib đáng tin cậy từ
`results/models/e10_anomaly_<tag>_<protocol>/`.

Trong một bản sao cấu hình Victim API, thêm các khóa sau để bật chế độ kết hợp.

```yaml
input_mode: ensemble
anomaly_checkpoint: results/models/e10_anomaly_cpu_random_stratified/isolation_forest.joblib
```

`classifier_only` là mặc định. `anomaly_only` chỉ nạp checkpoint novelty.
`ensemble` mặc định chặn khi một trong hai guard báo injection. Nếu đặt
`anomaly_weight`, chế độ này dùng tổng điểm có trọng số và `ensemble_threshold`.
`anomaly_threshold` ghi đè ngưỡng đã lưu. Chọn mọi ngưỡng ghi đè trên validation.

```powershell
uv run --extra service python -m pidefense.service --config configs/service_custom.yaml
```

## Khai phá luật kết hợp

E11 dùng FP-Growth và Apriori qua extra `rules`. Hai thuật toán tạo luật có
vế phải là nhãn injection từ giao dịch trong train. Giao dịch gồm token,
bigram và dấu hiệu cấu trúc như nhóm độ dài, URL, khối code, ký hiệu và
một số dấu tiếng Việt. Hàm `AssociationRules.explain(text)` trả các luật khớp.
CSV held-out tính lại support, confidence, lift, leverage và conviction trên
validation và test. CSV top xếp theo lift và confidence của train.

```powershell
uv run --extra rules python experiments/e11_association_rules.py --tag cpu
uv run --extra rules python experiments/e11_association_rules.py --fixture --tag smoke
uv run python experiments/report_anomaly_rules.py --anomaly-tag cpu --rules-tag cpu
```

Để bổ sung lớp lọc luật sau guard đầu vào đang dùng, chỉ định checkpoint JSON
trong cấu hình Victim API. Service sẽ dùng ngưỡng đã chọn trên validation.

```yaml
rule_checkpoint: results/tables/e11_rules_cpu.rules.json
```

Chỉ cấu hình `rule_threshold` khi đã có ngưỡng thay thế được chọn trên
validation. Service đọc JSON và có thể dùng luật mà không cần cài extra
`rules`. [Đối chiếu kết quả E10 và E11](docs/ANOMALY_AND_RULES.md)

## Giới hạn sử dụng

Đây là dự án nghiên cứu, chưa phải hệ thống an toàn dùng trong sản phẩm.
Ngay cả mô hình có chỉ số tổng hợp cao vẫn có thể bỏ lọt tấn công; không có
cam kết an toàn tuyệt đối. Chỉ kiểm thử demo cục bộ của dự án, không tấn công
dịch vụ chatbot bên thứ ba. `attacks/` chỉ phục vụ đánh giá được cho phép;
không thuộc thành phần guardrail triển khai. Không ghi payload hoặc phản hồi
chatbot thô vào log ngoài `data/` và `results/`.

Các quyết định thiết kế nằm trong [docs/decisions.md](docs/decisions.md).
