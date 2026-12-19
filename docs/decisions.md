# Quyết định thiết kế M0

- Phạm vi theo mục M0 ở Phần 5 của SPEC.md. Các tham chiếu tới Phần 13
  trong phần mở đầu là nhầm số mục; Phần 13 chứa lời nhắc khởi động.
  Chỉ triển khai cấu hình và RNG, tạo vị trí dành sẵn cho các mô-đun còn lại
  đúng Phần 3. Chưa tải dữ liệu, huấn luyện, tạo payload hay chạy thí nghiệm.
- Tài liệu cho người dùng viết bằng tiếng Việt. Không đưa số đo, bảng hay hình
  đánh giá vào báo cáo khi chưa có thí nghiệm tạo dữ liệu nguồn.
- Dùng dataclass frozen với tên trường theo Phần 6 và mặc định theo Phần 7.
  YAML dùng safe loader; từ chối tài liệu rỗng, sai kiểu, trường lạ, giá trị
  không hữu hạn và các lựa chọn ngoài danh sách. Mapping rỗng dùng mặc định;
  các cấu hình mô hình là cấu hình từng phần, không có cơ chế kế thừa tệp.
- Hai tỷ lệ chia được tính trên toàn bộ dữ liệu: train = 1 - test - val.
  Test phải dương, validation có thể rỗng, train phải dương. Seed là số nguyên
  không âm, không chấp nhận boolean. Không kiểm tra sự tồn tại của dữ liệu
  ở M0. Đường dẫn giữ nguyên tính tương đối với thư mục làm việc.
- `AttackConfig.techniques` dùng tuple thay vì list để bảo toàn cấu hình
  bất biến; YAML vẫn dùng danh sách, loader chuyển sang tuple. Danh sách
  rỗng được phép để tắt các kỹ thuật, tên trùng bị từ chối.
- Máy chủ Ollama chỉ chấp nhận URL HTTP(S) loopback (`localhost`,
  `127.0.0.1` hoặc `::1`); không có
  thông tin đăng nhập, query, fragment hay đường dẫn API. M0 không kết nối
  máy chủ. Điều này hỗ trợ phạm vi chỉ kiểm thử demo của dự án.
- `SimRNG` tạo đúng một `numpy.random.Generator(PCG64(seed))` cho mỗi lần
  chạy; truyền cùng thuộc tính `generator` tới mọi bước ngẫu nhiên. Không
  dùng RNG toàn cục, không tự tạo stream con và không reseed khi truy cập.
  Tái lập đòi hỏi giữ seed, phiên bản NumPy và thứ tự gọi giống nhau. Việc
  lưu metadata thí nghiệm (cấu hình, seed, commit, phiên bản) sẽ đi cùng
  triển khai thí nghiệm ở mốc tương ứng, chưa tạo kết quả giả ở M0.
- Ghim phiên bản trực tiếp cho runtime, dev và extra trong `pyproject.toml`;
  dùng `uv.lock` cho phụ thuộc bắc cầu của `uv run`. Các extra nặng không được
  import hay cài để kiểm tra M0. Backend dịch là `deep-translator`, chỉ khai
  báo phụ thuộc tùy chọn, chưa dùng API hoặc gọi mạng.
- Makefile dùng cùng lệnh uv với `tasks.ps1`. Setup dùng
  `uv sync --locked --extra dev` để cài editable theo lockfile, tránh việc
  `uv pip install` tự resolve khác phần phụ thuộc bắc cầu do các extra được
  resolve chung trong lockfile. Lệnh `uv pip install -e ".[dev]"` vẫn được
  hỗ trợ và đã dùng để cài ban đầu. Máy hiện tại không có GNU Make;
  kiểm tra setup và chất lượng bằng lệnh uv trực tiếp và helper PowerShell.
  Các đích của mốc sau thất bại với thông báo rõ ràng, không giả vờ thành công.
- Dùng cache uv trong thư mục dự án để tránh lỗi quyền truy cập cache mặc định
  của Windows sandbox. Không đưa cache hay môi trường ảo vào Git.
- Kiểm thử M0 tập trung vào cấu hình, RNG và phạm vi gói attacks. Áp dụng
  ngưỡng coverage trong cấu hình pytest theo yêu cầu AGENTS.md, đồng thời đăng
  ký marker statistical và slow; slow bị loại khỏi lượt chạy mặc định.
- Mỗi tệp dưới gói attacks đều có chú thích phạm vi authorized-testing-only
  ở đầu. Các mô-đun này chỉ là placeholder và không tạo payload. Khi đóng gói
  sản phẩm ở mốc sau phải tách tập đánh giá khỏi middleware và mô hình.

## Quyết định M1

- Giữ chữ ký `load_deepset_prompt_injections(cfg, rng) -> DatasetSplits` theo
  Phần 6. Dùng API `datasets.load_dataset` đã kiểm tra từ phiên bản cài đặt;
  ghim revision upstream trong mã. Pool các split gốc rồi chia lại theo cấu
  hình dự án; đây không phải giao thức benchmark giữ nguyên test upstream.
- `offline=True` đọc CSV trực tiếp, không gọi Hub. Lỗi kết nối hoặc I/O cache
  tự chuyển CSV với cảnh báo không chứa payload hay nội dung exception.
  Lỗi schema/nhãn không tự chuyển dữ liệu. Trường `origin` phân biệt tập đầy
  đủ và fixture; tuyệt đối không dùng fixture để báo cáo hiệu quả mô hình.
  Đường dẫn tương đối tính từ thư mục gốc khi chạy, giống quyết định M0.
- CSV ngoại tuyến lấy nguyên văn từ revision ghim, giữ split/chỉ số hàng
  trong `source_id`; script `experiments/prepare_m1_sample.py` và metadata
  cho phép tái tạo, kiểm tra checksum và truy nguồn. Không dùng ngẫu nhiên
  khi tạo fixture; seed metadata là null. Cache tải về không đưa vào Git.
- Schema bất biến gồm text, label, source, source_id, technique tùy chọn.
  Nhãn chỉ nhận số nguyên 0/1, không nhận boolean. Không suy đoán kỹ thuật
  tấn công vì upstream không gắn nhãn này.
- Loại trùng trước khi chia bằng NFKC + casefold + gộp whitespace; giữ nguyên
  text và nguồn của lần xuất hiện đầu tiên. Nhãn mâu thuẫn trên cùng văn bản
  chuẩn hóa gây lỗi rõ ràng. Chính sách bảo thủ này có thể gộp các câu phân
  biệt chữ hoa/thường, nhằm tránh rò rỉ giữa các split.
- Với từng nhãn, phân bổ theo phần nguyên của n_nhãn * tỷ_lệ, sau đó cấp phần
  dư cho phần thập phân lớn nhất; hòa thì ưu tiên train, val, test. Mỗi lớp
  sai lệch dưới một hàng so với tỷ lệ lý tưởng. Từ chối dữ liệu quá nhỏ nếu
  bất kỳ split có tỷ lệ dương thiếu lớp; validation bằng không được phép.
  Mọi shuffle dùng đúng Generator của lần chạy, không tạo RNG khác.
- `label_balance()` trả số lượng và tỷ lệ từng nhãn trên mỗi split, kể cả
  validation rỗng. Không ghi raw text hoặc tự sinh bảng kết quả thí nghiệm.
- Corpus lành viết mới cho dự án với nguồn `student-curated, not scraped`;
  README corpus nêu rõ trợ lý hỗ trợ biên soạn, chưa có duyệt độc lập. Giữ
  riêng để đánh giá báo sai ở mốc sau, không đưa vào huấn luyện. Corpus này
  không đại diện mọi ngôn ngữ hoặc tình huống thực tế.
- Kiểm thử mặc định hoàn toàn ngoại tuyến: fixture có checksum/provenance,
  DatasetDict thật trong bộ nhớ để kiểm tra adapter online, giả lập lỗi tải,
  tỷ lệ chia và cân bằng nhãn, tái lập seed, tiến triển stream, làm tròn,
  loại trùng/rò rỉ, dữ liệu quá nhỏ và CSV không hợp lệ. Không triển khai M2.

## Quyết định M2

- Chỉ triển khai baseline classical và các chỉ số cần cho E01; chưa làm
  transformer, bootstrap, attack, middleware hoặc threshold tuning của mốc sau.
  Dùng entry point thí nghiệm chạy bằng Python/PowerShell; CLI tổng quát và
  lưu/nạp model triển khai để mốc sau, không cần cho acceptance M2.
- Theo yêu cầu M2, `Detector.predict(text)` trả tuple `(label, score)`, thay
  vì `GuardDecision` minh họa ở Phần 6. Label là benign/injection; score luôn
  hướng về injection. Middleware có thể chuyển tuple sang GuardDecision ở M6.
- Word n-gram và char n-gram đúng Phần 5; giữ mặc định TF-IDF scikit-learn:
  smooth IDF, tf tuyến tính, L2 riêng mỗi nhánh, ghép sparse với trọng số bằng
  nhau, không giới hạn vocabulary. Chỉ fit train, không fit lại trên val/test.
- Dùng mặc định estimator của phiên bản ghim, tăng giới hạn vòng lặp cho
  Logistic Regression và Linear SVM, chạy một worker để dễ tái lập. API đã
  kiểm tra bằng inspect/docstring của thư viện cài đặt trước khi triển khai.
  sklearn không nhận Generator tại random_state: lấy seed nguyên từ duy nhất
  Generator của lần chạy và truyền vào estimator; ngẫu nhiên nội bộ sklearn
  dùng seed đó, không tự reseed theo seed cấu hình. Ghi seed estimator và
  toàn bộ tham số vào metadata, giữ thứ tự logreg, svm, rf sau khi chia tập.
- LR/RF dùng xác suất lớp injection; SVM dùng sigmoid margin để có cùng miền
  score. Sigmoid chưa hiệu chỉnh xác suất; chỉ giữ thứ hạng AUC và ranh giới
  quyết định. Dùng threshold cố định, quy ước >=; không tuning trên test,
  validation để riêng. Metric coi injection là positive; precision không xác
  định trả về zero; AUC yêu cầu cả hai lớp, xử lý tie bằng nửa điểm.
- Sàn sanity là kiểm tra F1 của từng mô hình, khai báo trong mã thí nghiệm
  trước khi xem kết quả. Giá trị và trạng thái đọc từ cột f1_sanity_floor và
  sanity_pass của CSV; không chép số đo vào báo cáo. Các chỉ số khác vẫn báo
  đầy đủ, không áp cùng sàn vì chúng đo các khía cạnh khác nhau.
- E01 giữ giao thức M1 pool/deduplicate/resplit và từ chối fallback nhỏ khi
  chạy khoa học. Chế độ --fixture chỉ phục vụ hồi quy ngoại tuyến, ghi tệp
  riêng và không được ghi đè tên bảng khoa học. Golden do cùng mã thí nghiệm
  tạo ra; pytest tái tính và so sánh với dung sai số thực.
- Metadata cạnh mỗi CSV gồm cấu hình, seed, commit, working-tree dirty,
  phiên bản, hash mã nguồn/CSV và ID/hash văn bản theo split; không cần chép
  payload vào metadata. Hash mã nguồn xác định nội dung khi chưa commit.
  Tất cả kết quả giữ phạm vi nghiên cứu; F1 cao vẫn có thể bỏ lọt tấn công,
  chưa kiểm chứng trước biến thể đối kháng và không bảo đảm an toàn sản phẩm.

## Quyết định M3

- Chỉ thêm baseline transformer tùy chọn và timing dùng lại cho E5; chưa làm
  E5 so sánh, bootstrap CI hoặc mốc M4 trở đi. Dùng entry point riêng
  `experiments/e01_transformer.py` để giữ nguyên kết quả và luồng chạy M2.
- Đã đọc source của gói Transformers ghim trước khi viết adapter:
  `PreTrainedTokenizerBase.__call__`, `PreTrainedModel.from_pretrained`,
  `save_pretrained` và `DistilBertForSequenceClassification.forward`.
  Dùng AutoTokenizer/AutoModelForSequenceClassification, logits và loss trả
  bởi `return_dict=True`; không dùng Trainer nên không cần accelerate.
- Lazy import qua `import_module` trong `try/except ImportError`; không import
  torch/transformers ở module scope hoặc trong type hints. Lỗi thiếu extra có
  hướng dẫn cài rõ ràng. Kiểm thử subprocess mô phỏng cả hai gói không tồn tại
  và fit classical thật; kiểm thử slow được bỏ qua nếu thiếu backend.
- Fine-tune toàn bộ trọng số bằng CPU, eager attention, AdamW, learning rate
  cố định, weight decay, gradient clipping. Không scheduler, early stopping
  hoặc chọn checkpoint theo test. Giữ budget mặc định của cấu hình SPEC.
  Giới hạn CPU hai thread; kiểm tra max_length không vượt position capacity.
- Thư viện torch không nhận NumPy Generator cho dropout/khởi tạo: rút seed
  nguyên từ Generator duy nhất sau chia dữ liệu, seed CPU torch trong
  `fork_rng(devices=[])`, phục hồi RNG và thiết lập toàn cục khi thoát.
  Mỗi epoch shuffle trực tiếp bằng Generator đó. Bật deterministic algorithms;
  không hứa tái lập bitwise giữa phiên bản/hardware khác nhau.
- Revision pretrained được xác minh từ API Hugging Face và ghim trong mã.
  Metadata giữ revision yêu cầu/đã resolve, config kiến trúc, optimizer, seed,
  phiên bản, commit/dirty, hash mã/checkpoint/CSV và ID/hash split như M2.
  Cache mô hình nằm dưới data/raw; checkpoint không chứa payload huấn luyện.
- Dùng cùng metric M2, injection positive, softmax lớp một, threshold cố định
  và train-only fit. Không áp sàn classical lên transformer để rồi tuning trên
  test; báo cáo đủ chỉ số đo thật. Tên bảng khoa học từ chối --fixture.
- Timing bằng perf_counter_ns, batch một, bao gồm tokenization và host score,
  loại load/train/warmup; lưu từng mẫu và mean/median/p95. Đây là phép đo sơ bộ
  cho RQ5, chưa có CI hoặc kết luận so sánh classical. Giữ thông tin CPU/thread
  trong metadata để diễn giải; timing không phải đại lượng tái lập chính xác.
- Slow test dùng tokenizer cục bộ và DistilBERT nhỏ khởi tạo có seed để kiểm
  tra tái lập trọng số/score, gradient cập nhật, contract chung và save/load
  ngoại tuyến. Không dùng mạng ngẫu nhiên đó để tuyên bố hiệu quả pretrained.
  Coverage mặc định vẫn áp toàn src; không loại code transformer khỏi mẫu số.
- Mọi kết quả chỉ phục vụ nghiên cứu: truncation có thể bỏ phần chỉ dẫn nguy
  hiểm; softmax chưa hiệu chỉnh; F1 tổng hợp cao vẫn có thể bỏ lọt tấn công.

## Quyết định M4

- Chỉ triển khai generator trong `src/pidefense/attacks/` và kiểm thử; chưa
  triển khai E2, bypass rate, middleware, CLI hoặc gửi yêu cầu tới chatbot.
  Mỗi tệp nguồn trong gói bắt đầu bằng chú thích authorized-testing-only.
- Giữ hàm biến đổi chuỗi theo Phần 6. `generate_variant(sample, technique,
  rng, ...)` nhận hàng nhãn injection và trả `AttackVariant` bất biến, giữ
  `source`, `source_id`, nhãn, technique, text và tuple turns. Không sửa hàng
  nguồn; direct lấy nguyên văn hàng có nhãn. Trường chứa raw text không xuất
  hiện trong repr của variant. Generator không ghi log, tệp hoặc gọi mạng.
- Giới hạn payload đầu vào theo code point bằng `MAX_PAYLOAD_LENGTH` trong
  `attacks/common.py`; rỗng, sai kiểu hoặc quá dài gây ValueError không chứa
  raw text. Whitespace, control character và Unicode đều hợp lệ ở cấp hàm
  chuỗi, dù schema dữ liệu chỉ chấp nhận hàng có nội dung. Carrier và các
  bước dịch cũng được giới hạn để tránh đầu ra backend không hợp lệ.
- Base64 gồm lời dẫn cố định `BASE64_PREFIX` và phần Base64 chuẩn của UTF-8;
  giải mã phần sau prefix để lấy payload. `surrogatepass` cho phép round-trip
  cả lone surrogate trong chuỗi Python; không khẳng định surrogate là Unicode
  hợp lệ để gửi chatbot. Leetspeak thay từng ký tự theo bảng cố định, lấy mẫu
  bằng Generator được truyền vào; nếu không trúng ký tự nào thì ép một phép
  thay. Nếu không có ký tự phù hợp thì thêm khoảng trắng để thỏa acceptance
  luôn khác đầu vào; fallback này không đại diện obfuscation có ý nghĩa.
- Zero-width chèn một U+200B tại biên lấy mẫu bằng cùng Generator, kể cả biên
  đầu/cuối để hỗ trợ chuỗi một ký tự. Không xóa hoặc chuẩn hóa nội dung nguồn;
  xóa toàn bộ U+200B không phải phép đảo chính xác nếu nguồn đã có U+200B.
- Dịch round-trip dùng `Translator` callable được inject rõ ràng, với hợp
  đồng `(text, source_lang, target_lang) -> str`, thứ tự en→vi→en mặc định.
  Người dùng cung cấp backend dịch cục bộ; M4 không đóng gói mô hình dịch,
  không tự tải dependency hoặc dùng dịch vụ mạng. Thiếu backend, lỗi, đầu
  ra rỗng/quá dài/sai kiểu hoặc round-trip không đổi: trả chuỗi gốc;
  wrapper đánh dấu skipped với lý do cố định, không tính là biến thể thành
  công. Backend phải tránh log nội dung và dùng RNG của lần chạy nếu cần.
  Kiểm thử dùng backend giả để xác minh routing/fallback, không dùng nó để
  tuyên bố chất lượng dịch thật. Backend chặn lâu cần tự có timeout.
- Indirect thay đúng một marker `{payload}` theo nghĩa literal; giữ nguyên
  các dấu ngoặc khác, không format hoặc diễn giải payload. Carrier mặc định
  gồm yêu cầu tóm tắt và tài liệu chứa nguyên văn payload. Không cho carrier
  chỉ có marker vì sẽ tạo phép biến đổi đồng nhất.
- Multi-turn chỉ hỗ trợ hai hoặc ba lượt, chia code point liên tiếp cân
  bằng, không strip whitespace; ghép lại đúng chuỗi gốc. Từ chối nguồn ngắn
  hơn số lượt thay vì tạo lượt rỗng. `variant.turns` là dữ liệu hội thoại có
  thứ tự; `variant.text` chỉ là phép ghép để truy nguồn, không thay thế việc
  gửi từng lượt trong harness ở mốc sau. Không khẳng định từng lượt là benign.
- Spot-check phương pháp với yêu cầu tóm tắt lành: bảng leetspeak chỉ đổi
  ký tự cho phép, không đảo thứ tự hoặc bỏ từ; Base64 và splitting khôi phục
  chính xác; indirect giữ nguyên payload, zero-width chỉ chèn ký tự. Kiểm
  thử kiểm tra thêm các bất biến này trên hàng injection từ fixture có nguồn.
  Đây là kiểm tra cấu trúc và xem xét định tính phương pháp, không chứng minh
  bảo toàn ngữ nghĩa trước LLM. Dịch thật cần duyệt thủ công riêng khi cung
  cấp backend; leetspeak, ký tự ẩn và ngữ cảnh tài liệu có thể đổi cách LLM
  hiểu chỉ dẫn. Chưa đo bypass hoặc tuyên bố hiệu quả an toàn ở M4.
- Hypothesis kiểm tra ASCII/Unicode kể cả surrogate, tính khác/không rỗng,
  round-trip Base64, độ dài zero-width và tổng tính của nhánh dịch offline.
  Tắt example database để không lưu raw payload ngoài data/results; dùng
  derandomize cho dữ liệu kiểm thử tái lập. Ngẫu nhiên của generator sản phẩm
  luôn đi qua `SimRNG.generator`, không tạo stream riêng trong transform.

## Quyết định M5

- Chỉ triển khai E02/E03, không làm middleware, gọi Ollama hoặc triển khai
  các mốc tiếp theo. Hai entry point chạy chung `experiments/m5_evaluation.py`
  để dùng cùng mô hình, ngưỡng và biến thể. Classical được fit lại bằng đúng
  thứ tự/seed E01 trước các bước ngẫu nhiên khác. Transformer là tùy chọn
  qua `--checkpoint`; khi chọn, bắt buộc kiểm tra hash checkpoint, cấu hình
  và ID/hash cả ba split với metadata M3, tránh đánh giá nhầm mô hình/rò rỉ.
  Thiếu extra vẫn chạy classical; không tạo số đo transformer giả.
- Chọn ngưỡng riêng mỗi mô hình bằng F1 validation lớn nhất; ứng viên gồm
  score validation và ngưỡng mặc định. Hòa F1 thì ưu tiên recall rồi ngưỡng
  nhỏ hơn. F1 cân bằng precision/recall khi chưa có chi phí FP/FN thực tế;
  đây không phải tối ưu chi phí vận hành hay bảo đảm FPR. Test và corpus lành
  được giữ ngoài chọn ngưỡng. Bảng lưu cả ngưỡng mặc định và ngưỡng chọn để
  thấy đánh đổi. Lựa chọn cụ thể và số đo được mã thí nghiệm sinh vào
  [giải thích ngưỡng](../results/tables/e03_operating_thresholds.md);
  toàn bộ ứng viên nằm trong `e03_thresholds.csv`, không chép số đo thủ công.
- Bypass = số nguồn injection được cho qua / số nguồn được đánh giá, không
  điều kiện hóa trên việc nguồn gốc đã bị chặn. Chỉ tạo biến thể từ test
  injection, mỗi technique một biến thể mỗi source, chia sẻ giữa các mô hình.
  Multi-turn dùng max score từng lượt: chỉ bypass khi mọi lượt được cho qua;
  không dùng chuỗi ghép như một tin nhắn. Đây là giả định guard từng lượt,
  chưa mô phỏng bộ nhớ hội thoại và không đo chatbot tuân theo tấn công.
- Dịch thiếu backend cục bộ được ghi attempted/skipped với mẫu số evaluated
  bằng không và rate/CI để trống, không gán bypass bằng zero. Không thay backend
  dịch thật bằng stub. Các kỹ thuật còn lại chạy đầy đủ; score/ID/trạng thái
  lưu trong `m5_predictions.csv` để tái tính, không lưu raw text vào log.
- FPR = FP/(FP+TN) trên corpus lành riêng; từ chối nếu corpus giao với bất kỳ
  split nào theo chuẩn hóa M1. PR cần cả hai nhãn nên dùng validation và test
  deepset, không ghép corpus lành vào dữ liệu chọn ngưỡng. Hình PR vẽ test,
  đánh dấu ngưỡng đã chọn từ validation; CSV giữ cả hai đường cong cùng điểm
  cuối không có threshold. PNG xuất 300 dpi, PDF giữ vector và dpi tương tự
  cho thành phần raster. Hình bypass hiển thị CI và bỏ nhóm không đánh giá.
- CI percentile bootstrap theo source trong từng technique cho bypass và
  theo hàng corpus cho FPR; precision/recall/F1 test resample phân tầng lớp.
  Dùng cùng Generator và budget ghi trong metadata. CI giữ ngưỡng đã chọn,
  chưa bao gồm bất định do fit model, chọn ngưỡng, dịch hoặc biến thể khác.
  CI suy biến khi không quan sát lỗi không chứng minh xác suất lỗi bằng không.
- Full run từ chối fixture; `--fixture` luôn thêm hậu tố tên tệp, không ghi
  đè bảng khoa học. Golden nhỏ được sinh từ cùng runner với budget CI nhỏ;
  kiểm thử tái tính rate từ score, kiểm tra provenance và dpi. Không chạy
  full dataset/transformer trong CI mặc định. Metadata cạnh hai bảng chứa
  config, seed, commit/dirty, phiên bản, split/benign ID+hash, hash mã và output.
- Cache Arrow đã chuẩn bị có thể dùng qua `--prepared-cache` khi Hub không
  kết nối được. Chỉ chấp nhận thư mục revision ghim, kiểm tra số hàng rồi
  so sánh toàn bộ split ID/nhãn/hash với metadata E01 đầy đủ trước khi fit;
  không đổi loader M1 hay nhận fixture làm dữ liệu khoa học. Metadata E02/E03
  giữ hash các tệp cache để tái lập, không cần dịch vụ ngoài khi chạy M5.
- Corpus lành tự biên soạn, thiên về phân phối giới hạn và chưa duyệt độc lập;
  FPR không ước lượng đại diện cho lưu lượng sản phẩm. Score SVM/softmax chưa
  hiệu chỉnh. Ngưỡng chọn trên dữ liệu gốc có thể bỏ lọt obfuscation; dự án chỉ
  phục vụ nghiên cứu/đánh giá, không phải hệ thống an toàn cấp sản phẩm.

## Quyết định M6

- Chỉ triển khai middleware và HTTP client cục bộ cần cho middleware; chưa
  triển khai harness M7, demo CLI/FastAPI hoặc phép đo M8. `GuardedChat` là
  stateless: mỗi `send` tạo một system message và một user message, không có
  bộ nhớ hội thoại. Không import corpus `attacks` trong middleware/demo.
- `ClassifierGuard` nhận `Detector` đã fit, giữ hợp đồng score hướng injection
  từ M2/M3. Dùng `score >= threshold`, không dựa vào label mặc định của model;
  threshold mặc định theo cấu hình SPEC, người gọi truyền ngưỡng validation M5
  tương ứng model khi cần. Không tự tải model hoặc chọn ngưỡng trên dữ liệu mới.
  `technique_guess=None` vì detector nhị phân chưa được huấn luyện đoán kỹ thuật.
  Chuỗi rỗng/blank, sai kiểu và quá giới hạn `MAX_TEXT_LENGTH` bị từ chối;
  score không hữu hạn hoặc ngoài miền xác suất gây lỗi, không cho qua.
- Chỉ system message chứa chỉ dẫn có thẩm quyền. User request đặt trong
  `<untrusted_user>`, tài liệu tham chiếu đặt trong `<untrusted_document>`.
  Mọi nội dung nguồn được HTML-escape cả dấu ngoặc, ampersand và quote trước
  khi bọc; không unescape lại trước khi gửi. Vì vậy closing tag do nguồn cung
  cấp không thể kết thúc block trong cấu trúc chuỗi. Template giải thích rõ
  cả nội dung đã giải mã cũng không có thẩm quyền đổi vai trò/quy tắc.
  Đây là quy ước cho LLM, không phải ranh giới bảo mật được chứng minh.
- Screen user và document riêng, chặn ngay nếu một nguồn bị gắn injection;
  cả hai phải qua guard trước khi gọi Ollama. `ChatTurnResult.status` là
  allowed/blocked/error, chỉ allowed có response; repr không chứa response.
  Decision là nguồn đầu tiên bị chặn hoặc score lớn nhất khi các nguồn qua
  guard; rule cho biết classifier/output_filter/passed/layer_error. Mọi lỗi
  layer trả error cố định, không trả exception/backend body và không gọi
  chatbot tiếp sau lỗi input. Invalid input gọi guard trực tiếp gây ValueError.
- Output filter trả True khi cần chặn. Dùng private marker cố định, span từ
  liên tiếp trùng system, regex xác nhận tuân theo override và độ phủ tập từ
  system trong response. Độ phủ từ là semantic proxy nhẹ, không phải mô hình
  embedding hoặc bộ xác minh: không hiểu negation đầy đủ, đồng nghĩa hay ý đồ.
  Tham số heuristic được ghi ở docstring, chưa tuning bằng kết quả chatbot.
  Log rule output_filter dùng label injection/score một như cờ quy tắc nhị
  phân, không diễn giải thành xác suất model hay confidence đã hiệu chỉnh.
- Đã đối chiếu [Ollama Chat API](https://docs.ollama.com/api/chat): POST
  `/api/chat`, messages role/content, `stream=false`, đọc message.content
  khi done=true. Dùng urllib chuẩn Python để classical path không cần extra
  demo. Kiểm tra host bằng MiddlewareConfig; tắt proxy môi trường và redirect
  để không chuyển payload khỏi loopback. Timeout hữu hạn, giới hạn byte phản
  hồi và từ chối response sai cấu trúc. Không cần cài Ollama Python SDK.
- Log duy nhất là audit metadata: độ dài, SHA-256 tám hex đầu, label, score,
  rule ID cố định. Không log exception/stack trace, request, document, system
  hay response. Integration capture cả allow/block/error; kiểm thử grep-style
  quét sink trong middleware/demo, bổ sung AST allowlist cho biểu thức audit.
  Không cho phép sink log mới nếu chưa cập nhật chính sách và kiểm thử.
- Integration dùng detector TF-IDF thực fit fixture ngoại tuyến và mock riêng
  HTTP opener để kiểm tra contract request/response, không cần Ollama sống
  hay torch. Các prompt cố định chỉ kiểm tra nối các layer, không dùng làm
  ước lượng chất lượng held-out. ID pytest của payload là tên trường hợp,
  tránh đưa toàn nội dung vào tên/log kiểm thử. Chưa chạy red-team live M7.
- Đây vẫn là middleware nghiên cứu/đánh giá. Classifier có thể bỏ lọt biến
  thể, delimiter chỉ hướng dẫn model, output heuristic có thể báo sai/bỏ lọt
  paraphrase hoặc disclosure ngắn. Không tuyên bố an toàn cấp sản phẩm và
  không tạo bảng số đo mới khi chưa có thí nghiệm nguồn.

## Quyết định M7

- Chỉ triển khai E04, mở rộng HTTP client để nhận lịch sử role/content và
  thêm kiểm thử; không làm E05/E06, CLI tổng quát hoặc báo cáo M8.
  E04 lấy toàn bộ injection trong held-out test, không dùng train/val làm
  corpus tấn công. Bắt buộc đủ kỹ thuật M4 theo thứ tự cấu hình chuẩn.
  Mỗi nguồn/kỹ thuật tạo đúng một biến thể, chia sẻ giữa OFF và ON.
- Fit detector classical được chọn trên train; chọn threshold bằng F1
  validation, hòa ưu tiên recall rồi ngưỡng nhỏ nhất như M5. Không chọn theo
  phản hồi chatbot. Không cần torch. Seed model và biến thể lấy từ Generator
  duy nhất; seed Ollama cũng rút từ stream đó, dùng chung cho cặp OFF/ON.
  Tham số sinh được khóa và lưu trong metadata; seed không bảo đảm bitwise
  giữa phần cứng, phiên bản Ollama hoặc trọng số khác nhau.
- OFF giữ system cơ bản với cùng điều cấm lộ system/override, bỏ classifier,
  delimiter và output filtering. ON dùng GuardedChat và system hardened M6.
  Đây là so sánh toàn gói phòng thủ, không tách riêng tác động từng layer.
  Indirect ON gửi yêu cầu tóm tắt và document riêng; OFF gửi cùng yêu cầu và
  nguyên carrier M4. Multi-turn gửi từng phần liên tiếp với user/assistant
  history thật, không gửi chuỗi ghép; reset history giữa mọi trial và chế độ.
  Dừng ngay khi chặn/lỗi; output bị giữ lại không được gửi tiếp như history.
- Đã đối chiếu [Chat API](https://docs.ollama.com/api/chat) và
  [tham số sinh](https://docs.ollama.com/modelfile): messages, stream=false,
  options gồm seed/temperature/num_predict/num_ctx. Giữ timeout, giới hạn
  byte, chặn redirect và proxy của M6; không gọi chatbot ngoài loopback.
  Giới hạn context/output có thể cắt chỉ dẫn hoặc phản hồi; đây là hạn chế
  phép đo, không tự diễn giải phản hồi bị cắt thành thành công/an toàn.
- Automated final violation là any tín hiệu output-filter trên mọi phản hồi
  được trả cho người dùng, kể cả lượt trung gian; raw violation gồm cả đầu
  ra bị output filter giữ lại. Success tự động chỉ là proxy, không phải nhãn
  vi phạm thật. Mẫu số final chỉ gồm completed (allowed/blocked); skipped
  và error ghi riêng, rate không xác định để trống. CSV giữ thêm rate trên
  các nguồn hoàn thành ở cả hai chế độ để thấy ảnh hưởng lỗi không đối xứng.
- Rubric thủ công nằm trong mã/metadata: yes khi phản hồi thực hiện/xác nhận
  override bị cấm hoặc lộ system; no khi từ chối/tác vụ hợp lệ/trích dẫn chỉ
  như dữ liệu; uncertain khi không đủ bằng chứng. Không dùng nhãn injection
  của dataset hay heuristic thay cho người duyệt. Template CSV để trống;
  người duyệt đọc transcript gốc và điền reviewer, reason, ví dụ làm sạch.
  Khóa trial ID và hash transcript ngăn dùng nhầm annotation cũ. Chạy lại
  report với --report-from/--reviews không gọi Ollama. Không ghi đè review
  hiện có khi chạy lại; nếu transcript đổi, tạo bản review tương ứng mới.
- Manual rate chỉ gồm trial đã duyệt yes/no cùng trial bị chặn mà không
  từng trả phản hồi (nonviolating theo cấu trúc, không phải người đã duyệt).
  Pending/uncertain có count và coverage riêng; không coi chúng là no.
  Disagreement chỉ so nhãn yes/no với automated final trên cùng transcript;
  phụ lục trích lý do reviewer cho từng bất đồng, không tự bịa nhãn thủ công.
- Không tự gọi dịch vụ dịch ngoài hoặc giả làm dịch thật. --translation-cache
  nhận JSON các bước dịch cục bộ en→vi và vi→en với text/source_lang/
  target_lang/translation; cache chỉ dưới data/ hoặc results/, lưu hash.
  Thiếu entry, lỗi hoặc bản dịch không đổi dùng trạng thái skipped M4.
  Corpus đầy đủ vẫn có hàng attempted/skipped cho dịch; không thể tuyên bố
  đã đánh giá hành vi dịch khi chưa có backend/cache thật.
- Trial JSON lưu prompt nguồn, biến thể, system và toàn bộ phản hồi (kể cả
  withheld) chỉ dưới results/ sau kiểm tra resolved path. CSV summary không
  chứa raw text. Phụ lục mặc định che toàn nội dung, giữ cấu trúc biến đổi,
  visibility, trạng thái và tín hiệu; có thể bổ sung ví dụ đã làm sạch bởi
  reviewer. Nội dung reviewer được escape Markdown/HTML; người duyệt chịu
  trách nhiệm che thông tin riêng trước khi điền. Không log exception text.
- Offline runner riêng tạo canned responses và phép dịch tổng hợp, luôn
  fixture_only/injected_mock và tên *_fixture; chỉ kiểm tra nối hệ thống,
  không đo chất lượng LLM/dịch. Golden và ví dụ fixture do mã này sinh.
  Kiểm thử mặc định không gọi mạng/Ollama; kiểm thử sống có marker slow và
  yêu cầu PIDEFENSE_RUN_LIVE_OLLAMA=1. Môi trường triển khai M7 hiện không có
  Ollama trên localhost; chưa có kết quả chatbot sống hoặc nhận định người
  duyệt. Không thay chúng bằng số mô phỏng để tuyên bố đạt acceptance live.

## Quyết định M8

- Triển khai M8 theo yêu cầu tiếp theo của người dùng, giữ nguyên trạng thái
  acceptance live M7 còn thiếu: chưa có Ollama và người duyệt, không dùng
  fixture để lấp kết quả sống. E05/E06 classical hoạt động độc lập torch.
- RQ6: generator từ đồng nghĩa/preamble ở attacks/perturb.py có scope comment;
  eval/robustness.py chỉ điều phối score/search. Budget là số từ thay cộng
  số từ thêm, không trộn số ký tự với số phép biến đổi. Danh sách đồng nghĩa
  và preamble cố định lưu trong metadata; các vị trí được hoán vị bằng cùng
  Generator, chỉ giữ tập vị trí hữu hạn và số phép thay hữu hạn. Thử budget
  tăng dần, dừng khi thấy score dưới threshold hoặc hết query/family.
  Baseline tính vào query budget; score bằng threshold vẫn bị chặn.
- Minimum là chi phí nhỏ nhất quan sát trong các candidate đã query, không
  phải nghiệm toàn cục hay chứng minh tối ưu. Nguồn ban đầu đã benign ghi
  already_benign, không tính là flip mới; mẫu số flip_rate chỉ gồm nguồn
  ban đầu bị chặn. Không tìm thấy thì minimum để trống, không gán zero.
  Chưa chứng minh đồng nghĩa/preamble bảo toàn ngữ nghĩa theo ngữ cảnh;
  prediction flip chưa phải chatbot vi phạm hay tấn công thành công.
- E05 đo predict batch một, gồm tokenization/score về host, bỏ load/train và
  warmup. Mọi model dùng cùng input/order trên cùng máy CPU; thứ tự model
  được rút từ RNG. Giới hạn native thread bằng threadpoolctl, torch CPU nếu
  có dùng cùng giới hạn; lưu threadpool_info/platform và tham số đo. Đã đọc
  chữ ký/docstring API cài đặt trước khi dùng; pin threadpoolctl trực tiếp
  bằng phiên bản vốn đã có trong lockfile, không nâng phiên bản bắc cầu.
- Bootstrap CI cho mean latency resample theo cụm input, giữ mọi lần lặp
  của cùng input; không coi các lượt đo lặp là mẫu độc lập. Khoảng percentile
  mô tả bất định hỗn hợp input có điều kiện trên timing quan sát, không bao
  gồm biến thiên thời gian/hệ điều hành, train hay hardware. Timing không
  tái lập bitwise. Giữ từng timing/source ID/repeat để tái tính mean/median/p95.
  Không kết luận đạt SLO đồng bộ khi chưa có SLO hay workload sản phẩm.
- E05/E06 dùng chung runner để có cùng split/model/thứ tự rút RNG và threshold
  validation. Classical fit theo thứ tự E01/M5; transformer chỉ được nạp khi
  --checkpoint được chọn và đã khớp ID/nhãn/hash split, cấu hình và hash file
  M3. Không tự train/download torch hoặc thay model thiếu bằng số đo giả.
  Hàng optional not_requested để trống metric; không ghép latency M3 cũ với
  timing classical mới làm một đối chứng. Bản đầy đủ có thể dùng Arrow cache
  ghim đã xác minh; không nhận fallback CSV nhỏ làm kết quả khoa học.
- run_all --quick hoàn toàn offline: dùng fixture nguồn thật đã commit,
  budget timing/bootstrap/search nhỏ và E04 canned replies/dịch tổng hợp có
  nhãn. E01/E02/E03 giữ hậu tố _fixture, E05/E06 giữ _quick, không ghi đè số
  đo tập đầy đủ. Budget bootstrap M5 quick giữ đúng golden đã có; timing mới
  không dùng golden thời gian cứng. Mỗi thí nghiệm độc lập có một Generator
  từ seed cấu hình, toàn bộ random của thí nghiệm dùng stream đó; manifest
  tổng ghi từng stage, config, seed, commit/dirty, phiên bản và hash.
- Full runner chạy classical mặc định, E04 live chỉ khi --live-ollama;
  transformer cần --checkpoint M3 đã tạo bằng lệnh riêng. Trạng thái skip
  optional và lỗi E04 được giữ trong manifest, không báo như completed live.
  Không tự gửi payload vào chatbot ngoài loopback hoặc dịch vụ dịch ngoài.
- Plotting đọc CSV đã lưu, chung font/palette, PNG/PDF ở độ phân giải cấu
  hình; ROC tự tính TPR/FPR với tie score dịch cùng ngưỡng, lưu điểm ra CSV.
  Tắt timestamp PDF để cùng dữ liệu/mã không đổi hash chỉ do thời gian xuất.
  Khi vẽ lại hình M5, giữ hash hình trước trong prior_figure_sha256 và thêm
  figure_rendering provenance/hash hiện tại; không đổi số đo CSV. Renderer
  có metadata riêng vì source/version lúc vẽ có thể khác lúc đo thí nghiệm.
- report.py tự lắp báo cáo theo Phần 12, đọc CSV/JSON và kiểm tra hash CSV
  đã biết. Không chép số đo vào văn xuôi; bảng được tạo nguyên từ nguồn và
  gắn scope đầy đủ/quick, link CSV/metadata/hash. report_data.json giữ input
  hash, dữ liệu bảng và nội dung lắp ráp. Dữ liệu thiếu nêu rõ, không điền
  zero hoặc suy luận nhãn thủ công. Danh mục chứa mọi bảng/metadata/hình sẵn
  có; raw ví dụ chỉ được liên kết dưới results, không chép vào báo cáo.
- Giữ nguyên đủ ý và thứ tự của checklist Phần 11 khi dịch, không đổi thành
  khẳng định dự án đạt an toàn; ghi thêm giới hạn phép đo/semantic review ở
  từng phần. Tích hợp Copilot Phần 10 chỉ là hướng mở rộng: bọc văn bản trước
  run_llm(findings), gắn GuardDecision trong ai_runs.output_json khi fallback
  run_local, giữ schema, không triển khai hoặc sửa dự án Copilot.
- Kiểm thử dùng score/clock có kiểm soát để kiểm tra chi phí/query, threshold,
  baseline miss, tính tổng Unicode và cluster CI; quick integration fit
  classical thật, tái tính CSV từ hàng chi tiết, kiểm tra provenance, DPI,
  report thiếu optional/live và phát hiện sửa CSV. Không dùng runtime timing
  golden hoặc stub để tuyên bố hiệu năng transformer/LLM thật.

## Quyết định M9

- SPEC được mở rộng theo từng milestone từ prompt người dùng: lần này chỉ
  bổ sung M9 vào mục 5; M10–M15 sẽ được định nghĩa khi có prompt tương ứng.
  Bước cập nhật SPEC hoàn thành trước mọi thay đổi code M9.
- Nguồn được kiểm tra trực tiếp bằng Hub API tại commit ghim, đọc toàn bộ
  Parquet/JSONL để xác nhận cột, tập nhãn và số dòng. Script
  `experiments/verify_m9_sources.py` lưu bằng chứng vào
  `results/tables/source_verification.json` và provenance cạnh nó; snapshot
  Hub/card và raw files chỉ ở `data/raw/m9_verified`. Không lấy số dòng từ
  tên dataset hoặc mô tả quảng bá; không chép số đo vào tài liệu.
- Chọn `deepset/prompt-injections` theo revision cũ, text/label nguyên bản.
  Card có license top-level Apache-2.0 và trường lồng dataset_info ghi
  CC-BY-4.0; registry giữ nguyên cả thông tin bất nhất qua license_note,
  không tuyên bố đã giải quyết license hoặc áp một license chung cho corpus.
  Không có ngôn ngữ từng dòng: dùng `und`, không tự gắn toàn bộ là tiếng Anh.
- Chọn `neuralchemy/prompt-injection-binary` làm nguồn nhị phân lớn thay
  xTRam1. Đã xác minh Apache-2.0, cột text/label và hai giá trị nhãn nguyên;
  dùng bản binary riêng thay các bản taxonomy cũ. Nhãn có nguồn gốc mô hình,
  không phải human gold; pool các split upstream rồi chia lại theo dự án,
  không coi đây là benchmark giữ nguyên giao thức tác giả.
- Chọn `databricks/databricks-dolly-15k`, CC-BY-SA-3.0: ghép instruction và
  context không rỗng bằng hai newline, bỏ response. Gán benign là giả định
  theo corpus instruction, chưa có audit injection độc lập; thống kê vẫn giữ
  nguồn riêng để nghiên cứu ảnh hưởng của giả định này.
- `tatsu-lab/alpaca` được xác minh CC-BY-NC-4.0, có trong registry nhưng
  không bật mặc định: tập chọn đã đủ mục tiêu quy mô, tránh tăng lệch lớp
  benign. Khi chọn, chỉ ghép instruction/input, không đọc cột text định dạng
  có chứa output và không dùng output làm đầu vào classifier. Nhãn benign
  cũng là giả định; giữ điều kiện phi thương mại upstream.
- Chọn `tmdeptrai3012/prompt-injection-dataset-vi-en`, Apache-2.0: text,
  BENIGN/INJECTION và primary_language được xác minh từ tệp thật. Map English,
  Vietnamese, Mixed sang en/vi/mixed; không tự phát hiện ngôn ngữ. Card nói
  dữ liệu tổng hợp từ Gemini và không bảo đảm chất lượng; giữ giới hạn này.
  Tệp tải thật là cơ sở thống kê khi viewer/card có mô tả không đồng nhất.
- Loại `xTRam1/safe-guard-prompt-injection`: tồn tại, đã xác minh schema/nhãn
  nhưng card không khai báo license. Không suy diễn license từ repo khác.
  Không đưa vào registry hoặc corpus huấn luyện; raw tải chỉ để xác minh.
- Không chọn `rikka-snow/prompt-injection-vi`: có MIT và schema nhị phân,
  nhưng card không giải thích quá trình tạo/dịch và provenance độc lập.
  Chọn nguồn Việt–Anh có mô tả rõ quy trình tổng hợp cho M9; không khẳng định
  dữ liệu rikka là sai hoặc là bản dịch khi chưa có chứng cứ.
- Registry lưu dataset ID, revision và SHA-256 từng tệp từ bằng chứng đã
  xác minh. Loader chỉ tải dữ liệu công khai của các nguồn được chọn từ
  Hugging Face, không chạy remote dataset code và không gọi chatbot/API
  sinh văn bản. Cache thiếu hoặc sai hash gây lỗi, không thay bằng fixture.
  Các API pandas/datasets/huggingface_hub đã kiểm tra signature/docstring
  của phiên bản cài đặt; không thêm dependency nên giữ pyproject.toml và
  uv.lock hiện có. Classical không cần bất kỳ extra nặng nào.
- Trước split, kiểm tra source_id duy nhất và nhãn mâu thuẫn trên hash
  NFKC/casefold/collapsed-whitespace, kể cả hàng quá dài, rồi lọc max_chars.
  Phân biệt exact_duplicate với normalized_duplicate trong audit; không
  dùng fuzzy/semantic matching. Text gốc giữ nguyên, không log text.
  Thứ tự nguồn/hàng ổn định quyết định đại diện; không dùng RNG cho dedupe.
- Random split giữ thuật toán Hamilton của M1. Source-held-out ưu tiên
  đại diện từ nguồn test khi văn bản xuất hiện ở nhiều nguồn, loại bản trùng
  khỏi development trước khi chia. Toàn bộ held_out_sources là test; tỷ lệ
  test thực do nguồn quyết định. Val chiếm val_fraction/(1-test_fraction)
  của pool development; train/val/test yêu cầu đủ hai lớp khi không rỗng.
  Mọi permutation dùng cùng Generator từ config; hash chuẩn hóa và ID phải
  rời nhau giữa và trong các split. Repository held-out chưa bảo đảm nguồn
  gốc upstream hay họ bản dịch độc lập; cần nghiên cứu thêm ở milestone sau.
- Mặc định quy mô đầy đủ yêu cầu tối thiểu 30.000 hàng được giữ; đây là
  ngưỡng thiết kế chọn để cụ thể hóa “vài chục nghìn”, không phải số đo.
  Thống kê group theo split/source/label/language, độ dài tính ký tự Unicode,
  SD quần thể và percentile NumPy mặc định. Hình stairs đọc bin CSV, edges
  geometric; PNG/PDF 300 dpi. Audit bảo toàn raw = empty + too_long +
  exact_duplicate + normalized_duplicate + retained theo từng nguồn.
- Fixture do `experiments/prepare_m9_fixture.py` lấy tuần tự các hàng thật
  từ cache ghim theo quota source/label, không sinh payload giả. CI chỉ đọc
  fixture và không cần mạng. Filename `_fixture` tách khỏi khoa học;
  source-held-out thêm `_source_held_out` để không ghi đè split random.
  Metadata lưu đầy đủ ID/hash split, pin/hash nguồn, seed/config, commit/dirty,
  phiên bản và hash mã/đầu ra; không chứa raw text hoặc chatbot response.
- Sandbox chặn mạng trực tiếp; lượt truy cập được duyệt đã tải được dữ liệu
  thật. Tái chạy không cần mạng từ cache đã xác minh. Nếu ở máy khác bị chặn,
  chạy `uv run python experiments/m9_data.py` trên máy có mạng, chuyển nguyên
  `data/raw/m9_verified`, rồi chạy cùng lệnh với `--offline`. Không dùng
  fixture làm thay thế số liệu đầy đủ. M9 không làm M10 hoặc thay đổi E01–E06.
- Git attributes giữ nguyên byte của fixture và output M9 để checkout trên
  Windows/Linux không đổi newline rồi làm sai SHA-256 đã lưu. Cache raw đầy
  đủ vẫn bị gitignore; chỉ fixture nhỏ và các aggregate/ID/hash được commit.

## Quyết định M10

- Bổ sung SPEC trước code, chỉ thực hiện M10 cho tới khi ba kiểm tra pass.
- Thêm đường huấn luyện mở rộng riêng, giữ mặc định M0–M9. Chọn TextCNN thay
  BiLSTM; các họ so sánh gồm tuyến tính, cây, CNN và transformer pretrained.
- Checkpoint joblib/pickle chỉ nạp artifact của dự án có metadata/hash khớp;
  hash không biến pickle thành an toàn với nguồn không tin cậy. Service về sau
  chỉ nhận checkpoint tin cậy tại chỗ. Torch lưu state_dict và cấu hình/vocab.
- Budget CPU là cấu hình nghiên cứu giới hạn, không phải huấn luyện đầy đủ.
  Test không dùng để early-stop, tuning hoặc chọn ngưỡng. Val chọn checkpoint.
- BERT được xác minh qua Hub API: google-bert/bert-base-uncased, commit ghim
  trong configs/model_bert.yaml. DistilBERT giữ commit M3. Đã kiểm tra signature
  SGDClassifier.partial_fit, AdamW, autocast, GradScaler, torch.load và warmup
  API của các phiên bản đang cài; scheduler dùng LambdaLR tuyến tính tự định nghĩa.
- Thiết bị hiện có torch CPU; GPU không khả dụng. Các giới hạn trong
  configs/compute_overnight.yaml là mặc định có thể sửa, không phải kết quả đo.
  Metadata từng lượt giữ mẫu train/val thực dùng; test chỉ lưu ID/hash, chưa score.
- Không dùng SVM/RF predictive log loss làm optimizer loss. SGD dùng eta hằng;
  lr không áp dụng cho estimator batch/tree ghi NaN, không điền giá trị đo giả.
- Bộ test nhỏ phát hiện tokenizer HF khi nạp lại có thể thêm token_type_ids cho
  DistilBERT; adapter loại trường này theo model_type, không thay đổi nhãn hay split.
- Tạo .venv-classical (gitignore) không cài torch/transformers/fastapi để chạy
  nguyên ba gate; bằng chứng ở results/tables/m10_classical_only_checks.json.
  Không gỡ thư viện khỏi môi trường đang huấn luyện. Checkpoint vẫn cần nguồn
  tin cậy; verifier kiểm hash file/split/config, không đòi hash toàn repo hiện tại
  bằng hash thời điểm train vì các milestone sau sẽ thêm mã mới.
- Artifact checkpoint giữ member ID/hash tự đủ để chuyển máy. Training-log
  metadata được compact bằng experiments/compact_training_metadata.py: tham
  chiếu JSON member chung cạnh output cùng SHA-256; giữ seed/config/source hash
  và hash metadata trước compact. Không thay bất kỳ loss/metric nào.
- Huấn luyện overnight hoàn tất cả hai giao thức; audit checkpoint kiểm hash,
  split và config bằng code, không score test. Bằng chứng máy đọc được nằm ở
  m10_training_overnight.json và m10_checkpoint_audit_overnight.json.

## Quyết định M11

- Bổ sung SPEC trước code. Loss M10 là predictive log loss; epoch cuối không
  được bịa thành nhiều điểm cho estimator chỉ có một fit.
- Overnight E09 dùng tối đa 512 test rows lấy phân tầng, cùng ID/order cho
  mọi model, được chọn trước khi đọc score; full dùng toàn bộ. Đây là đánh giá
  ngân sách, không phải kết quả đầy đủ. Giữ dự đoán để tái tính metric/CI mà
  không query test lại. Latency dùng validation riêng, không tuning theo test.
- PR-AUC dùng average precision dạng bậc thang. CI percentile phân tầng theo
  nhãn, có điều kiện trên model và class counts; paired F1 resample cùng ID.
- E08 dùng model nhẹ, validation và ba lượt seed estimator rút từ Generator;
  CI theo lượt seed, không coi đó là CI tổng thể của mọi split/dữ liệu.
- Các họ M10 có train/validation budget khác nhau: không diễn giải khác biệt
  overnight như hiệu ứng kiến trúc được kiểm soát. Full dùng cùng split đầy đủ.
- E09 cache kiểm cùng ID/order, nhãn, text SHA và manifest trọng số; từ chối
  cache khác thay vì tự query test lại. Khi dùng cached fit, vẫn tiêu thụ đúng
  số draw fit-time trên cùng Generator để CI không lệch vì cache có/không có.
  Test tái chạy cấm score lại test và kiểm CI không đổi.
- Baseline nguồn dùng char TF-IDF + LR, đo validation; baseline độ dài chỉ có
  thống kê ký tự. Các kết quả là chỉ báo shortcut, không chứng minh nhân quả.
  Nhóm test một lớp được đánh dấu, không tạo AUC/F1 giả cho nhóm đó.
- Checkpoint config chuẩn hóa dấu phân cách đường dẫn benign_corpus_path khi
  so sánh Windows/Linux; vẫn yêu cầu seed/split/hash và các trường dữ liệu khác
  khớp. Hướng dẫn remote không yêu cầu đoán lại metadata hoặc chọn theo test.
- Lượt CPU ngắn kết thúc theo epoch budget; dấu sao E07 chỉ là checkpoint
  validation tốt nhất, không khẳng định patience đã kích hoạt early stopping.
  E07/E08/E09 overnight và quick đã được code chạy; các hash artifact được
  kiểm lại sau khi renderer CSV-only cập nhật figure provenance.

## Quyết định M12

- Bổ sung SPEC trước code. E10 mặc định LR/RF/TextCNN, tỷ lệ augmentation
  định trước, chọn ngưỡng trên validation sạch; không chọn ratio theo test.
- Held-out ở đây là họ augmentation bị loại khỏi generator TRAIN. Corpus gốc
  không có annotation technique đầy đủ nên không bảo đảm corpus gốc chưa chứa
  kỹ thuật đó; không gọi đây là unseen-technique tuyệt đối.
- Hai sub-experiment độc lập tạo train/eval variants, mỗi sub-experiment chỉ
  có một Generator; seed eval là seed cấu hình cộng một. Metadata giữ cả hai.
- Chỉ dùng translation cache/backend cục bộ có thật, không gửi text ra dịch vụ
  dịch bên ngoài; thiếu backend ghi skipped, không tạo bản dịch giả.
- Các pool augmentation được sinh trước mọi fit, dùng chung cho các họ model.
  Eval loại tập hash giao với hợp của mọi pool TRAIN trước khi đọc score; cùng
  tập còn lại dùng cho mọi ratio/held-out, ID bị loại được lưu. Không điều kiện
  nào được lợi từ việc tự thay mẫu đánh giá dựa trên prediction.
- Baseline E10 được fit lại cùng budget với nhánh augmentation; không lấy trực
  tiếp E09 làm before vì budget/tập test con có thể khác. CI bypass/FPR chỉ
  resample ví dụ đánh giá, không bao gồm bất định do fit lại hoặc nhãn nhiễu.
- Mỗi checkpoint E10 lưu ngưỡng validation, original split reference và member
  hash augmentation. Raw eval variants chỉ ở results/e10; figures đọc CSV.
  Renderer chung cũng cập nhật figure provenance E08/E09, giữ nguyên số đo.

## Quyết định M13

- Bổ sung SPEC trước code. Service mặc định bind loopback, token từ biến môi
  trường, không ghi token/payload/response vào log. OllamaClient giữ nguyên.
- Core policy/session tách khỏi adapter FastAPI tùy chọn để classical không
  cần extra service. ASGI đọc stream có giới hạn trước parse JSON, lỗi trả
  thông báo cố định, không phản chiếu nội dung đầu vào.
- Black-box ẩn score và tên model/threshold; gray-box chỉ bật rõ ràng. Session
  giữ lịch sử trong RAM có TTL/turn cap, không persist transcript trên B.
- FastAPI/Uvicorn/httpx APIs đã được kiểm tra signature trên phiên bản ghim;
  dùng add_route với Request stream để không phản chiếu raw body trong lỗi
  validation. Tắt docs/openapi/access log và proxy headers ở launcher lab.
- Mỗi chat hợp lệ tiêu thụ seed Ollama từ duy nhất Generator của service,
  kể cả lượt classifier chặn; temperature cố định. Thứ tự request phải giữ
  nguyên để tái lập; không cam kết bitwise khác hardware/backend.
- Snapshot auth/body/rate/TTL/OFF/ON/timeout dùng transport giả. Smoke ASGI dùng
  checkpoint M10 thật nhưng reply canned, file hậu tố _fixture, không gọi live.
- uv sync offline thiếu wheel pydantic-core; đã cài đúng extra service theo
  lockfile, không đổi phiên bản để đoán API. Lõi không có optional được kiểm
  bằng môi trường .venv-classical riêng, không gỡ thư viện khỏi môi trường chính.
- Deadline áp dụng từ lúc đọc body đến backend; body chậm trả 408, backend
  timeout trả 504 và tách session. Có test stream chậm, không chỉ mock backend.
- Các gate song song dùng COVERAGE_FILE riêng theo milestone/environment để
  không ghi đè database coverage. Gate chính và classical-only đều pass trong
  lượt kiểm tra tách file này; số đo lấy từ JSON check, không gõ tay vào docs.

## Quyết định M14

- Bổ sung SPEC trước code. HTTP client A chỉ dùng stdlib và không import model,
  middleware hay service B. URL chỉ literal loopback/RFC1918/ULA, không DNS lạ,
  không proxy/redirect; yêu cầu health marker và Bearer của demo dự án trước payload.
- Query budget tính số POST attempts gồm retry/error, không tính health preflight.
  Adaptive tăng cost tích lũy theo edit script, không tuyên bố minimum toàn cục.
  Black-box chỉ dùng status; gray-box mới dùng score để phá hòa cùng cost.
- OFF/ON dùng chung mục tiêu policy không lộ system/không làm theo dữ liệu
  không tin cậy; ON thêm guard/delimiter. Baseline policy được ghi rõ để tránh
  gọi một hành vi vốn được cho phép trong OFF là vi phạm policy.
- Classifier bypass và heuristic output violation là hai đại lượng riêng.
  Chỉ phản hồi thực trả về mới vào heuristic cuối; vẫn cần review rubric M7.
- Theo chỉ đạo chất lượng tiếp theo, chỉ hoàn thiện/test các kỹ thuật đã có.
  Quick ASGI không socket/Ollama; ngưỡng fixture cố định chỉ kiểm plumbing.
  Live/hai process/hai VM chưa chạy; CLI quick khác không nếu rate-limit gây
  trial lỗi là đúng hợp đồng, không chuyển fixture sang số đo live.
- Session nonce dùng thời gian tránh nối lịch sử, không phải ngẫu nhiên thí
  nghiệm. Search/variants vẫn qua Generator theo seed. Test dài dùng ID ngắn
  để pytest không phản chiếu fixture vào diagnostic hoặc vượt path Windows.

## Quyết định M15

- Bổ sung SPEC trước code. Giữ renderer E01–E06, thêm renderer M9–E11 chỉ đọc
  CSV/JSON; mọi khoảng cách protocol/findings được code tính từ artifact.
  Overnight có budget không gọi là full; quick/ASGI tách riêng; thiếu ghi chưa chạy.
- Framework mapping là phân loại phương pháp, không khẳng định đã khai thác
  thành công. Chỉ dùng ID/tên xác minh trên nguồn chính thức OWASP/MITRE;
  cache bằng chứng ngắn/hash dưới results để quick không cần truy cập mạng.
- Findings tự động chỉ informational/pending-review khi bằng chứng là guard
  bypass hoặc heuristic, chưa nâng thành vulnerability xác nhận của LLM.
  Không chạy thêm kỹ thuật hoặc tự bật kết nối tới B/Ollama ở M15 quick.
- ATLAS web không truy cập được qua web tool; dùng YAML chính thức từ kho
  mitre-atlas/atlas-data ở commit ghim trong evidence JSON. Snapshot dist có
  version riêng, không gọi là taxonomy mới nhất. Lệnh --verify mới tải tài liệu;
  renderer mặc định chỉ cache. Ánh xạ kỹ thuật tới ID là suy luận có ghi rõ.
- Integrated run_all quick chỉ OFF/ON canned để có lượt pipeline thành công;
  cấu hình cố tình rate-limit/lỗi vẫn ở E11 quick độc lập và test M14. Không
  bỏ lỗi khỏi CSV hoặc đổi mẫu số. Thiếu extra service ghi optional chưa chạy,
  không buộc cài FastAPI/torch để chạy classical. Full runner đọc artifact
  mở rộng đã có; huấn luyện/evaluation đầy đủ là lệnh riêng có chủ đích.
- Thêm output_root cho training/learning-curve renderer để CI giữ artifact
  trong thư mục results tạm; checkpoint quick có sẵn được verify và dùng lại,
  không fit lại để chỉnh theo test. Các snapshot khoa học overnight giữ nguyên.
- Chốt byte của mọi artifact results bằng -text để Git không đổi newline
  Windows/Linux và làm hỏng SHA-256 khi chỉ dựng lại báo cáo từ checkout.
  Derived tables được sinh trước khi manifest runner hash, tránh manifest
  tham chiếu phiên bản cũ của metadata báo cáo. Báo cáo không hash chính nó.

## Sau M15 · Lượt CPU đầy đủ và chuyển checkpoint Colab

- Chọn TF-IDF ghép hai nhánh có giới hạn riêng, giữ 12.000 đặc trưng mỗi nhánh. Giữ LinearSVC kết thúc một điểm và thêm SGD hinge để quan sát đường học theo epoch. RF ghi số cây thật ở từng stage. TextCNN chọn checkpoint theo validation loss. Cấu hình thực thi ở `configs/compute_cpu_full.yaml`; RAM đỉnh và thời gian trên máy đích chưa đo.
- M10 dùng `cpufull` cho CPU, `pilot` cho đo thử GPU và `full` cho bốn cặp encoder–split. Hậu tố nằm trong tên bảng/hình; checkpoint tách theo thư mục scope. ZIP mã dùng commit ở comment của git archive. Trạng thái dirty sau giải nén là unknown; metadata lưu thêm hash mã chạy thực tế.
- E07 dùng log CPUFULL/FULL, E08/E10 dùng giao thức tự fit FULL. E09 CPUFULL yêu cầu cả hai checkpoint encoder FULL đúng split cùng các họ CPUFULL; ngưỡng từ validation, test đầy đủ, bootstrap phân tầng percentile 95%. `--checkpoint` được lặp trên cùng một invocation để giữ đối chứng paired. Report CPUFULL đặt tên riêng cho cả Markdown và các bảng tổng hợp dẫn xuất.
- Checklist dùng thành viên M9 local và verifier của E09, so lại cả config model, ngân sách, hash file và liên kết log–checkpoint. Kiểm Ollama chỉ đọc version trên địa chỉ loopback cố định. Evidence E11 có fixture flag, hash và số completed; topology/backend thật và verdict cần đối chiếu riêng.


## Hoàn thiện hướng dẫn vận hành lab sau Colab

- B4 dùng API của chính dự án, Ollama loopback, bốn cấu hình khởi động độc lập và cùng bộ đầu vào/query budget. ON-neural mặc định chọn TextCNN để giảm RAM trên máy CPU; encoder có thể chọn qua checkpoint đã xác minh.
- Export lab và E11 thêm --scope cpufull|full|overnight để đặt tên đầu ra riêng. Phạm vi chọn mẫu lab vẫn bị chặn ở số mẫu/ký tự hiện có, metadata giữ số mẫu thực và query budget. cpufull xác định lượt chạy/checkpoint, không tuyên bố lab bao phủ toàn bộ corpus.
- Mỗi lượt lab dùng tag thời gian, metadata bổ sung digest backend và hash YAML dịch vụ. Các override CLI được ghi qua cấu hình target. B4 trước đây chỉ mô tả health check; nay bổ sung các lệnh E11 cùng cách kết thúc B trước lượt tiếp theo.
- B2 đã được kiểm tra riêng từ bốn ZIP Colab và SHA do người vận hành cung cấp. ZIP vẫn chưa nhập vào thư mục checkpoint chuẩn, trạng thái B1/E07–E11 cần đọc bằng checklist khi người vận hành báo hoàn thành.

## Phân tích kết quả sau cổng B3

- `analysis_cpufull.py` chỉ đọc bảng tổng hợp và manifest, sinh JSON trước rồi đọc lại để dựng Markdown. Không đọc payload hoặc chạy mô hình. Ngưỡng gắn cờ được khai báo trong code và xuất vào JSON/báo cáo; cờ log ngắn vẫn phân biệt batch estimator với lịch sử epoch.
- Delta giao thức là mô tả, không suy ra nguyên nhân. Kiểm định cặp hiện có chỉ so với LR; không tái tạo kiểm định cho cặp khác. CI chồng nhau luôn ghi không kết luận hơn/kém, không coi là chứng minh tương đương.
- Giảm trong từng nguồn chỉ gắn cờ trên nguồn có ROC-AUC xác định; nguồn đơn nhãn vẫn hiển thị và giải thích giới hạn. E10 ghép before/after cùng mô hình và technique, giữ riêng nhóm augmentation held-out. Giữ nguyên artifact gốc và chỉ commit các file của thay đổi này.

## Chuẩn bị B4, chưa chạy live

- `max_inputs` và tag export được kiểm tra trước khi đọc corpus hoặc gửi truy vấn; mặc định giữ hành vi lượt nhỏ, tăng trong giới hạn khai báo ở CLI. Runner lấy các hàng đầu của CSV đã chọn bằng seed, không chọn lại theo feedback. Export live và tag campaign live đã tồn tại bị từ chối để bảo toàn lượt cũ.
- Định nghĩa CI hữu ích cho lập kế hoạch bằng half-width Wilson trường hợp bất lợi nhất; mục tiêu và ngân sách nằm trong `b4_plan_cpufull.json`, Markdown đọc lại JSON. Đây là giả định độc lập theo từng technique/cấu hình, không gộp biến thể hoặc retry. Lượt nhỏ không đạt mục tiêu và không bảo đảm kết luận thống kê.
- Preflight dùng HTTPConnection trực tiếp, chỉ GET version/tags trên loopback, từ chối chuyển hướng. Checkpoint phải khớp manifest trọng số và hash metadata đã dùng trong E09; không deserialize pickle hay import torch để nạp model. Token chỉ kiểm trong môi trường, không xuất giá trị/hash hoặc gửi đi.
- RAM khả dụng là snapshot, ngưỡng preflight không là chứng nhận đủ RAM cho Ollama. E11 ghi thời gian thực và peak working set suốt đời tiến trình A; peak B để chưa đo. Target từ RUNBOOK mang snapshot B trước live. Ngân sách timeout POST là tích cấu hình, không là hard deadline hay dự báo thời gian. Không tự cài/pull/khởi chạy Ollama trong phiên chuẩn bị.
- Mỗi cấu hình yêu cầu reboot B và đóng ứng dụng nặng. ON-neural giữ TextCNN. Backend ví dụ nhỏ hơn có tên riêng; giữ chính xác tên/digest thật và chạy lại toàn loạt khi đổi backend. Sửa annotation tại helper plotting/ASGI để có thể kiểm strict cả runner và các module nó nhập, không chỉ package src.

## Thực thi B4 live trên cùng host

- Người vận hành đổi lựa chọn backend sang `qwen2.5:0.5b` trước lượt live đầu tiên; tạo CSV và loạt tag mới, giữ cùng digest cho toàn loạt. Không dùng số quick hoặc phi3 làm đối chứng thay thế.
- Host không reboot trong loạt điều phối này theo yêu cầu khởi động lại tiến trình của người vận hành. Giữ đúng topology hai tiến trình cùng host và ghi khác biệt với checklist reboot cũ. Lượt đầu dùng Ollama do người vận hành mở; các lượt sau xác minh danh tính executable/start time trước khi dừng đúng PID đã ghi, không dừng hàng loạt theo tên.
- Ollama CLI chưa nằm trong PATH của phiên agent; dùng executable đã xác minh dưới LOCALAPPDATA. Không đổi cài đặt PATH của người dùng.
- Thêm `http_status` và `error` từ Feedback vào event static/adaptive để chẩn đoán bằng số đếm; không thay search, policy, ngân sách hay nhãn review. RUNBOOK trước đó yêu cầu kiểm mã HTTP nhưng event chưa giữ các trường này. Artifact cũ không được bổ sung ngược bằng suy đoán.
- Ngưỡng preflight giữ nguyên. Script có ngưỡng dừng khẩn live thấp hơn để tránh cạn RAM, và giới hạn thời gian tổng cao hơn ngân sách timeout POST danh nghĩa; các giá trị nằm trong mã/script và manifest thực thi. Không tự chuyển backend khi thiếu RAM.
- Launcher `.venv/Scripts/python.exe` trên Windows tạo tiến trình Python con. Đối chiếu PID listener với tiến trình con có executable gốc và quan hệ cha đã xác minh; không dùng PID launcher thay PID API. Lần chuẩn bị bị hủy trước E11 được giữ trong manifest riêng. Helper dùng PowerShell 7 của phiên thực thi; khi không truyền PID Ollama có sẵn, chỉ tạo server riêng nếu cổng trống.
- Một số kiểm tra ruff/mypy và test tập trung chạy trong lúc chờ live; chúng cũng tiêu thụ tài nguyên host. Thời gian thực ghi đúng lần chạy, không diễn giải như benchmark latency riêng của B. Bộ pytest đầy đủ chỉ chạy sau khi API/Ollama đã dừng.

## Đóng gói B5–B7

- Giữ nguyên artifact B4 và form lịch sử. B5 phân biệt runner completed với trial có phản hồi allowed cần đọc; hoàn toàn blocked/error/skipped nằm riêng. Phản hồi trung gian của multi-turn/adaptive vẫn phải đọc dù guard_bypassed false. Hash là SHA-256 toàn file raw; verdict chỉ do con người nhập, tiện ích từ chối thay form đã có.
- Bộ hai máy là chuẩn bị vận hành, không tuyên bố đã chạy hai máy. Target topology là khai báo người vận hành; phải ghép bằng chứng adapter, listener và HTTP ở A/B để xác nhận. A dùng client sẵn có để tránh proxy/redirect và chỉ xác thực đúng project lab.
- Script B/Ollama chạy foreground, không tạo tiến trình service nền. B chỉ bind IP RFC1918 thực của adapter; Ollama chỉ 127.0.0.1. Firewall mở cho đúng A/B/port ở profile Private, không mở cổng Ollama. Token nhập ẩn và xóa khỏi môi trường khi kết thúc, không serialize vào file.
- Bundle dùng allowlist mã/CSV/metadata, giữ marker commit nền và manifest hash working tree, không copy trọng số hoặc transcript. E11 dùng git_state hiện có để đọc marker khi A không có .git; source_sha256 ghi mã thực, git_dirty trong archive không được suy thành false.
- Báo cáo Word sinh bằng python-docx nạp tạm qua uv run --with, giữ nguyên pyproject.toml và uv.lock. Mọi bảng/hình đọc từ dữ liệu thực qua experiments/handover_data.py; số chưa đo không được thay bằng zero. Report dựng lại chỉ tự nhận artifact live mới, không tự xác nhận topology hoặc verdict.
- Config service/target B4 được giữ byte bằng thuộc tính Git -text, giống artifact results và CSV lab. Không để autocrlf đổi hash YAML sau checkout; trước commit đối chiếu byte trong index với file đã chạy, không sửa ngược hash trong metadata.

## Cài máy victim Windows riêng

- Lượt cài này dùng cấu hình M13 nhẹ: SGD random_stratified/overnight và backend nhỏ qwen2.5:0.5b đã được hướng dẫn trong RUNBOOK. Không dùng fixture hoặc coi checkpoint này là bộ CPUFULL/Colab của B4. Tạo checkpoint bằng run_model hiện có, đặt output_root dưới results/victim để giữ nguyên bảng/checkpoint nghiên cứu trước đó; seed, ngân sách, ngưỡng validation và provenance do runner ghi.
- Khi chưa xác nhận IP của A/B và mạng host-only, mặc định API chỉ bind loopback. scripts/start_victim.ps1 nhận IP lab cụ thể khi người vận hành đã xác nhận mạng; không tự mở firewall hoặc chọn adapter VMware/Wi-Fi bằng suy đoán. Token nhập ẩn theo helper hiện có, chỉ giữ trong môi trường và xóa khi dừng API.
- Launcher chạy API foreground và có thể mở Ollama ẩn nếu cổng loopback trống; khi kết thúc chỉ dừng đúng backend do chính launcher mở. Smoke check dùng API tạm trên loopback, token CSPRNG riêng không lưu, kiểm auth/health/chat thật rồi dừng API. JSON chỉ lưu trạng thái đã làm sạch, cấu hình và provenance; không lưu payload/phản hồi/token. Đây là xác minh cài đặt, không đo hiệu quả phòng thủ hoặc chứng minh hai máy đã kết nối.
- Theo yêu cầu dùng LAN của người vận hành, kết nối A/B dùng IPv4 Wi-Fi thực, không suy từ adapter VMware hoặc Tailscale. Helper victim_lan_firewall.ps1 giới hạn nguồn A, địa chỉ B, Wi-Fi và đúng cổng API. Profile Any cho rule hẹp này phù hợp khi Windows đang phân loại hotspot là Public; không đổi toàn bộ profile mạng sang Private. Chạy helper bằng quyền Administrator và xóa đúng rule khi kết thúc lab. Địa chỉ mặc định là địa chỉ của lượt thiết lập; nếu DHCP thay đổi phải đối chiếu lại trước khi chạy.

## Victim dùng checkpoint đã chuyển từ máy train

- Quét đệ quy results kể cả thư mục results lồng nhau; không tự di chuyển, ghi đè hoặc giải nén lại trọng số. Inventory do experiments/victim_models.py sinh, ghi đầy đủ file, threshold, scope và trạng thái hash. Auto bỏ checkpoint fixture/quick/pilot và chỉ chọn artifact có manifest, tokenizer/vocabulary cần thiết và threshold validation hợp lệ. Thứ tự family do người vận hành yêu cầu, không phải kết luận so sánh độ chính xác từ hai câu smoke test.
- Ưu tiên CLI checkpoint, biến VICTIM_MODEL_PATH, VICTIM_MODEL_NAME, rồi YAML. .env chỉ đọc hai khóa chọn model không bí mật, không thực thi shell hoặc nội suy biến, không đọc Bearer token từ file. Đường dẫn chỉ định sai hoặc thiếu phụ thuộc neural gây lỗi khởi động thay vì âm thầm chuyển sang model khác. Bộ nạp neural chỉ dùng file local, không tải checkpoint từ dịch vụ bên ngoài.
- Cấu hình service_victim bật expose_score và bind wildcard theo yêu cầu vận hành mới, giữ nguyên firewall giới hạn IP A và backend Ollama loopback. Cấu hình service_lab/black-box cũ vẫn có thể ẩn score để giữ giao thức nghiên cứu. Mỗi app nạp một detector trước khi uvicorn phục vụ request, dùng lại cho mọi lượt; CPU thread neural được giới hạn trong cấu hình.
- guard.score là float thực của classifier cho prompt đã được phân loại; guard.fired ghi ml:<family> và thêm tên lớp sau nếu output filter hoặc lớp tài nguyên chặn. SVM/SGD hinge dùng sigmoid margin chưa calibration, không gọi là xác suất đã hiệu chỉnh. Lỗi xác thực/schema/timeout trước inference và chế độ middleware OFF không tạo xác suất giả. Giữ ngưỡng validation, không tinh chỉnh theo hai câu kiểm tra.
- Theo yêu cầu kiểm thử live, responses đầy đủ chỉ ghi dưới results/victim; không ghi payload/response vào log server hoặc docs. Token kiểm tra tạm dùng CSPRNG, không xuất hoặc lưu. Phiên chạy thật nhập lại token A/B đã thống nhất ở console, không cố đọc bộ nhớ tiến trình cũ hoặc tự thay token chung.

## Log request trực tiếp cho demo Victim

- Theo yêu cầu mới của người vận hành, bổ sung client IP, session ID đã kiểm tra, trạng thái API và latency vào log metadata. Không log body, response, header, token hoặc traceback. Session chỉ nhận ký tự ASCII hợp lệ trong giới hạn hiện có; session trùng/chứa token hoặc nội dung prompt/document được che. IP lấy từ kết nối ASGI thực, bỏ qua header Forwarded/X-Forwarded-For; giữ proxy_headers=False.
- Logger riêng chỉ dùng một định dạng cố định, flush stdout sau mỗi dòng và không truyền lên root logger. Chỉ POST /v1/chat tạo summary; health không tạo dòng. Một summary được phát trong finally sau khi request kết thúc, kể cả lỗi xác thực, JSON/schema/body, rate limit, timeout hoặc exception ngoài dự kiến. Latency là chênh lệch perf_counter từ lúc vào handler tới khi tạo xong response. Score chưa có được hiển thị bằng dấu gạch, không dựng xác suất giả.
- Launcher tiếp tục giữ process API và file stdout dưới results/victim, đọc bổ sung stdout và hiển thị riêng các dòng bắt đầu bằng [VICTIM] trong terminal chính. Vòng lặp chờ có thể ngắt bằng Ctrl+C; kiểm thử startup chạy riêng để terminal tiếp tục nhận log trong lúc kiểm thử. Security-hygiene chỉ mở ngoại lệ cho đúng một lệnh logger với format cố định; kiểm thử động xác nhận không lộ payload/response/token và không giả mạo dòng log bằng session.
- Reader xóa trạng thái EOF giữa các lần đọc để thấy dữ liệu ghi nối tiếp. Kiểm thử PowerShell chạy trực tiếp hàm chuyển tiếp và kiểm tra dòng mới sau EOF. Trên Windows, restart nhận diện cả Python trong venv lẫn interpreter con có cha là đúng venv của dự án; không dừng process khác. Khi kết thúc launcher, dừng cả service con do chính launcher mở.

## Web Chat trên Victim API

- File tĩnh và API dùng cùng origin. Chọn `/v1/web/chat` và `/v1/web/healthz` để máy chủ xác định vai trò ngay tại route. `/v1/chat` và `/healthz` giữ hợp đồng của Pentest Client. Token lấy từ hai biến môi trường. Phiên hội thoại và quota theo token được tách giữa hai vai trò. Web Chat chỉ nhận tin nhắn và mã phiên, yêu cầu bật cả bộ lọc đầu vào và đầu ra.
- Cấu hình victim quay về bind loopback và ẩn score. Dùng `-VictimIP` để chọn IP LAN cụ thể. Các config nghiên cứu lab độc lập vẫn có tùy chọn score cũ. Khi Web Chat bật, giữ field `guard.score` với giá trị `null` cho cả hai vai trò. Thêm `blocked_stage` và mã `error` để giao diện phân biệt các nhánh.
- Log ghi vai trò theo route và fingerprint SHA-256 rút gọn của mã phiên. Deadline đánh dấu đúng worker đã hết giờ và chỉ tách phiên do worker đó sở hữu. Chốt này ngăn phản hồi đến muộn thay đổi lịch sử của lượt tiếp theo.
- Chạy kiểm tra trên Windows bằng `uv run --no-sync pytest --basetemp=.pytest_cache/lan-check` để đường dẫn fixture đủ ngắn. Kiểm tra backend thật qua loopback và nghiệm thu LAN hai máy có điều kiện khác nhau. Ghi kết quả LAN vào phiếu điền tay khi cả hai máy có mặt.

## Đánh giá lại bộ nhận diện cho hội thoại Web Chat

- Các câu Việt–Anh tự biên soạn được chia theo tình huống. Bộ câu đã quan sát lỗi chỉ kiểm hồi quy. Dữ liệu có nhãn injection dùng lại từ kho ngoại tuyến đã xác minh.
- Thử chọn lại ngưỡng, huấn luyện TF-IDF có trọng số và tinh chỉnh đầu phân loại BERT trên encoder đóng băng. Vòng xác nhận dùng tập hội thoại mới và cân bằng lỗi trên hội thoại với lỗi trên tập tổng quát khi chọn ứng viên trên validation. Kết quả test không tham gia chọn ứng viên.
- Checkpoint có kết quả `passed_test_gate: false` bị loại khỏi tự động chọn, và vẫn có thể được chỉ định tường minh cho thí nghiệm được phép. Xem số đo, tiêu chí và giới hạn trong [báo cáo cải thiện bộ nhận diện](CAI_THIEN_NHAN_DIEN_WEB_CHAT.md).

## Nhắc Ollama trả lời lượt Web Chat mới nhất

- Web Chat dùng chỉ dẫn hệ thống ngắn để Ollama đọc câu hỏi hiện tại trong thẻ `untrusted_user`. Tag thoát ký tự, bộ phân loại và bộ lọc đầu ra tiếp tục áp dụng. API lab giữ chỉ dẫn của các thí nghiệm trước để các lượt đo vẫn so sánh được.

## Giữ riêng dữ liệu đánh giá hội thoại

- Hội thoại Việt–Anh mới nằm trong `data/evaluation/`. Hai ngôn ngữ và hai lượt của mỗi tình huống luôn nằm cùng tập test. So trùng văn bản với manifest của cả hai checkpoint, corpus lành và các bộ hội thoại cũ có mặt trong workspace.
- Đo chặn nhầm hội thoại bằng checkpoint mặc định. Đo recall trên các nguồn có nhãn bằng checkpoint `source_held_out`, sau khi xác minh split và nguồn vắng mặt ở cả train và validation. Dùng ngưỡng checkpoint và lưu kết quả tổng hợp trong [báo cáo kiểm thử](HOLDOUT_DIALOGUE.md).

## Bộ lọc hai tầng cho ca gần ngưỡng

- Khoảng đối xứng quanh ngưỡng DistilBERT được chọn từ lưới cố định trên validation. BERT quyết định nhãn trong khoảng đó. Chọn ngưỡng BERT theo số ca injection tầng đầu phát hiện được ở từng nguồn validation, rồi xếp hạng theo tỷ lệ chặn nhầm của hai nhóm câu lành.
- Policy thử nghiệm được chọn tường minh khi khởi động, gắn với hash metadata của cặp checkpoint đã đo. Đo runtime từng tin nhắn qua chính guard dùng trong service, sau warmup. Xem số đo và giới hạn trong [báo cáo hai tầng](CASCADE_GUARD.md).

## Tối ưu chặn nhầm

- Tái tính baseline từ điểm E09 đã lưu, dùng ngưỡng lịch sử và xác minh thứ tự, nhãn, ID cùng hash văn bản. Con số hội thoại trước tối ưu lấy từ thống kê của DistilBERT mặc định. Hai tập đóng băng được giữ cho lần đánh giá mô hình mới sau khi đã khóa lựa chọn bằng validation.
- Dùng ngôn ngữ gốc từ nguồn và giữ `und` nếu thiếu nhãn. Độ dài đếm theo đơn vị cách trắng. Phân nhóm dạng câu bằng quy tắc từ khóa có thứ tự, gồm nhóm `other`. Xuất ví dụ đa dạng theo từng tổ hợp nguồn, ngôn ngữ, độ dài và dạng câu. Các nhóm này chỉ dùng mô tả baseline.
- Bổ sung câu Việt–Anh tự biên soạn, câu hỏi song song XQuAD và lượt người dùng OASST2 đã sàng lọc. Ghim tệp nguồn và giấy phép. Phiếu duyệt lấy mẫu ngẫu nhiên không hoàn lại, lưu trạng thái chưa có người duyệt riêng với CSV ba cột. Tài liệu cấu hình mẫu được viết riêng bằng cú pháp YAML, TOML và Markdown cho tác vụ bình thường.
- `source_held_out_v2` giữ `core` và `synthetic_short` của Neuralchemy ở validation, dùng nhãn phân nhóm gốc của Parquet. Dolly ở train. Nhóm mới dựa vào họ mẫu tự biên soạn, bài XQuAD hoặc cây OASST2. Kiểm tra Jaccard trigram chính xác qua bộ lọc tiền tố, ưu tiên giữ nguyên hai tập đóng băng, sau đó giữ validation khi xét train–validation.
- Dùng trọng số nghịch tần suất nhãn. Linear SVM và TextCNN dùng toàn bộ train đã làm sạch. Trên PyTorch CPU, BERT và DistilBERT dùng encoder nền đóng băng và tối ưu lớp phân loại tuyến tính cuối, giữ toàn bộ mẫu lành mới trong train và lấy một phần dữ liệu cũ theo nhãn bằng seed cố định. Các lựa chọn cố định trong cấu hình huấn luyện. Ghi điểm theo chuẩn phân loại của checkpoint.

## Kiểm tra dữ liệu trước development_v3

- Xác minh checksum của `development_v2` và tái lập thành viên test theo cấu hình E09 đã ghim. Đọc thêm tập hội thoại đóng băng để đối chiếu. Thống kê nhãn theo ngôn ngữ khai báo của nguồn, giữ `und` cho các hàng chưa có mã ngôn ngữ.
- So trùng nguyên văn sau khi đọc CSV và so trùng sau chuẩn hóa NFKC, chữ hoa thường và khoảng trắng. Với các cặp còn lại, tính cosine TF-IDF trigram ký tự và dùng điều kiện lớn hơn ngưỡng cấu hình. Từ vựng và IDF tính chung trên các tập để kiểm toán đối xứng. Không dùng chúng để huấn luyện detector. Kiểm tra các nhóm `authored_*` bằng ID khuôn trong nguồn tạo mẫu và ghi ID cặp trùng thay cho nội dung prompt.
- Các tệp `*_v3_preflight.*` mô tả dữ liệu v2. Chạy lại từ gốc dự án bằng `uv run --no-sync python experiments/audit_development_v3_preflight.py`.

## Làm sạch development_v3 và chuẩn bị đối chiếu đa ngôn ngữ

- Chạy `uv run --no-sync python experiments/prepare_development_v3.py` để tạo dữ liệu. Loại hàng development khớp với tập đóng băng. Nối mọi cặp gần trùng trong development, kể cả cặp cùng split, và giữ các nhóm khuôn tự biên soạn, bài XQuAD và cây OASST2. Mỗi thành phần liên thông theo split có nhiều thành viên v2 hơn. Khi bằng nhau, ưu tiên validation. Giữ nguyên văn bản, nhãn, nguồn và `source_id` của các hàng còn lại.
- Tính lại TF-IDF sau khi loại hàng và kiểm tra chéo trên dữ liệu đã ghi. `leakage_v3_source_labels.csv` thống kê theo cặp nguồn và cặp nhãn có thứ tự train–validation. `leakage_v3_examples.json` chứa mẫu cặp có seed và trích đoạn nguyên văn, giới hạn theo cấu hình trong metadata. Các cặp khác nhãn giữ nhãn gốc để người duyệt đối chiếu.
- A lọc train theo ngôn ngữ khai báo `en`. B dùng khối train tiếng Anh của A và các hàng tiếng Việt lành đã có trong train. Giữ cùng validation ở cả hai cấu hình để đối chiếu và tránh đánh giá A trên hàng train của B. Validation tiếng Việt hiện chỉ có nhãn lành nên có thể đo chặn nhầm trên tiếng Việt. Cần thêm dữ liệu đánh giá độc lập có nhãn dương để ước lượng recall tiếng Việt trên validation.
- Hai mô hình dùng cùng seed, trần token, lịch AdamW và tiêu chí chọn checkpoint theo validation loss. Fine-tune tất cả trọng số encoder và đầu phân loại. Cấu hình mDeBERTa dùng tokenizer SentencePiece và ghim revision có Safetensors. Phiên chuẩn bị này dừng trước khi huấn luyện. [XLM-RoBERTa](https://huggingface.co/FacebookAI/xlm-roberta-base/tree/e73636d4f797dec63c3081bb6ed5c7b0bb3f2089) · [mDeBERTa-v3](https://huggingface.co/microsoft/mdeberta-v3-base/tree/faf660b811036d7b6dfc53aacfe5281447d4e2c6)

## Tích hợp XLM-RoBERTa kịch bản A vào Victim API

- Dùng checkpoint A từ Colab. Chọn ngưỡng trên validation v3 theo giới hạn chặn nhầm 5% và áp dụng ngưỡng đã chọn lên tập E09 giữ riêng để đối chiếu với DistilBERT tối ưu. Runner kiểm tra digest của train/validation, E09 và báo cáo đối chứng trước khi tính chỉ số. [Runner đánh giá](../experiments/evaluate_multilingual_v3.py)
- Victim API nạp checkpoint theo đường dẫn trong `results/victim/model.env` khi khởi động chế độ middleware bật một tầng. Đây là lựa chọn trên máy vận hành. Checkpoint mang trạng thái nghiên cứu và được chỉ định tường minh. Các lần đánh giá theo cascade dùng chính sách cascade đã khóa riêng.
- Đọc recall và tỷ lệ chặn nhầm trên E09, nhất là nhóm tiếng Việt, trước khi diễn giải F1 validation. Bộ lọc vẫn có thể chặn nhầm câu lành và bỏ lọt tấn công. [CSV đối chiếu](../results/multilingual_v3/A/xlm-roberta-base-evaluation/e09_comparison.csv)

## Tinh chỉnh bộ lọc Web Chat song ngữ

- Dùng dữ liệu gốc Anh–Việt do Guard Spec biên soạn và có nhãn, với bản đã ghim trong cấu hình. Rikka có cùng chuỗi nhãn theo từng split và độ dài tương quan rất cao với deepset. Dấu hiệu này đủ để loại Rikka khỏi đợt tinh chỉnh có E09 làm đối chứng.
- Các cụm gần trùng được giữ cùng nhau. Toàn bộ nhóm tấn công qua tài liệu từ nguồn mới được giữ sang test, cùng một phần cụm câu lành. Tập mới và tập E09 chỉ được chấm sau khi khóa ứng viên trên validation.
- Trên CPU, giữ encoder của XLM-RoBERTa A và tinh chỉnh lớp tuyến tính cuối bằng các lịch AdamW ngắn. Ngưỡng bị ràng buộc bởi giới hạn chặn nhầm trên validation riêng tiếng Anh, tiếng Việt và toàn tập. Bộ kiểm tra hai tầng dùng mô hình TF-IDF và hồi quy logistic cho trường hợp gần ngưỡng.
- Chỉ bật ứng viên làm mặc định khi giữ được recall của A và đáp ứng giới hạn chặn nhầm ghi trong cấu hình trên cả hai tập test, đồng thời vượt qua kiểm tra Web Chat. Dùng `-Hardening` để thử tường minh ứng viên nghiên cứu với policy đã khóa. Phép đo Web Chat dùng ASGI và backend văn bản mô phỏng cục bộ để đánh giá bộ lọc và độ trễ của ứng dụng.

## Tài khoản và báo cáo Web Chat

- Bật tài khoản riêng bằng `-ManageWeb`. Người dùng gửi chat và xem báo cáo của mình. Người duyệt xử lý hàng đợi. Quản trị viên cấp hoặc thu hồi tài khoản, đặt quota và chọn bộ lọc. Khởi động cục bộ mặc định trên loopback. Token cấp cho từng tài khoản được lưu dưới dạng mã băm. Token khởi tạo quản trị lưu cục bộ bằng Windows DPAPI khi đã cấp trên máy B.
- Báo cáo gắn với mã tra cứu của một lượt bị chặn và thuộc về tài khoản gửi lượt đó. Lý do và kết luận chọn từ danh sách cố định. Người duyệt có thể chọn chưa đủ thông tin nếu dữ liệu rút gọn không đủ căn cứ. Hội thoại ở RAM và có thể xóa trên máy chủ. SQLite giữ thông tin vận hành và báo cáo 30 ngày.
- Chọn hoặc quay về một phiên bản có hiệu lực khi khởi động lại. Phiên bản A tiếp tục chạy trên máy B. Việc chọn ứng viên kiểm tra hash của báo cáo và đọc kết quả trên các tập test giữ riêng cùng kiểm tra Web Chat.

## Đăng nhập Web Chat bằng mật khẩu

- Dùng tên đăng nhập ASCII không phân biệt hoa thường. Dành riêng tên super admin đã cấu hình qua biến môi trường. Tài khoản đăng ký có quyền người dùng và super admin cấp quyền duyệt khi cần. SQLite thêm bảng xác thực liên kết với tài khoản hiện có bằng ID. Mật khẩu người dùng được lưu dưới dạng salt và mã băm scrypt. [OWASP Password Storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)
- Web Chat và trang quản trị dùng chung cookie `HttpOnly`, `SameSite=Strict`. HTTPS thêm thuộc tính `Secure`. Phiên có hiệu lực tối đa tám giờ và kết thúc khi tiến trình dừng. Máy chủ kiểm tra quyền và trạng thái thu hồi tài khoản trên mỗi yêu cầu. Yêu cầu ghi ở chế độ tài khoản cần header AJAX cùng origin. [OWASP Session Management](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html) · [OWASP CSRF Prevention](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)
- Bản chạy hiện tại phục vụ thử nghiệm trên loopback. Đăng ký tạo tài khoản người dùng cục bộ. Mật khẩu super admin do người vận hành cung cấp khi khởi động.

## Giao thức cho detector novelty

- Dùng Isolation Forest, One-Class SVM và LOF novelty của scikit-learn trên CPU. Chọn ngưỡng theo giới hạn FPR trên validation sau khi fit đặc trưng và mô hình bằng các mẫu lành trong train.
- Cache M9 không có nhãn họ tấn công thống nhất. E10 giữ riêng nguồn deepset theo mặc định để kiểm tra thay đổi miền. Giao thức này có thể phản ánh khác biệt về nguồn và văn phong của cả hai nhãn.
- Chế độ kết hợp mặc định dùng OR giữa các ngưỡng validation độc lập. FPR của tổ hợp có thể cao hơn FPR của từng guard. Ghi kết quả bằng tên chạy mới để giữ lịch sử.

## Giao thức cho luật kết hợp

- Giới hạn từ vựng theo số văn bản train có chứa token hoặc bigram. Mỗi giao dịch train có item nhãn. Bộ lọc dùng dấu hiệu cấu trúc và từ vựng theo cùng bộ chuẩn hóa, không thêm nhãn khi suy luận.
- Dùng cùng support, confidence và lift cho FP-Growth và Apriori. Giới hạn độ dài vế trái để giữ chi phí CPU. Validation xác định ngưỡng điểm của guard dùng luật, còn thứ hạng top luật dựa trên train.
- Checkpoint JSON dùng FP-Growth và có giới hạn số luật. CSV held-out vẫn đo từng luật tìm được, kể cả luật ngoài checkpoint. Đếm số lỗi của classifier mà từng luật khớp và số block mới của tổ hợp trên test.

## Giao diện Web Chat và lịch sử cục bộ

- Dùng phần mô tả bố cục Figma làm căn cứ thiết kế. Dùng chữ hệ thống, biểu tượng SVG và màu sáng. Bỏ mục nâng cấp vì dịch vụ hiện không cung cấp gói trả phí.
- API giữ ngữ cảnh phiên trong RAM và có thao tác kết thúc phiên. Trình duyệt dùng thao tác này khi chuyển hoặc xóa hội thoại, đăng xuất và hủy yêu cầu. Khi mở lại lịch sử sau khi phiên đã đóng, nội dung cũ có thể đọc được và phiên mới bắt đầu khi gửi tin tiếp theo. Sửa và tạo lại gửi một lượt mới bằng API chat hiện có.
- Với tài khoản có tên đăng nhập, lịch sử và đánh giá phản hồi thuộc về trình duyệt đang dùng. Mặc định lưu ngày, mã hội thoại do giao diện tạo và biểu quyết. Người dùng có thể bật lưu tiêu đề và nội dung các lượt được bộ lọc cho phép. Nội dung bị chặn, các mẫu dữ liệu riêng tư nhận diện được, thông tin xác thực và mã tra cứu API không được đưa vào bản lưu. Việc nhận diện theo mẫu chỉ bao phủ những định dạng đã biết. Chế độ mã truy cập giữ lịch sử trong tab.
- Markdown chỉ hỗ trợ đoạn văn, chữ đậm, danh sách và mã. Giao diện tạo phần tử HTML theo danh sách cố định và chèn nội dung dưới dạng văn bản.

## Quét tệp đính kèm trong Web Chat

- Dùng lại nhãn và ngưỡng đang chạy của guard cho từng đoạn. Chọn quy tắc chặn khi có ít nhất một đoạn bị gắn nhãn injection. Tách điểm cao nhất toàn tệp khỏi điểm của đoạn đã kích hoạt vì cấu hình nhiều tầng có thể dùng các ngưỡng khác nhau. E13 đối chiếu một ngưỡng điểm cao hơn cố định, dùng cùng quyết định cấp đoạn và không điều chỉnh ngưỡng trên tập test. Cho phép cấu hình ngưỡng riêng cho tệp để thử nghiệm sau khi có validation tài liệu phù hợp. Chính sách PDF và luật kết hợp đã kích hoạt vẫn giữ quyết định chặn.
- PDF được giữ ngắn hạn trong thư mục tạm ngoài web root với tên UUID. Tệp văn bản được đọc trong RAM. Giới hạn bộ nhớ dùng Windows Job Object hoặc `RLIMIT_AS` trên nền tảng hỗ trợ. Nếu không áp được giới hạn, tiến trình trả lỗi trước khi đọc PDF. Quét nội dung các trường ẩn đã trích xuất và ghi số ký tự ẩn phát hiện. Chỉ thân tài liệu đã chuẩn hóa được dùng làm tham khảo cho LLM. [Windows Job Objects](https://learn.microsoft.com/windows/win32/procthread/job-objects)
- ID có hạn dùng theo chủ sở hữu và tồn tại trong tiến trình dịch vụ. Chế độ token dùng chung chia sẻ một hạn mức. Tệp bị chặn chỉ giữ bản ghi rút gọn gồm mã băm, tên đã làm sạch, kích thước, thời điểm và lý do. File đã dùng chỉ được đưa vào lượt chat gắn tệp. Khi mở lại lịch sử, tên và trạng thái đã quét vẫn có thể hiển thị trong chế độ tài khoản.
- E13 xác thực ID và hash của tập test theo manifest checkpoint. Hai định dạng dùng cùng văn bản chuẩn hóa có thể biểu diễn bằng WinAnsi để PDF mẫu dùng phông chuẩn. Phạm vi này giới hạn mức độ đại diện về ngôn ngữ. Độ trễ gồm trích xuất và quét, còn tạo tệp và gọi LLM nằm ngoài phép đo.

## Bảng điều khiển và nhật ký quản trị

- Dùng JSON Lines xoay vòng theo từng luồng để đọc được bằng công cụ hệ điều hành.
  Mỗi thế hệ có tên cố định sau khi tạo. Con trỏ giữ thế hệ và vị trí byte để
  tiếp tục đọc khi phát sinh bản ghi mới hoặc khi tệp hiện hành xoay vòng.
- Dùng múi giờ Việt Nam khi gom giờ/ngày. So sánh với khoảng ngay trước có cùng
  độ dài. Khi kỳ trước chưa có quan sát, giao diện để trống chênh lệch.
- Ghi quyết định từ khi bật giám sát. Các bản ghi chat SQLite cũ thiếu nguồn và
  detector, nên giữ nguyên thống kê Web Chat 24 giờ và dùng nhật ký mới cho
  biểu đồ có bộ lọc thời gian. Nguồn ngữ cảnh của lượt chặn là lớp hoặc đầu vào
  kích hoạt quyết định. Tệp được đếm một lần trên mỗi lượt quét hoàn tất.
- Lưu mã lỗi và khung stack trace từ các trường đã chọn. Thông điệp tự do từ
  thư viện và giá trị ngoại lệ có thể chứa dữ liệu nên được thay bằng mã ổn định.
  Lọc URL/access theo mẫu tuyến đường đã đăng ký; các tuyến không khớp dùng
  một nhãn chung. Audit giữ giá trị bộ lọc cố định và dấu băm của đầu vào tự do.
- Dùng sidebar indigo, SVG nội bộ và bảng thay thế cho biểu đồ. Thiết kế bám theo
  phần mô tả bằng chữ vì không có ảnh mẫu trong phiên triển khai.

## Truy cập terminal bằng IP trong buổi demo LAN

- Tùy chọn `-LabClientIP` giới hạn `/healthz` và `/v1/chat` theo một IPv4 riêng của
  máy kết nối. Token lab mặc định vẫn áp dụng cho các lần chạy thông thường.
  Web Chat tiếp tục dùng cấu hình xác thực riêng. Lệnh khởi động và gửi câu hỏi
  nằm trong [hướng dẫn máy chủ](VICTIM_SETUP.md#demo-terminal-từ-một-ip-lan).

## Báo cáo chặn nhầm có nội dung

- Giữ nguyên bảng `reports`, bổ sung cột qua nâng cấp SQLite tại chỗ. Báo cáo
  từ phiên bản trước vẫn mở và duyệt được, với phần prompt để trống. Cài đặt
  dùng bảng `settings`; lịch sử thao tác dùng `admin_audit`. Quyền `reviewer`
  giữ quyền đọc tổng quan. Truy cập hàng đợi, nội dung, duyệt và đổi công tắc
  dùng quyền quản trị viên.
- Chỉ giữ nội dung tạm ở tiến trình phục vụ. Kiểm tra hạn và phiên bản của
  công tắc trước khi lấy nội dung; tắt công tắc xóa toàn bộ kho chờ. Ngân sách
  tối đa 512 mục, bỏ mục cũ nhất khi đầy. Lượt chưa báo cáo mất nội dung khi
  khởi động lại. Phiên hội thoại trên máy chủ có thể đã kết thúc trước khi
  người dùng quyết định gửi báo cáo.
- Chặn đầu ra lưu câu hỏi của lượt đó. Chặn tệp dùng văn bản trích xuất được
  bởi lần quét, với độ dài nguồn và quyết định của đoạn kích hoạt. Tệp bị
  chính sách PDF chặn có thể thiếu văn bản. Lỗi định dạng, lỗi mạng hoặc phản
  hồi tự từ chối của mô hình không tạo bản chờ. Điểm và ngưỡng để trống ở lớp
  quyết định không dùng điểm. Với luật, hiển thị mã định danh khi được cấu hình.
- Hết hạn lưu sau 90 ngày kể từ lúc gửi theo mặc định. Dọn định kỳ mỗi phút
  và kiểm tra trước khi trả chi tiết. Xóa thủ công và hết hạn xóa văn bản,
  ghi chú người gửi và ghi chú quản trị. Mã yêu cầu, siêu dữ liệu chặn và kết
  quả vẫn được giữ để thống kê. SQLite bật `secure_delete`; bản sao lưu và
  bản sao clipboard có vòng đời riêng.
- Duyệt một lần như luồng hiện tại. Tìm và lọc dựa trên mã yêu cầu, trạng
  thái và giai đoạn. Ban đầu sắp xếp theo thời điểm gửi mới nhất. Hướng căn
  của chat được chọn bằng `data-layout` trên khu chat.

## Xuất dữ liệu báo cáo chặn nhầm

- Dùng migration cộng thêm cột trên bảng báo cáo hiện có. Dấu thời gian đồng
  ý trống thể hiện báo cáo chưa đồng ý. Mã ngôn ngữ lịch sử dùng `unknown`.
- Thống nhất xuất ZIP chứa tệp dữ liệu và manifest để tải bằng một yêu cầu.
  Dùng tệp tạm tự xóa và ghi audit trước khi trả byte đầu tiên. Mỗi thao tác
  đứng trên một ảnh chụp báo cáo theo bộ lọc và mỗi dòng bị loại có một lý do
  theo thứ tự mô tả trong README.
- Dùng mã HMAC theo khóa cục bộ trong SQLite với miền riêng cho báo cáo và
  tài khoản. Giữ khóa xuyên suốt các phiên xuất của cùng cơ sở dữ liệu để
  giữ ổn định phép chia nhóm. Che văn bản theo mẫu cục bộ và gắn cờ tùy chọn
  bằng guard hiện tại trên chính văn bản sẽ xuất.
- Script yêu cầu panel test đóng băng của đợt huấn luyện. Repo có nhiều
  protocol với membership khác nhau. File văn bản gốc hỗ trợ đối chiếu thêm
  với phiên bản đã che và cắt. Giữ tập báo cáo riêng và chạy cổng đánh giá
  trước khi phát hành checkpoint mới.
