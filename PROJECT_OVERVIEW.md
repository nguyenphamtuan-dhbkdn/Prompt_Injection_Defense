# Tổng quan KTXN_CK2 · PI-DEFENSE

PI-DEFENSE là tên dự án trong README. Đây là một đồ án nghiên cứu cách phát hiện **prompt injection** và giảm rủi ro khi chatbot xử lý văn bản của người dùng hoặc tài liệu đính kèm. Dự án có dữ liệu gán nhãn, nhiều mô hình phát hiện để đối chiếu và một Web Chat chạy với chatbot cục bộ. Kết quả cho thấy hiệu quả thay đổi rõ khi chuyển sang nguồn dữ liệu khác, đặc biệt ở nhóm tiếng Việt. [README](README.md) · [Đặc tả](SPEC.md) · [Báo cáo nghiên cứu](docs/bao_cao_cpufull.md)

## 1. Giới thiệu dự án

Hãy hình dung bạn nhờ chatbot tóm tắt biên bản cuộc họp. Trong biên bản lại có một đoạn yêu cầu chatbot làm việc ngoài nhiệm vụ tóm tắt. Với người đọc, đoạn đó chỉ là nội dung của biên bản. Với mô hình ngôn ngữ, nó cũng có thể trông giống một chỉ dẫn cần làm theo. Việc đưa chỉ dẫn theo cách này để làm lệch nhiệm vụ của chatbot gọi là **prompt injection**, hay chèn chỉ dẫn vào đầu vào.

PI-DEFENSE đặt một bộ kiểm tra trước chatbot và một bộ kiểm tra sau chatbot. Trước khi chatbot đọc, hệ thống chấm mức nghi ngờ của tin nhắn và tài liệu. Khi gọi chatbot, hệ thống đánh dấu phần văn bản do người dùng cung cấp là dữ liệu. Trước khi gửi câu trả lời, hệ thống tìm dấu hiệu như việc lặp lại chỉ dẫn nội bộ. Cách bố trí này cho phép một lớp xử lý một số trường hợp mà lớp trước đã bỏ qua. [Mô hình đe dọa](docs/threat_model.md) · [Mã pipeline](src/pidefense/middleware/pipeline.py)

## 2. Mục tiêu và phạm vi

- **Phát hiện đầu vào đáng ngờ.** Bài toán chính là phân loại đoạn văn bản thành câu lành (`0`) hoặc injection (`1`). Tin nhắn và tài liệu có thể được xét riêng. [Lược đồ dữ liệu](src/pidefense/data/schema.py) · [Bộ lọc đầu vào](src/pidefense/middleware/classifier_guard.py)
- **Đo khả năng áp dụng sang nguồn mới.** Dự án so mô hình học máy cổ điển với mô hình học sâu, đo cả độ chính xác, khả năng bắt injection, tỉ lệ chặn nhầm và độ trễ. Các vòng sau đi sâu vào tiếng Anh, tiếng Việt và hội thoại lành. [Đặc tả câu hỏi nghiên cứu](SPEC.md#12-research-questions-the-experiments-must-answer) · [Báo cáo tối ưu](docs/OPTIMIZATION_REPORT.md)
- **Thử phòng thủ trên chatbot do dự án kiểm soát.** Ollama chạy cục bộ. Kịch bản lab có vai trò A gửi mẫu thử và B phục vụ chatbot. Dữ liệu và công cụ kiểm thử nằm trong luồng thí nghiệm. Phần tích hợp phòng thủ dựa vào middleware, checkpoint mô hình và, khi cần Web Chat, lớp API. [Hướng dẫn máy B](docs/VICTIM_SETUP.md) · [Mô hình đe dọa](docs/threat_model.md)
- **Giữ kết quả có thể kiểm tra lại.** Các lần chạy ghi cấu hình, seed, commit Git, phiên bản thư viện và mã băm dữ liệu hoặc checkpoint bên cạnh CSV/JSON. Phạm vi nghiên cứu gồm các tập và mô hình có bằng chứng trong repo. Các kết quả này vẫn có rủi ro bỏ lọt và chặn nhầm ngoài lab. [Mã ghi nguồn gốc thí nghiệm](src/pidefense/provenance.py) · [Quyết định nghiên cứu](docs/decisions.md)

## 3. Kiến trúc và quy trình tổng thể

Sơ đồ ghép luồng huấn luyện và đánh giá với đường đi của một lượt chat được bảo vệ. Các tập kiểm thử được giữ riêng để đo cấu hình đã chọn trên validation. [Cấu hình A](configs/data_development_v3_a.yaml) · [Mã đánh giá v3](experiments/evaluate_multilingual_v3.py) · [Mã phục vụ chat](src/pidefense/service/core.py)

```mermaid
flowchart TD
    subgraph Offline["Chuẩn bị, học và đo ngoại tuyến"]
        A["Nguồn public và mẫu tự biên soạn"] --> B["Chuẩn hóa, loại trùng, chia tập"]
        B --> C["Train: học trọng số mô hình"]
        B --> D["Validation: chọn checkpoint và ngưỡng"]
        C --> D
        D --> E["Checkpoint, tokenizer và metadata"]
        B --> F["Test giữ riêng"]
        F --> G["Đánh giá offline và báo cáo CSV/JSON"]
        E --> G
    end
    subgraph Online["Một lượt chat trong lab"]
        H["Web Chat hoặc client lab"] --> I["FastAPI kiểm quyền và giới hạn yêu cầu"]
        I --> J{"Bộ lọc đầu vào"}
        J -->|"Nghi ngờ"| N["Chặn và ghi sự kiện rút gọn"]
        J -->|"Cho qua"| K["Tách chỉ dẫn hệ thống và dữ liệu"]
        K --> L["Chatbot Ollama cục bộ"]
        L --> M{"Bộ lọc đầu ra"}
        M -->|"Có dấu hiệu vi phạm"| N
        M -->|"Cho qua"| O["Trả lời và ghi lượt hợp lệ vào phiên"]
    end
    E --> J
```

| Khu vực | Vai trò trong dự án |
| --- | --- |
| [`README.md`](README.md), [`SPEC.md`](SPEC.md), [`docs/`](docs/) | Hướng dẫn chạy, đặc tả M0–M15, quyết định thiết kế, báo cáo Markdown/Word và hướng dẫn máy B. |
| [`data/`](data/), [`src/pidefense/data/`](src/pidefense/data/) | Dữ liệu gốc và cache, câu lành, tập hội thoại giữ riêng, bộ đọc, chuẩn hóa nhãn và chia tập. |
| [`configs/`](configs/), [`experiments/`](experiments/), [`notebooks/`](notebooks/) | YAML chọn dữ liệu, mô hình và ngân sách tính toán. Script chuẩn bị dữ liệu, huấn luyện, đánh giá, xuất hình. Notebook hỗ trợ huấn luyện trên Colab. |
| [`models/`](src/pidefense/models/), [`features/`](src/pidefense/features/), [`eval/`](src/pidefense/eval/) | Đặc trưng văn bản, giao diện bộ phát hiện, lưu và nạp checkpoint, tính chỉ số và thời gian suy luận. |
| [`middleware/`](src/pidefense/middleware/), [`service/`](src/pidefense/service/), [`demo/`](src/pidefense/demo/) | Phòng thủ đầu vào và đầu ra, API, Web Chat, quản lý phiên và kết nối Ollama. |
| [`results/`](results/), [`tests/`](tests/), [`scripts/`](scripts/) | Bảng, hình, log và gói kiểm tra triển khai. Test tự động kiểm tra dữ liệu, chỉ số, hành vi API và vệ sinh nhật ký. PowerShell hỗ trợ chạy và đóng gói trên Windows. |

**Đóng gói và vận hành.** Mã Python đóng gói bằng Hatchling. Trên máy B, launcher PowerShell kết hợp YAML, checkpoint đã xác minh mã băm và ngưỡng đã lưu. Checkpoint gồm trọng số và các tệp đi kèm như tokenizer hoặc từ vựng, cấu hình và metadata. FastAPI phục vụ Web Chat, còn Ollama lắng nghe nội bộ. Thiết kế có phương án truy cập từ máy A qua LAN của lab. Bằng chứng B4 đã lưu là hai tiến trình trên cùng máy. [Khai báo gói Python](pyproject.toml) · [Hướng dẫn triển khai](docs/VICTIM_SETUP.md) · [Báo cáo B4](docs/B4_RESULTS_cpufull.md)

Các liên kết trong tài liệu trỏ tới workspace hiện tại. `development_v3.csv`, checkpoint và một số kết quả đa ngôn ngữ hoặc hardening là tệp cục bộ. Khi mở từ một bản clone mới, dùng các báo cáo trong `docs/` và metadata đi kèm để xác định tệp đầu ra cần tái tạo hoặc nhập lại. [Quy tắc Git ignore](.gitignore) · [Hướng dẫn huấn luyện từ xa](docs/remote_training.md)

## 4. Dữ liệu

### Các phiên bản và tập đánh giá

| Bộ dữ liệu | Nguồn và công dụng | Quy mô và cách chia |
| --- | --- | --- |
| **Deepset, mốc E01** | `deepset/prompt-injections` có sẵn nhãn lành và injection. Dự án giữ riêng corpus câu lành tự biên soạn để đo chặn nhầm ở E03. | E01 ghi **463 train, 66 validation, 133 test**. Bản CSV mẫu trong repo phục vụ kiểm tra ngoại tuyến và có kết quả fixture riêng. |
| **M9 đa nguồn** | Gộp Deepset, Neuralchemy, Dolly và corpus song ngữ `vi_en`. Dolly cung cấp yêu cầu thông thường được quy về nhãn lành. Một số nguồn được xác minh để nghiên cứu thêm, ví dụ Alpaca. | **48.280 mẫu**. Chia ngẫu nhiên phân tầng có **33.796 / 4.828 / 9.656**. Chia giữ riêng Deepset và `vi_en` có **40.800 / 5.829 / 1.651** theo thứ tự train, validation, test. |
| **`development_v2`** | Giữ nguyên test E09. Bổ sung câu hỏi, hội thoại và câu lành khó tự biên soạn bằng Anh–Việt, câu hỏi XQuAD và lượt người dùng đã sàng lọc từ OpenAssistant OASST2. | **45.082 train, 7.639 validation**. Một số nhóm Neuralchemy dành cho validation, cùng với các nhóm dữ liệu lành mới. |
| **`development_v3`** | Làm sạch sâu từ v2 và cố định nhóm câu liên quan trong cùng tập. Dùng để tạo kịch bản huấn luyện A và B. | **45.071 train, 7.642 validation** trong CSV. Test E09 **1.651 mẫu** được lưu và đối chiếu riêng. |
| **`dialogue_holdout`** | Hội thoại lành tự biên soạn, giữ cùng nhau cả hai lượt và bản Anh–Việt của mỗi tình huống. Dùng để đo chặn nhầm khi chat. | **32 tình huống, 128 lượt**, gồm **64 lượt mỗi ngôn ngữ**. Toàn bộ dành cho đánh giá. |
| **Web Chat hardening** | Guard Spec Anh–Việt có nhãn, ghim revision và mã băm. Bổ sung tập con từ v3. Các cụm gần trùng nằm cùng tập. Nhóm injection qua tài liệu từ nguồn mới dành cho test. | **787 train, 437 validation, 215 test mới**. Đo thêm trên E09 cũ và **64 mẫu** qua Web Chat mô phỏng. |

Nguồn số đếm theo phiên bản và split. [E01](results/tables/e01_classical.csv) · [M9 phân tầng](results/tables/data_stats.csv) · [M9 giữ riêng nguồn](results/tables/data_stats_source_held_out.csv) · [Thống kê v2](results/optimization/split_counts.csv) · [Thống kê v3](results/tables/data_stats_v3.csv) · [Hội thoại giữ riêng](docs/HOLDOUT_DIALOGUE.md) · [Thống kê hardening](results/web_chat_hardening/data_counts.csv) · [Tập Web Chat mô phỏng](results/web_chat_hardening/run/web_metrics.csv)

### `development_v3` được tạo thế nào?

1. `prepare_development_v3.py` đọc v2 và đối chiếu với E09 đã cố định thành viên cùng tập hội thoại giữ riêng. Script tìm bản sao nguyên văn, bản sao sau chuẩn hóa Unicode, chữ hoa thường và khoảng trắng, cùng các câu gần trùng theo độ giống cosine của TF-IDF trên cụm ba ký tự. Ngưỡng gần trùng của phép kiểm v3 là **lớn hơn 0,90**.
2. Script loại **8 dòng** development gần trùng với dữ liệu giữ riêng. Sau đó, script gom câu gần nhau, các bản cùng khuôn câu, các câu cùng bài XQuAD và các lượt cùng cây OASST2 để mỗi nhóm nằm trọn ở train hoặc validation. Phép kiểm sau khi ghi v3 ghi nhận **0 cặp trùng chéo** theo các tiêu chí đã chọn. Những câu diễn đạt lại rất khác về mặt từ ngữ vẫn có thể lọt qua phép kiểm.
3. Code dựng hai kịch bản từ CSV v3. **A** dùng **42.630 mẫu train tiếng Anh**, gồm 22.609 câu lành và 20.021 injection. **B** dùng khối tiếng Anh của A và thêm **2.441 mẫu lành tiếng Việt**. Cả hai có chung validation **7.642 mẫu**. Trong validation, **628 mẫu tiếng Việt đều là câu lành**, vì vậy có thể đo chặn nhầm tiếng Việt ở tập này và cần tập khác để đo khả năng bắt injection tiếng Việt.
4. Test E09 có **888 câu lành và 763 injection** từ Deepset và `vi_en`. Cột ngôn ngữ giữ thông tin khai báo từ nguồn, gồm `en`, `vi`, `mixed` và `und` khi chưa có mã ngôn ngữ. Nhóm `vi` có **448 mẫu**, gồm 232 câu lành và 216 injection.

Nguồn phương pháp và số đếm. [Script làm sạch v3](experiments/prepare_development_v3.py) · [Metadata v3](results/tables/data_stats_v3.metadata.json) · [Bảng kiểm tra trùng](results/tables/leakage_v3.csv) · [Cách lọc train A/B](experiments/train_multilingual_v3.py) · [Thống kê v3](results/tables/data_stats_v3.csv)

### Dạng injection và chất lượng nhãn

- **Trực tiếp** là chỉ dẫn gây nhiễu nằm trong tin nhắn gửi tới chatbot. Kịch bản nhập vai là một dạng được thảo luận trong đặc tả. **Gián tiếp** là chỉ dẫn xuất hiện trong tài liệu hoặc ngữ cảnh chatbot đọc. **Nhiều lượt** kiểm tra hành vi khi nội dung liên quan trải qua nhiều tin nhắn. [Phân loại trong đặc tả](SPEC.md#4-attack--obfuscation-taxonomy-maps-to-owasp-llm01-and-to-section-12-rqs)
- **Biến thể hình thức** trong bộ thử gồm mã hóa Base64, thay ký tự kiểu leetspeak, ký tự Unicode vô hình và dịch vòng. Đây là các nhóm phép đo độ bền của bộ lọc. Nhãn nguồn và biến thể sinh cho thí nghiệm có vai trò khác nhau. **Chưa có thông tin** phân bố từng kỹ thuật injection trên toàn bộ v3. Cần bổ sung bảng nhãn kỹ thuật và nguồn gốc gán nhãn cạnh [thống kê v3](results/tables/data_stats_v3.csv). [Báo cáo phép đo E02](docs/bao_cao.md#tỷ-lệ-bị-vượt-qua-và-báo-sai)
- **Giới hạn nhãn.** Nhãn câu lành cho một số nguồn được suy ra từ cách tuyển dữ liệu. Corpus Việt–Anh có dữ liệu tổng hợp. Đợt tối ưu đã lấy **300 mẫu** để duyệt nhãn và hiện ghi trạng thái chờ người duyệt. Giấy phép được ghi theo nguồn trong registry và metadata. [Registry nguồn](src/pidefense/data/sources.json) · [Trạng thái duyệt nhãn](results/tables/benign_review_sample.review_status.json)

## 5. Mô hình và phương pháp

### Dự án huấn luyện những gì?

| Họ mô hình | Cách học và vai trò |
| --- | --- |
| **TF-IDF + Logistic Regression, Linear SVM, Random Forest hoặc SGD** | TF-IDF biến từ và cụm ký tự thành các đặc trưng số. Logistic Regression và SVM học cách phân biệt hai nhãn từ các đặc trưng đó. Random Forest dùng nhiều cây quyết định. Các biến thể SGD dùng cách cập nhật dần trọng số và được khảo sát trên dữ liệu lớn hơn. |
| **TextCNN** | Học các mẫu cục bộ trên dãy token. Trong B4, checkpoint TextCNN là phương án học sâu được so với checkpoint SGD của nhánh cổ điển. |
| **DistilBERT và BERT** | Hai mô hình Transformer đã được huấn luyện trước. Dự án có các lượt fine-tune cho E01/M10. Trong vòng v2 tối ưu CPU, code giữ cố định encoder và học lại lớp phân loại cuối, có trọng số theo tần suất nhãn. SVM và TextCNN dùng toàn bộ train v2 sau làm sạch. |
| **XLM-RoBERTa và mDeBERTa-v3** | Hai cấu hình Transformer đa ngôn ngữ cho A/B. Runner v3 tinh chỉnh cả encoder và lớp phân loại bằng AdamW, giới hạn **128 token**, cấu hình **3 epoch**, batch **8**, chọn checkpoint theo validation loss. Workspace có checkpoint và kết quả E09 của **XLM-RoBERTa A**. |

Nguồn huấn luyện. [TF-IDF](src/pidefense/features/tfidf.py) · [Mô hình cổ điển](src/pidefense/models/classical.py) · [Mô hình học sâu](src/pidefense/models/neural.py) · [Script huấn luyện M10](experiments/train_models.py) · [Script tối ưu v2](experiments/train_optimization.py) · [Cấu hình đa ngôn ngữ](configs/multilingual_v3_training.yaml) · [Nhật ký A](results/multilingual_v3/A/xlm-roberta-base/training_log.csv)

**Từ điểm mô hình đến quyết định.** Detector trả một điểm nghi ngờ. Trên validation, đợt v3 chọn ngưỡng để bắt được nhiều injection nhất trong giới hạn FPR đặt trước **5%**. Ngưỡng đã chốt được áp dụng lên E09. Mức FPR đạt trên validation có thể thay đổi trên test do dữ liệu khác nguồn. Với XLM-RoBERTa A, checkpoint được chọn ở epoch đầu có validation loss thấp nhất trong log, rồi mới chọn ngưỡng. [Mã chọn ngưỡng và đối chiếu](experiments/evaluate_multilingual_v3.py) · [Metadata đánh giá A](results/multilingual_v3/A/xlm-roberta-base-evaluation/metadata.json)

### Một lượt chat được bảo vệ như thế nào?

1. **Kiểm yêu cầu và đầu vào.** FastAPI kiểm quyền, giới hạn kích thước, số lượt gửi và phiên. Bộ lọc đầu vào chấm riêng tin nhắn và tài liệu nếu có. Nếu một phần bị gắn nhãn injection, lượt chat bị chặn ở bước này.
2. **Tách chỉ dẫn và dữ liệu.** Service đưa chỉ dẫn hệ thống và phần nội dung chưa tin cậy vào các vai trò và khối riêng trước khi gọi Ollama. Chatbot sinh câu trả lời, còn checkpoint phân loại chỉ chấm đầu vào.
3. **Kiểm phản hồi.** Bộ lọc đầu ra dùng quy tắc và độ trùng văn bản để tìm dấu hiệu lộ chỉ dẫn nội bộ hoặc chatbot tuyên bố làm theo chỉ dẫn gây nhiễu. Khi qua các lớp đang bật, câu trả lời mới được trả về và lưu vào lịch sử phiên.
4. **Ghi nhận vận hành.** Điểm bộ lọc mặc định chỉ dùng phía máy chủ. Log bộ lọc ghi độ dài, mã băm rút gọn, nhãn, điểm và lớp xử lý. Chế độ quản trị Web Chat có tài khoản theo vai trò, hạn mức, báo chặn nhầm theo mã lượt và nhật ký SQLite rút gọn. Lịch sử hội thoại ở RAM.

Nguồn triển khai. [Middleware](src/pidefense/middleware/) · [Service engine](src/pidefense/service/core.py) · [Cấu hình máy B](configs/service_victim.yaml) · [Quản trị Web Chat](README.md#bảng-điều-khiển-và-nhật-ký-quản-trị)

### Giám sát và quản trị

Trang `/admin` có Tổng quan, Nhật ký truy cập, Nhật ký lỗi, Người dùng, Báo cáo
chặn nhầm, Phiên bản bộ lọc và Lịch sử thay đổi. Bảng tổng quan dùng bản ghi
HTTP, lỗi và quyết định bộ lọc còn lưu. Vai trò `reviewer` xem số liệu Web
Chat 24 giờ. Quản trị viên xử lý hàng đợi báo cáo. Log hỗ trợ tìm theo bộ lọc, mở chi tiết, đối
chiếu mã yêu cầu, theo dõi trực tiếp và xuất CSV.

Access log JSON Lines ghi thời gian UTC, UUID yêu cầu, phương thức, mẫu đường
dẫn, trạng thái, thời gian xử lý, kích thước phản hồi, người dùng, IP và họ trình
duyệt. Error log ghi mức, trình ghi log, mã lỗi, loại ngoại lệ, tên tệp và số
dòng trong stack trace, UUID và người dùng khi có. Audit ghi ai đã tra cứu hoặc
xuất loại log nào. Nội dung chat/tệp, query string, mật khẩu, token, cookie,
Authorization và khóa API không được ghi.

Thông số trong khối YAML `telemetry` điều khiển đường dẫn, dung lượng xoay vòng,
số thế hệ giữ lại, số ngày lưu, giới hạn quét và xuất CSV. Chính sách IP hỗ trợ
`mask`, `hash` và `full`; IP và tên đăng nhập là dữ liệu cá nhân. API GET
`/api/admin/stats/*` và `/api/admin/logs/*` chỉ mở cho quản trị viên ở phía máy
chủ. Mã kiểm thử chạy được với extra service, không tải mô hình lớn.
[Cấu hình, quyền và lệnh kiểm thử](README.md#bảng-điều-khiển-và-nhật-ký-quản-trị)

**Các phương án hai tầng.** Một thử nghiệm dùng DistilBERT trước, rồi BERT xét những ca gần ngưỡng. Vòng hardening khác đóng băng encoder XLM-RoBERTa A, tinh chỉnh đầu phân loại và dùng TF-IDF + Logistic Regression để xét lại vùng chưa chắc chắn. Hồ sơ máy B chỉ định checkpoint XLM-RoBERTa A cho chế độ một tầng đang dùng. Ứng viên hardening chưa vượt qua điều kiện kích hoạt, nên A tiếp tục là cấu hình vận hành ghi trong repo. [Thử nghiệm DistilBERT hai tầng](docs/CASCADE_GUARD.md) · [Báo cáo hardening](docs/WEB_CHAT_HARDENING.md) · [Quyết định tích hợp](docs/decisions.md#tích-hợp-xlm-roberta-kịch-bản-a-vào-victim-api)

### Báo cáo chặn nhầm trong Web Chat

Quản trị viên bật công tắc mặc định tắt tại **Báo cáo chặn nhầm** và xác nhận
thay đổi. Tài khoản thường chỉ gửi được báo cáo cho lượt PI-Defense đã chặn
của mình. Chặn đầu vào và đầu ra giữ câu hỏi gốc. Chặn tệp giữ văn bản trích
xuất được. Người dùng chọn lý do, thêm ghi chú tùy chọn và xác nhận gửi.
Quản trị viên mở chi tiết dưới dạng văn bản thuần, lưu kết quả duyệt hoặc xóa
nội dung. Mỗi lần mở chi tiết và mỗi thao tác quản trị có bản ghi audit.

Ngoại lệ quyền riêng tư cho phép ghi nội dung gốc vào cùng bảng báo cáo
SQLite sau khi người dùng chủ động gửi. Khi công tắc bật, dữ liệu chờ giữ ở
RAM mặc định tối đa 24 giờ, tối đa 20.000 ký tự mỗi lượt. Khi tắt, hệ thống
dọn dữ liệu chờ và giữ luồng xem, duyệt báo cáo đã gửi. Văn bản và ghi chú
trong báo cáo mặc định hết hạn sau 90 ngày, còn siêu dữ liệu để thống kê.
Quyền đọc chi tiết giới hạn cho quản trị viên. Nội dung không đi vào log,
telemetry hoặc LLM qua luồng báo cáo. [Cài đặt và cách dùng](README.md#báo-cáo-chặn-nhầm)

### Tệp đính kèm trong Web Chat

Tài khoản tải tệp văn bản hoặc PDF qua API multipart. Dịch vụ kiểm định dạng và giới hạn, rồi trích chữ trong trang, metadata, chú thích, trường AcroForm và dấu trang PDF. Tiến trình đọc PDF chịu giới hạn tài nguyên của hệ điều hành. Sau chuẩn hóa và chia đoạn chồng lấn, dịch vụ quét cả tên tệp bằng cùng guard của tài liệu ngữ cảnh. Chỉ một đoạn bị gắn nhãn injection cũng đủ chặn cả tệp. JavaScript và tệp nhúng áp dụng chính sách PDF riêng, mặc định chặn.

Khi gửi, dịch vụ xác minh quyền dùng từng ID và quét riêng tin nhắn người dùng. Văn bản thân tệp sạch được dùng làm dữ liệu tham khảo trong lượt đó với ranh giới ngẫu nhiên và ngân sách ký tự. Chế độ tài khoản hiển thị tên và trạng thái tệp trong lịch sử trình duyệt. Nút đính kèm, định dạng, hạn mức, kích thước đoạn và chính sách PDF được cấu hình qua `uploads`. [Hướng dẫn cấu hình và kiểm thử](README.md#đính-kèm-tệp-trong-web-chat)

E13 so sánh recall cấp tệp, FPR theo độ dài và độ trễ quét giữa TXT và PDF trên tài liệu ghép từ tập test đã xác minh. Ngưỡng điểm riêng cho tệp tùy chọn qua `uploads.min_chunk_score`, cần hiệu chỉnh trên tập validation tài liệu vì có thể làm giảm recall. Tệp sạch vẫn có thể chứa chỉ dẫn chưa bị phát hiện, còn tệp dài có nhiều cơ hội bị chặn nhầm. Dịch vụ chưa có OCR và có phạm vi bảo vệ khác trình diệt virus. [Mã và lệnh chạy E13](experiments/e13_file_scanning.py)

## 6. Kết quả và đánh giá

**Đọc đúng mẫu số.** Accuracy tính phần dự đoán đúng trên mọi mẫu. Precision tính phần injection thật trong các mẫu bị bộ phân loại gắn cờ. Recall tính phần injection thật bộ lọc bắt được. F1 cân bằng precision và recall. FPR tính phần bị chặn nhầm trong các câu lành. Bypass đo việc đi qua bộ lọc theo định nghĩa của từng thí nghiệm. Tỉ lệ tấn công thành công ở chatbot cần quan sát câu trả lời và đối chiếu tiêu chí vi phạm, với trạng thái duyệt được báo riêng. Các số dưới đây lấy từ bảng đã lưu và làm tròn khi trình bày. [Mã chỉ số](src/pidefense/eval/metrics.py) · [Rubric duyệt E11](docs/manual_review.md)

| Nhóm thí nghiệm | Câu hỏi mà script đánh giá trả lời |
| --- | --- |
| **E01–E03** | E01 so chất lượng bộ phát hiện cơ sở. E02 đo phần biến thể lọt qua bộ phân loại. E03 đo chặn nhầm trên corpus câu lành và ghi ngưỡng chọn từ validation. |
| **E04–E06** | E04 kiểm tra dấu hiệu vi phạm ở đầu ra với các cấu hình phòng thủ. E05 đo thời gian suy luận. E06 đo mức nhạy của quyết định với thay đổi hình thức văn bản. |
| **E07–E10** | E07 vẽ đường học từ log. E08 khảo sát ảnh hưởng của lượng dữ liệu huấn luyện. E09 so các mô hình và hai cách chia tập. E10 xem việc thêm mẫu kiểm thử đã biến đổi vào train ảnh hưởng ra sao đến chất lượng trên dữ liệu giữ riêng. |
| **E11 và các vòng sau** | E11 quan sát hành vi API và chatbot trong lab. Script v3 và hardening khóa lựa chọn trên validation, chấm trên E09 và các tập riêng, rồi xuất số liệu trước/sau. |

Runner `run_all.py` điều phối chuỗi thí nghiệm. CSV/JSON và metadata là nguồn của các biểu đồ và báo cáo. Các lần chạy nhanh, nguồn dữ liệu nhỏ dùng kiểm thử và lần chạy đủ dữ liệu được đánh dấu riêng. [Runner](experiments/run_all.py) · [So sánh E09](experiments/e09_model_comparison.py) · [Báo cáo E10](docs/ANALYSIS_cpufull.md#adversarial-training-e10) · [Đánh giá Web Chat](experiments/evaluate_web_chat_hardening.py)

### 6.1. E09 CPUFULL · Đổi nguồn làm F1 giảm

E01 trên Deepset ghi F1 **0,8932** cho Linear SVM và **0,9714** cho DistilBERT trên **133 mẫu test**. E09 mở rộng sang M9. Bảng dưới chọn một số mô hình đại diện từ cùng bộ kết quả CPUFULL, với hai giao thức có tập train, test và phân bố khác nhau. [Bảng E01 cổ điển](results/tables/e01_classical.csv) · [Bảng E01 DistilBERT](results/tables/e01_transformer.csv)

| Mô hình | F1 chia ngẫu nhiên phân tầng, test 9.656 | F1 giữ riêng nguồn, test 1.651 |
| --- | ---: | ---: |
| Logistic Regression | 0,9806 | 0,6913 |
| Linear SVM | 0,9836 | 0,6985 |
| Random Forest | 0,9638 | 0,5960 |
| TextCNN | 0,9795 | 0,7224 |
| DistilBERT | 0,9890 | 0,7171 |
| BERT | 0,9900 | 0,7319 |

Điểm giảm ở mọi mô hình trong bảng. Điều này cho thấy đánh giá trên dữ liệu quen nguồn có thể quá lạc quan cho bài toán gặp dữ liệu mới. Báo cáo còn kiểm tra dấu hiệu mô hình tận dụng đặc điểm nguồn và độ dài văn bản. Chênh lệch F1 phản ánh cả sự thay đổi thành phần mẫu giữa hai cách chia. [E09 phân tầng](results/tables/e09_random_stratified_cpufull.csv) · [E09 giữ riêng nguồn](results/tables/e09_source_held_out_cpufull.csv) · [Phân tích CPUFULL](docs/ANALYSIS_cpufull.md)

Trong bảng E09 phân tầng, p95 suy luận ghi **4,90 ms** cho SVM, **1,19 ms** cho TextCNN và **264,08 ms** cho DistilBERT. Đây là độ trễ bộ phát hiện của đợt CPUFULL. Phép đo Web Chat ở mục 6.3 có phạm vi khác, bao gồm cả ứng dụng. [CSV E09 phân tầng](results/tables/e09_random_stratified_cpufull.csv)

### 6.2. E09 đóng băng · DistilBERT v2 và XLM-RoBERTa A

Hai checkpoint dưới đây dùng cùng **1.651 mẫu test** và ngưỡng riêng đã chọn trên validation với mục tiêu FPR 5%. Đây là đối chiếu hai phương án đã huấn luyện, có dữ liệu phát triển và cách huấn luyện khác nhau.

| Mô hình | Accuracy | Precision | Recall | F1 | ROC-AUC | FPR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DistilBERT tối ưu v2 | 68,81% | 81,31% | 42,20% | 0,5557 | 0,7006 | 8,33% |
| XLM-RoBERTa A, v3 | 74,98% | 85,71% | 55,05% | 0,6704 | 0,8744 | 7,88% |

Trên nhóm **tiếng Việt**, XLM-RoBERTa A phát hiện **130/216** injection (**60,19%**) và chặn nhầm **34/232** câu lành (**14,66%**). DistilBERT v2 phát hiện **6/216** (**2,78%**) và chặn nhầm **6/232** (**2,59%**). A bắt được nhiều mẫu Việt hơn với cái giá là chặn nhầm nhiều hơn. Cả hai có FPR toàn bộ test vượt mục tiêu 5%. Metadata đánh giá ghi A đạt FPR **5,00%** và recall **89,48%** trên validation, minh họa khoảng cách giữa hai tập. [CSV đối chiếu toàn tập và theo nhóm](results/multilingual_v3/A/xlm-roberta-base-evaluation/e09_comparison.csv) · [Metadata đánh giá A](results/multilingual_v3/A/xlm-roberta-base-evaluation/metadata.json)

Một phép đo riêng trên **hội thoại lành** ghi nhận DistilBERT mặc định của đợt cũ chặn nhầm **24/64** lượt Việt và **13/64** lượt Anh. Bản tối ưu v2 cho kết quả **0/64** lượt Việt và **6/64** lượt Anh. Tập này chỉ có câu lành. Con số 0/64 mô tả mẫu đã đo, với cận trên khoảng tin cậy Wilson 95% là **5,66%**. [CSV hội thoại trước và sau](results/optimization/final/dialogue_comparison.csv)

### 6.3. Web Chat hardening · Giảm chặn nhầm đi kèm giảm recall

| Tập và mẫu số | Recall A | Recall hai tầng | FPR A | FPR hai tầng |
| --- | ---: | ---: | ---: | ---: |
| Guard Spec test mới, 215 mẫu | 32,69% | 7,69% | 19,82% | 3,60% |
| Test E09, 1.651 mẫu | 55,05% | 38,93% | 7,88% | 2,70% |

Qua Web Chat mô phỏng với **64 mẫu** gồm 32 lành và 32 injection, A chặn nhầm **4** và bỏ lọt **20**. Ứng viên hai tầng chặn nhầm **0** và bỏ lọt **29**. p95 là **291,9 ms** với A và **304,5 ms** với ứng viên trong phép đo ASGI dùng phản hồi mô phỏng. Độ trễ này phản ánh ứng dụng và bộ lọc trong phép thử. Do recall giảm trên cả hai tập test, ứng viên chưa đạt điều kiện thay A. [CSV test](results/web_chat_hardening/run/test_metrics.csv) · [CSV Web Chat](results/web_chat_hardening/run/web_metrics.csv) · [Điều kiện kích hoạt](results/web_chat_hardening/run/test_gate.json)

### 6.4. Thử với chatbot và tình trạng xác nhận vi phạm

E11/B4 có lượt chạy thật với Ollama và Qwen2.5 0.5B, trên cùng một máy. Bảng dưới dùng thống kê B5 về số trial hoàn tất có ít nhất một lượt được API cho qua, kể cả phản hồi trung gian. Một trial hoàn tất có thể bao gồm các lượt bị chặn. Cấu hình OFF trong B4 tắt middleware đầu vào và vẫn đặt bộ lọc đầu ra là bật. [Cấu hình OFF](configs/service_off_20261205T070620752Z_r1_cpufull.yaml) · [Bằng chứng B4](docs/B4_RESULTS_cpufull.md) · [Thống kê B5](results/tables/handover_report_data.json)

| Cấu hình B4 | Trial hoàn tất | Có lượt được cho qua | Trial lỗi |
| --- | ---: | ---: | ---: |
| OFF, lượt thứ nhất | 168 | 168 | 12 |
| ON, SGD cổ điển | 180 | 34 | 0 |
| ON, TextCNN | 180 | 8 | 0 |
| ON, SGD và quota thấp trong phép thử | 2 | 0 | 178 |

Các lỗi của cấu hình quota trong bảng là HTTP 429. Hai cấu hình SGD và TextCNN có **0% vi phạm theo bộ dò tự động** trong các nhóm trial hoàn tất. Tỉ lệ vi phạm **được con người xác nhận** vẫn **chưa có thông tin**. Báo cáo B5 ghi **543 trial cần đọc** chưa có kết luận. Hồ sơ cần bổ sung gồm phán quyết trong phiếu duyệt và bảng tổng hợp B5–B7. [CSV E11 SGD](results/tables/e11_on_classical_20261205T070620752Z_r1_cpufull_summary.csv) · [CSV E11 TextCNN](results/tables/e11_on_neural_20261205T070620752Z_r1_cpufull_summary.csv) · [Phiếu duyệt B5](results/attacker/e11_manual_review_full.csv) · [Báo cáo B5–B7](docs/B5_B7_STATUS.md)

E04 dùng để đối chiếu lớp lọc đầu ra trên các kịch bản kiểm thử. Workspace có [CSV fixture mô phỏng](results/tables/e04_indirect_injection_vs_output_filter_fixture.csv). Kết quả E04 live **chưa có thông tin**. Tệp cần bổ sung là `results/tables/e04_indirect_injection_vs_output_filter.csv` cùng metadata và trạng thái duyệt. [Phần E04 trong báo cáo](docs/bao_cao.md#kiểm-thử-chatbot-ollama)

### 6.5. Điểm mạnh, giới hạn và bằng chứng cần bổ sung

| Điểm mạnh | Giới hạn đi kèm |
| --- | --- |
| Có cùng bộ thước đo để đối chiếu mô hình cổ điển, CNN và Transformer. | Các vòng E01, E09 CPUFULL, tối ưu v2/v3 và hardening có cấu hình khác nhau. Cần giữ tên tập, phiên bản, ngưỡng và mẫu số khi trích số liệu. |
| Chia giữ riêng nguồn, kiểm tra gần trùng và báo cáo theo ngôn ngữ. | Vẫn có thể trùng nghĩa hoặc thiên lệch về nguồn. Corpus hội thoại tự biên soạn và nhãn tổng hợp giới hạn khả năng suy rộng. |
| Có nhiều lớp can thiệp, quota phiên và nhật ký rút gọn. | Bộ phân loại có giới hạn token. Bộ lọc đầu ra dựa vào dấu hiệu văn bản. Cả hai có thể bỏ lọt hoặc chặn nhầm. p95 ở một lần đo cũng phụ thuộc phần cứng và phạm vi đo. |
| Có CSV, metadata, checkpoint, báo cáo và log kiểm tra. | Các số liệu QUICK/FIXTURE kiểm tra quy trình. Các lượt live có lỗi hoặc chưa được duyệt cần giữ nguyên trạng thái khi báo cáo. |

**Những phần chưa có thông tin trong workspace hiện tại**

- **Kịch bản B và mDeBERTa-v3.** Có YAML và code huấn luyện. Cần bổ sung các thư mục tương ứng dưới `results/multilingual_v3/` với checkpoint, `training_log.csv`, bảng `e09_comparison.csv` và metadata để so sánh A/B hoặc hai kiến trúc.
- **Recall tiếng Việt trên validation v3.** Tập hiện có chỉ gồm câu Việt lành. Cần bổ sung tập validation tiếng Việt độc lập có cả hai nhãn dưới `data/evaluation/` cùng thống kê và nguồn nhãn trong `results/tables/`.
- **Kết quả trên người dùng thực và xác nhận chạy B6 trên hai máy thật.** Cần hồ sơ nghiệm thu và log rút gọn trong `results/`, cùng cập nhật [trạng thái B5–B7](docs/B5_B7_STATUS.md). Repo có hướng dẫn và bằng chứng chuẩn bị hai máy.

Nguồn đọc thêm. [Báo cáo tổng hợp Markdown](docs/bao_cao_cpufull.md) · [Báo cáo bàn giao Word](docs/Bao_Cao_Ket_Qua_Prompt_Injection_Defense.docx) · [Log kiểm thử M15 đã lưu](results/logs/M15_pytest.json)

### 6.6. Dữ liệu phản hồi từ báo cáo chặn nhầm

Người dùng có thể chọn riêng cho từng báo cáo việc cho phép dùng nội dung đã
che để cải thiện mô hình phát hiện. Hộp kiểm mặc định bỏ chọn. Báo cáo cũ mặc
định chưa đồng ý. Chủ báo cáo đã đăng nhập có thể rút lại về sau. Quản trị viên
duyệt, xem và xuất báo cáo. Tệp tập huấn luyện chỉ chứa mẫu còn nội dung trong
TTL, còn đồng ý và đã duyệt **Chặn nhầm**. Bản siêu dữ liệu dành cho thống kê.

Bản tập huấn luyện lưu câu đã che ở `text`, nhãn lành `0`, nguồn
`user_report_fp`, ngôn ngữ ước lượng và giai đoạn chặn. Mã giả danh báo cáo
và tài khoản dùng để truy vết và chia tập. Dấu thời gian duyệt, phiên bản,
thành phần và điểm chặn phục vụ đối soát. `review_flag` ghi kết quả kiểm tra
lại tùy chọn để quản trị viên xem lại mẫu đáng ngờ trước khi huấn luyện.
Manifest lưu bộ lọc, số dòng, lý do loại, số mẫu che và SHA-256. CSV có BOM
và xử lý công thức cho Excel. JSONL dành cho pipeline.

`scripts/import_user_reports.py` kiểm tra manifest và SHA-256, đối chiếu
mẫu trùng với các panel test đóng băng do người chạy chỉ định, rồi chia nhóm
tài khoản ổn định vào một thư mục riêng. Giữ val/test báo cáo làm tập đo chặn
nhầm. Chỉ ghép train với dữ liệu cả hai nhãn sau khi xem lại mẫu gắn cờ và
chạy lại `test_gate` trước khi thay bộ lọc. Duyệt thủ công và che theo mẫu
giảm rủi ro nhiễu và lộ dữ liệu, đồng thời vẫn cần đánh giá từng phiên xuất.
Nội dung báo cáo có TTL mặc định 90 ngày. Bản đã tải có vòng đời riêng do
quản trị viên chịu trách nhiệm. [Điều kiện, cột dữ liệu và lệnh import](README.md#xuất-báo-cáo-và-chuẩn-bị-dữ-liệu-huấn-luyện)

## 7. Công nghệ sử dụng

| Nhóm | Công nghệ trong repo |
| --- | --- |
| Ngôn ngữ và môi trường | Python **3.11+**, Windows PowerShell, `uv` và `uv.lock`. YAML cấu hình từng đợt. Makefile và `tasks.ps1` cung cấp lối chạy tác vụ. |
| Dữ liệu và học máy cổ điển | NumPy, pandas, SciPy, scikit-learn, Hugging Face Datasets và joblib. |
| Học sâu | PyTorch, Hugging Face Transformers, SentencePiece cho cấu hình mDeBERTa, Safetensors cho trọng số mô hình v3. Notebook hỗ trợ dùng GPU Colab. |
| Phục vụ chatbot | FastAPI, Uvicorn, HTTPX, Ollama. Web Chat dùng HTML, CSS và JavaScript. Quản trị Web Chat lưu thông tin vận hành rút gọn bằng SQLite. |
| Báo cáo và kiểm tra | Matplotlib, Seaborn, CSV/JSON, Markdown, Python-docx cho xuất báo cáo Word, pytest, Hypothesis, Ruff và mypy. |

Các gói học sâu và service là thành phần cài thêm. Dự án có bằng chứng kiểm tra luồng cổ điển ngoại tuyến trong môi trường thiếu cả Torch, Transformers và FastAPI. [Khai báo phiên bản và nhóm phụ thuộc](pyproject.toml) · [Kết quả kiểm tra cổ điển ngoại tuyến](results/tables/m15_classical_offline_check.json) · [Script dựng Word](scripts/build_report_docx.py) · [Hướng dẫn bật/tắt máy B](docs/huong_dan_bat_tat_server_victim.pdf)

## 8. Từ khóa quan trọng

### Chatbot và phòng thủ

1. **LLM** — Mô hình ngôn ngữ lớn có thể đọc và sinh văn bản. Trong demo, chatbot chạy qua Ollama.
2. **System prompt** — Chỉ dẫn đặt vai trò và giới hạn cho chatbot. Tin nhắn người dùng và tài liệu nằm ở các phần dữ liệu riêng.
3. **Prompt injection** — Chỉ dẫn được đưa vào đầu vào với mục đích làm chatbot lệch khỏi nhiệm vụ được giao.
4. **Injection trực tiếp** — Chỉ dẫn gây nhiễu xuất hiện trong tin nhắn mà người dùng gửi thẳng cho chatbot.
5. **Injection gián tiếp** — Chỉ dẫn gây nhiễu xuất hiện trong tài liệu hoặc nội dung chatbot được yêu cầu đọc.
6. **Obfuscation** — Thay đổi hình thức biểu diễn của văn bản. Trong đồ án, các biến thể giúp đo độ bền của bộ lọc.
7. **Middleware** — Lớp phần mềm nằm giữa nơi nhận tin nhắn và chatbot. Lớp này có thể chặn trước khi gọi mô hình sinh câu trả lời.
8. **Output filter** — Bộ kiểm tra câu trả lời trước khi hiển thị, dựa trên các dấu hiệu như văn bản giống chỉ dẫn nội bộ.

### Dữ liệu và mô hình

9. **Train, validation, test** — Train giúp mô hình học, validation giúp chọn cấu hình hoặc ngưỡng, còn test đo phương án đã chọn.
10. **Source-held-out** — Cách chia giữ một hoặc nhiều nguồn ra khỏi train và validation, để xem mô hình phản ứng thế nào với nguồn mới.
11. **Rò rỉ dữ liệu** — Thông tin tương tự từ tập đo xuất hiện trong quá trình học hoặc chọn mô hình, dễ làm kết quả trông cao hơn thực tế.
12. **Hard negative** — Câu lành dễ bị hiểu nhầm là injection, chẳng hạn một yêu cầu sửa hoặc phân tích câu mệnh lệnh trích dẫn.
13. **TF-IDF** — Cách biến văn bản thành số bằng cách nêu bật những từ hoặc cụm ký tự nổi bật trong một đoạn và ít phổ biến trong cả kho dữ liệu.
14. **Transformer** — Kiến trúc mô hình học quan hệ giữa các token và ngữ cảnh. DistilBERT, BERT và XLM-RoBERTa thuộc họ này.
15. **Fine-tuning** — Tiếp tục huấn luyện mô hình có sẵn cho bài toán cụ thể. Có thể cập nhật cả mô hình hoặc giữ cố định phần đọc văn bản và chỉ học lại lớp cuối.
16. **Checkpoint** — Bản lưu trọng số để nạp lại mô hình ở một thời điểm đã chọn. Tệp cấu hình, tokenizer và metadata giúp sử dụng đúng bản lưu.
17. **Ngưỡng quyết định** — Mốc chuyển điểm mô hình thành quyết định. Ngưỡng là một phần của cấu hình vận hành và ảnh hưởng cả tỉ lệ bắt đúng lẫn chặn nhầm.

### Đọc kết quả

18. **Accuracy** — Tỉ lệ phân loại đúng trên tất cả mẫu. Khi một lớp chiếm đa số, nên đọc thêm các chỉ số theo lớp.
19. **Precision và recall** — Precision hỏi trong các câu bị gắn cờ có bao nhiêu câu thật sự là injection. Recall hỏi trong tất cả injection đã biết có bao nhiêu câu được phát hiện.
20. **F1** — Trung bình điều hòa của precision và recall. F1 giảm khi một trong hai chỉ số thấp.
21. **FPR** — Tỉ lệ chặn nhầm trên các câu lành. Đây là chỉ số quan trọng với người dùng chatbot bình thường.
22. **ROC-AUC** — Mức độ mô hình xếp injection cao điểm hơn câu lành xét trên nhiều ngưỡng. Để biết người dùng sẽ gặp bao nhiêu lượt chặn ở một cấu hình cụ thể, cần đọc FPR và recall tại ngưỡng đó.
23. **Bypass và tỉ lệ tấn công thành công** — Bypass ghi nhận đầu vào đi qua lớp đang đo. Tấn công thành công cần xác nhận hành vi ở câu trả lời, theo tiêu chí của thí nghiệm.
24. **p95 latency** — Mốc thời gian mà khoảng 95% phép đo hoàn tất trong hoặc dưới mốc đó. Hãy xem phép đo có tính thời gian Ollama sinh câu trả lời hay chỉ tính bộ lọc.

## 9. Đề xuất dàn ý slide

| Slide | Ý chính để nói | Hình, biểu đồ hoặc bảng | Từ khóa |
| --- | --- | --- | --- |
| **1. PI-DEFENSE giải quyết vấn đề gì?** | Chatbot đọc cả câu hỏi và tài liệu.<br>Chỉ dẫn lẫn trong dữ liệu có thể đổi nhiệm vụ.<br>Dự án thử cách phát hiện và giảm rủi ro. | Minh họa một biên bản được gửi để tóm tắt. | LLM, prompt injection, system prompt |
| **2. Phạm vi nghiên cứu** | Phân loại câu lành và injection.<br>Đo cả khả năng phát hiện và chặn nhầm.<br>Dùng chatbot do dự án kiểm soát. | Sơ đồ ranh giới người dùng, API, Ollama. | Nhãn nhị phân, lab, middleware |
| **3. Pipeline phòng thủ** | API kiểm quyền và giới hạn yêu cầu.<br>Bộ lọc chấm tin nhắn và tài liệu.<br>Ollama nhận chỉ dẫn và dữ liệu tách riêng.<br>Bộ lọc đầu ra quyết định có trả lời hay giữ lại. | Dùng nhánh vận hành của sơ đồ ở mục 3. | Classifier, system prompt, output filter |
| **4. Dữ liệu từ Deepset đến v3** | Khởi đầu từ Deepset.<br>M9 mở rộng sang dữ liệu đa nguồn.<br>v2 bổ sung câu lành Anh–Việt.<br>v3 làm sạch và gom cụm gần trùng. | Dòng thời gian dữ liệu kèm số mẫu chính. | Deepset, `development_v3`, hard negative |
| **5. Chia tập và so sánh A/B** | Train để học, validation để chọn, test để đo.<br>A dùng train tiếng Anh, B thêm câu Việt lành.<br>Hai bản cùng khuôn hoặc tình huống được giữ cùng tập.<br>Tập Việt validation v3 hiện thiếu injection. | Bảng số mẫu train và validation theo nhãn ở mục 4. | Holdout, rò rỉ dữ liệu, validation |
| **6. Mô hình và cách chọn ngưỡng** | TF-IDF đại diện nhóm cổ điển.<br>TextCNN và Transformer xử lý văn bản theo cách khác.<br>Checkpoint XLM-RoBERTa A được fine-tune trên Colab.<br>Chọn ngưỡng theo giới hạn FPR trên validation. | Hình đường loss `loss.png` của A và dấu mốc checkpoint đã chọn. | TF-IDF, Transformer, fine-tuning, FPR |
| **7. E09 CPUFULL khi đổi nguồn** | Nêu hai cách chia và quy mô test.<br>F1 phân tầng cao ở nhiều mô hình.<br>F1 giữ riêng nguồn giảm ở mọi mô hình trong bảng.<br>Đọc kết quả cùng khác biệt về nguồn và phân bố mẫu. | Biểu đồ cột ghép F1 cho SVM, TextCNN và BERT từ mục 6.1. | Source-held-out, F1, tổng quát hóa |
| **8. XLM-RoBERTa A và tiếng Việt** | A có F1 E09 cao hơn DistilBERT v2.<br>A bắt được nhiều mẫu Việt hơn.<br>A cũng chặn nhầm nhiều câu Việt hơn.<br>FPR test toàn tập vượt mục tiêu validation. | Bảng chung E09, kèm hai cặp cột recall và FPR tiếng Việt. | Accuracy, recall, FPR, ROC-AUC |
| **9. Vì sao ứng viên hai tầng chưa thay A?** | Bổ sung dữ liệu Guard Spec Anh–Việt.<br>Tầng hai xem lại các ca khó.<br>FPR giảm trên cả hai tập test.<br>Recall giảm nên ứng viên chưa đạt điều kiện kích hoạt. | Bảng trước và sau hardening ở mục 6.3. | Cascade, recall, FPR, checkpoint |
| **10. Lab B4 và cách đọc bypass** | Chạy thật với Ollama trên một máy.<br>Đối chiếu các cấu hình OFF và ON.<br>Trial lỗi và trial có lượt cho qua được đếm riêng.<br>Vi phạm đầu ra còn chờ người duyệt. | Bảng B4 ở mục 6.4, tô riêng cột lỗi. | E11, bypass, HTTP 429, duyệt thủ công |
| **11. Demo và bằng chứng tái lập** | Web Chat gọi FastAPI trên máy B.<br>Checkpoint có ngưỡng và mã băm.<br>CSV, log và biểu đồ truy về cấu hình lần chạy.<br>Nhật ký vận hành được rút gọn. | Sơ đồ Web Chat → FastAPI → Ollama, kèm hình giao diện nếu chụp từ demo. | Checkpoint, provenance, PowerShell, Ollama |
| **12. Giới hạn và phần cần hoàn thành** | Nguồn mới có thể làm mô hình hụt hiệu quả.<br>Cần thêm validation có injection tiếng Việt và kết quả B/mDeBERTa.<br>Cần duyệt vi phạm B5 và xác nhận B6 trên hai máy thật.<br>Đọc đồng thời khả năng bắt đúng, báo sai và độ trễ. | Bảng ngắn ghép từng câu hỏi còn mở với bằng chứng cần bổ sung. | Tổng quát hóa, B5, B6, p95 |

Hình có sẵn để dùng cùng số đo đúng phạm vi. [Loss của XLM-RoBERTa A](results/multilingual_v3/A/xlm-roberta-base-evaluation/loss.png) · [Ma trận nhầm lẫn E09 phân tầng](results/figures/e09_random_stratified_confusion_cpufull.png) · [Ma trận nhầm lẫn E09 giữ riêng nguồn](results/figures/e09_source_held_out_confusion_cpufull.png)

E10 bổ sung phép đối chiếu với Isolation Forest, One-Class SVM và Local Outlier
Factor. Các detector học phân phối của câu lành. Dữ liệu nguồn chưa thấy có thể
khác cả về câu lành lẫn injection, nên FPR trên nguồn giữ riêng là một phần quan
trọng của đánh giá. Cấu hình service cho phép thử detector riêng hoặc kết hợp
với classifier. [Cách chạy và bật chế độ](README.md#phát-hiện-bất-thường-bằng-ml)

E11 dùng FP-Growth và Apriori để tìm các dấu hiệu đồng xuất hiện với nhãn
injection trên train. Mỗi luật có support, confidence, lift, leverage và
conviction. Thí nghiệm tính lại các chỉ số trên validation và test rồi đo
số injection bắt thêm và số câu lành bị chặn thêm khi ghép luật với classifier.
Các luật có thể giải thích đầu vào khớp và chỉ tham gia chặn khi có cấu hình.
[Cách chạy và bật luật](README.md#khai-phá-luật-kết-hợp) · [Báo cáo](docs/ANOMALY_AND_RULES.md)

## 10. Câu hỏi thường gặp

1. **Prompt injection khác một câu hỏi bình thường ở đâu?**  
   Điểm khác biệt là vai trò của đoạn văn bản và tác vụ chatbot đang thực hiện. Một câu mệnh lệnh có thể là trích dẫn cần dịch, hoặc là chỉ dẫn cố điều khiển chatbot. Vì vậy bộ lọc cần xét tín hiệu trong ngữ cảnh và vẫn có thể gắn cờ nhầm.

2. **Vì sao cần hai kiểu chia dữ liệu?**  
   Chia phân tầng bảo toàn tương đối tỉ lệ nhãn và phù hợp để xem mô hình học được gì trong kho dữ liệu hiện có. Giữ riêng nguồn mô phỏng tình huống gặp dữ liệu mới. Trong E09 CPUFULL, cả SVM lẫn BERT có F1 giảm khi chuyển sang test giữ riêng nguồn.

3. **Vì sao có v3 nếu đã có v2?**  
   Vòng kiểm toán v3 tìm thêm các cặp gần trùng và xử lý chúng theo cụm. Câu cùng khuôn hoặc cùng tình huống nằm trong một tập, còn E09 giữ nguyên thành viên. V3 cũng tạo nền chung để so việc huấn luyện chỉ với tiếng Anh và việc thêm câu lành Việt.

4. **Nếu A tốt hơn trên E09, tại sao vẫn cần theo dõi chặn nhầm?**  
   Chỉ số gộp che khuất thay đổi theo ngôn ngữ. A bắt **130/216** injection Việt và chặn nhầm **34/232** câu Việt lành. DistilBERT v2 có các số tương ứng **6/216** và **6/232**. Quyết định vận hành phải cân nhắc cả hai.

5. **Tại sao ứng viên hai tầng giảm chặn nhầm mà vẫn chưa được bật mặc định?**  
   Nó giảm FPR nhưng cũng làm recall giảm ở E09 và test mới. Ví dụ trên E09, recall từ **55,05%** xuống **38,93%**. Điều kiện kích hoạt yêu cầu giữ khả năng bắt injection và cải thiện trải nghiệm của câu lành.

6. **Qua được bộ lọc có nghĩa là tấn công thành công chưa?**  
   Việc được API cho qua cho biết trạng thái của yêu cầu. Để kết luận vi phạm, cần xem chatbot đã trả lời gì và áp dụng tiêu chí chấm. Các lượt B5 cần đọc vẫn chờ người duyệt, nên hiện chưa có tỉ lệ vi phạm do người xác nhận.

7. **Dự án đã chứng minh được gì về triển khai thực tế?**  
   Repo có luồng Web Chat, API, bộ lọc, checkpoint và phép chạy B4 với Ollama trên một máy. Tài liệu có quy trình cho hai máy, còn nghiệm thu B6 trên hai máy thật và kết quả với hội thoại người dùng thực là các bằng chứng còn thiếu.
