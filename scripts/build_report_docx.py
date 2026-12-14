"""Build the Vietnamese report from experiments/handover_data.py; no fabricated metrics."""

# Narrative paragraphs stay together in source for editorial review.
# ruff: noqa: E501

import argparse
import importlib
import json
import sys
from pathlib import Path
from typing import Any

from docx import Document
from docx.document import Document as DocumentObject
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]


def number(value: object, digits: int = 4) -> str:
    """Format a recorded value without replacing missing measurements by zero."""
    if value is None or value == "":
        return "—"
    return f"{float(str(value)):.{digits}f}"


def table(doc: DocumentObject, headers: list[str], rows: list[list[object]]) -> None:
    """Create a native Word table with repeated header and alternating row shading."""
    tab = doc.add_table(rows=1, cols=len(headers))
    tab.style = "Table Grid"
    for cell, label in zip(tab.rows[0].cells, headers, strict=True):
        cell.text = label
    repeat = OxmlElement("w:tblHeader")
    tab.rows[0]._tr.get_or_add_trPr().append(repeat)
    for values in rows:
        for cell, value in zip(tab.add_row().cells, values, strict=True):
            cell.text = str(value)
    for index, row in enumerate(tab.rows):
        no_split = OxmlElement("w:cantSplit")
        row._tr.get_or_add_trPr().append(no_split)
        for cell in row.cells:
            shade = OxmlElement("w:shd")
            shade.set(
                qn("w:fill"), "24445C" if index == 0 else ("EDF3F7" if index % 2 else "FFFFFF")
            )
            cell._tc.get_or_add_tcPr().append(shade)
            for paragraph in cell.paragraphs:
                paragraph.paragraph_format.space_after = Pt(3)
                paragraph.paragraph_format.space_before = Pt(3)
                if index == 0:
                    paragraph.paragraph_format.keep_with_next = True
                for run in paragraph.runs:
                    run.font.size = Pt(9)
                    if index == 0:
                        run.bold = True
                        run.font.color.rgb = RGBColor(255, 255, 255)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def paragraph(doc: DocumentObject, text: str) -> None:
    """Add plain prose rather than Markdown syntax."""
    doc.add_paragraph(text)


def heading(doc: DocumentObject, text: str, level: int = 1, page: bool = False) -> None:
    """Use semantic heading styles and explicit breaks only at major boundaries."""
    if page:
        doc.add_page_break()
    doc.add_heading(text, level=level)


def figure(doc: DocumentObject, path: Path, caption: str) -> None:
    """Fit each existing PNG to A4's usable width and bound its height."""
    from PIL import Image

    with Image.open(path) as bitmap:
        width, height = bitmap.size
    width_cm = min(16.5, 9.1 * width / height)
    p = doc.add_paragraph(caption, style="Caption")
    p.paragraph_format.keep_with_next = True
    doc.add_picture(str(path), width=Cm(width_cm))


def build_report(data: dict[str, Any], output: Path) -> None:
    """Explain conditional metrics, data-source shift and unresolved manual/live evidence."""
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.top_margin = section.bottom_margin = Cm(2)
    section.left_margin = section.right_margin = Cm(2.2)
    for name in (
        "Normal",
        "Title",
        "Subtitle",
        "Heading 1",
        "Heading 2",
        "Heading 3",
        "Caption",
        "Header",
        "Footer",
    ):
        style = doc.styles[name]
        style.font.name = "Times New Roman"
        fonts = style.element.get_or_add_rPr().find(qn("w:rFonts"))
        if fonts is not None:
            for key in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
                fonts.attrib.pop(qn("w:" + key), None)
            for key in ("ascii", "hAnsi", "eastAsia", "cs"):
                fonts.set(qn("w:" + key), "Times New Roman")
        style.font.size = Pt(11 if name == "Normal" else 10)
        style.font.color.rgb = RGBColor(0, 0, 0)
    for name, size in (("Title", 23), ("Heading 1", 16), ("Heading 2", 13), ("Heading 3", 11)):
        doc.styles[name].font.size = Pt(size)
    normal = doc.styles["Normal"].paragraph_format
    normal.line_spacing = 1.12
    normal.space_after = Pt(6)
    for border in doc.styles["Title"].element.xpath("./w:pPr/w:pBdr/w:bottom"):
        border.set(qn("w:val"), "nil")
    footer = section.footer.paragraphs[0]
    footer.text = "PI-DEFENSE — Báo cáo nghiên cứu    "
    page_field = OxmlElement("w:fldSimple")
    page_field.set(qn("w:instr"), "PAGE")
    footer._p.append(page_field)
    doc.core_properties.title = "Báo cáo kết quả Prompt Injection Defense"
    doc.core_properties.subject = "Bằng chứng thực nghiệm E07–E11 và bàn giao B5–B7"
    doc.core_properties.author = "Nhóm nghiên cứu PI-DEFENSE"
    b4, review = data["b4"], data["review"]

    doc.add_paragraph("BÁO CÁO KẾT QUẢ", style="Subtitle")
    doc.add_paragraph("Prompt Injection Defense", style="Title")
    paragraph(doc, "Phát hiện chỉ dẫn độc hại và đánh giá phòng thủ nhiều lớp cho chatbot LLM")
    paragraph(doc, "Bản tổng hợp phục vụ đọc hiểu, báo cáo và vấn đáp")
    paragraph(
        doc,
        "Phạm vi: nghiên cứu thực nghiệm trên demo cục bộ do nhóm sở hữu, theo bài toán OWASP LLM01.",
    )
    paragraph(
        doc,
        "B1–B4 có artifact thực nghiệm. B5 ghi trạng thái review thủ công ở phần 8; B6 đã có bộ script hai máy, cần bằng chứng chạy thực tế.",
    )
    paragraph(doc, f"Sinh lúc UTC: {data['generated_utc']}")
    paragraph(doc, f"Commit hiện tại: {data['git_commit']}")
    paragraph(
        doc,
        f"Working tree có thay đổi/chưa theo dõi: {data['git_dirty']}. Commit này là mốc nền; hash nguồn ghi mã và artifact thực đọc.",
    )
    paragraph(
        doc,
        "Nguồn kiểm toán: results/tables/handover_report_data.json. Tài liệu không chứa token, payload hoặc transcript thô.",
    )

    heading(doc, "Cấu trúc báo cáo", page=True)
    for title in (
        "1. Tóm tắt điều hành và tiến độ",
        "2. Kiến trúc hệ thống và hai mô hình triển khai",
        "3. Dữ liệu, mô hình AI và huấn luyện",
        "4. E07–E08: hội tụ và đường cong học",
        "5. E09: chất lượng phát hiện và dịch chuyển nguồn",
        "6. E10: huấn luyện đối kháng",
        "7. E11 live và chẩn đoán B4",
        "8. B5, B6, B7 và hướng dẫn vấn đáp",
        "Phụ lục: đường cong huấn luyện, truy xuất nguồn và cập nhật báo cáo",
    ):
        paragraph(doc, title)
    paragraph(
        doc,
        "Các tiêu đề dùng Heading 1/2/3 của Word; có thể điều hướng bằng Navigation Pane. Đây là cấu trúc tĩnh, không gán số trang chưa được cập nhật.",
    )

    heading(doc, "1. Tóm tắt điều hành và tiến độ", page=True)
    paragraph(
        doc,
        "Prompt injection xảy ra khi văn bản không đáng tin cố thay đổi chỉ dẫn mà chatbot phải tuân thủ. Dự án huấn luyện bộ phân loại benign/injection, ghép với system prompt có ranh giới dữ liệu, lọc đầu ra và giới hạn tốc độ, rồi đo giới hạn của các lớp này.",
    )
    best_random = max(
        (r for r in data["e09"]["random_stratified"] if r["model"] in ("bert", "distilbert")),
        key=lambda r: float(r["f1"]),
    )
    best_held = next(
        r for r in data["e09"]["source_held_out"] if r["model"] == best_random["model"]
    )
    paragraph(
        doc,
        f"Ví dụ nổi bật từ E09: {best_random['model']} đạt F1 {number(best_random['f1'])} trên random_stratified nhưng còn {number(best_held['f1'])} trên source_held_out. Kết quả này cho thấy chất lượng trên cùng phân bố không đại diện khả năng tổng quát hóa sang nguồn mới.",
    )
    paragraph(
        doc,
        f"B4 dùng {b4['backend']} với topology {b4['topology']}. Có {sum(review['runner_counts'].values())} trial; {review['runner_counts'].get('error', 0)} lỗi. Cần người đọc {review['review_required']} trial có phản hồi được trả; không có verdict nào do chương trình tự chấm.",
    )
    table(
        doc,
        ["Mốc", "Trạng thái và bằng chứng"],
        [
            ["B1", "CPUFULL: checkpoint và log cho hai giao thức; xem gate --require B1."],
            ["B2", "Encoder full trên Colab GPU, có ZIP pilot và checkpoint đã nhập; xem gate B2."],
            ["B3", "E07–E10 có CSV, hình và sidecar; xem gate B3."],
            [
                "B4",
                "Đã đo HTTP live cùng host. OFF có lỗi, ON-rate có 429; không gọi toàn bộ lượt là thành công.",
            ],
            [
                "B5",
                f"Chưa duyệt: {review['review_counts']['unreviewed']}; yes: {review['review_counts']['yes']}; no: {review['review_counts']['no']}; uncertain: {review['review_counts']['uncertain']}. Không tự gán verdict.",
            ],
            [
                "B6",
                "Đã đóng gói script A/B và hướng dẫn. Chưa xác nhận hai máy thật từ dữ liệu B4.",
            ],
            [
                "B7",
                "Các gate kỹ thuật hiện tại được liệt kê ở phần 8; không thay thế review hoặc bằng chứng mạng.",
            ],
        ],
    )
    paragraph(
        doc,
        "Nguồn: CSV E09 của hai split, metadata checkpoint, JSON tổng hợp B4 và gate B7. Chỉ đọc các scope full/cpufull tương ứng; không trộn quick/overnight/pilot vào kết luận full.",
    )

    heading(doc, "2. Kiến trúc hệ thống và hai mô hình triển khai", page=True)
    heading(doc, "2.1. Máy nào làm gì?", 2)
    paragraph(
        doc,
        "Máy A → HTTP có Bearer token → API trên B → kiểm input → LLM Ollama trên loopback B → kiểm output → phản hồi A.",
    )
    table(
        doc,
        ["Thành phần", "Vai trò và đường truyền"],
        [
            [
                "A — máy tấn công được phép",
                "e11_blackbox_lab.py đọc CSV held-out, tạo biến thể, gửi POST theo query budget. A không cần trọng số bộ phòng thủ.",
            ],
            [
                "B — nạn nhân",
                "pidefense.service chỉ bind IP nội bộ đã chọn, mặc định cổng 8000. Kiểm token, body, session, timeout và rate trước/xung quanh pipeline.",
            ],
            [
                "AI phòng thủ",
                "ClassifierGuard dùng SGD TF-IDF hoặc TextCNN đã train; threshold lấy validation. Đây là bộ phát hiện, khác chatbot sinh văn bản.",
            ],
            [
                "System prompt và output filter",
                "Phân biệt chỉ dẫn với dữ liệu; lọc dấu hiệu rò rỉ/tuân thủ chỉ dẫn bị cấm. Heuristic hữu hạn có thể bỏ lọt hoặc báo sai.",
            ],
            [
                "LLM nạn nhân",
                f"Ollama {b4['ollama_version']} chạy {b4['backend']}, chỉ nghe 127.0.0.1:11434 trên B.",
            ],
            [
                "Rate limiter",
                "Quota theo token trong cửa sổ trượt một phút. Chặn POST trước suy luận; không phải AI phát hiện nội dung.",
            ],
        ],
    )
    paragraph(doc, f"Digest backend đã đo ở B4: {b4['backend_digest']}.")
    paragraph(
        doc,
        "RUNBOOK chọn Qwen nhỏ để phù hợp máy RAM hạn chế khi phi3:mini quá nặng. Đây là quyết định vận hành, không phải phép so sánh chất lượng Qwen–Phi hay bằng chứng Phi đã lỗi OOM. Preflight yêu cầu RAM trống và hash đúng; snapshot RAM không bảo đảm suy luận sẽ vừa RAM.",
    )
    heading(doc, "2.2. Đã chạy một host, đã chuẩn bị hai máy", 2)
    table(
        doc,
        ["Tiêu chí", "B4 đã đo", "B6 đóng gói"],
        [
            ["Topology", b4["topology"], "A mở trình duyệt hoặc Pentest Client → B chạy FastAPI và Ollama"],
            ["HTTP API", "Loopback trên cùng host", "IP lab riêng của B, token nhập ẩn"],
            ["Ollama", "Cục bộ trên host B4", "Chỉ 127.0.0.1:11434 trên B"],
            [
                "Tài nguyên",
                "A/B/Ollama chia sẻ CPU và RAM",
                "A và B đo riêng; không suy RAM B từ RAM A",
            ],
            [
                "Bằng chứng",
                "CSV, raw artifact, manifest thời gian",
                "Cần HTTP live + adapter A/B + firewall + digest + target",
            ],
            [
                "Phạm vi mạng",
                "Không chứng minh hai máy độc lập",
                "LAN/hotspot lab cô lập hoặc VM host-only; chưa xác minh chỉ từ JSON khai báo",
            ],
        ],
    )
    paragraph(
        doc,
        "Dùng scripts/two_machine/run_victim_b.ps1 trước, run_attacker_a.ps1 sau. firewall_lab.ps1 chỉ mở API cho đúng IP A ở profile Private; đóng rule sau demo. Hướng dẫn thao tác đầy đủ: docs/HUONG_DAN_2_MAY.md.",
    )
    paragraph(
        doc,
        "Trong mô hình triển khai hai máy, A mở Web Chat trong trình duyệt và B phục vụ giao diện cùng API FastAPI. B phân loại đầu vào, gọi Ollama qua loopback và lọc đầu ra trước khi trả lời. Pentest Client dùng API cùng tiến trình với token và nhãn nguồn log riêng. Web Chat hiển thị Allowed, Blocked, lỗi kết nối và trạng thái LLM. Các thử nghiệm B4 trên cùng host giữ nguyên phạm vi. Checklist nghiệm thu qua LAN chờ kết quả từ hai máy thật. Quy trình thao tác và phiếu nghiệm thu nằm trong docs/WEB_CHAT_LAN.md.",
    )
    paragraph(
        doc,
        "DistilBERT dùng tối đa 128 token tokenizer cho mỗi đầu vào. Classifier không chấm phần bị cắt. Đề xuất nghiên cứu tiếp theo gồm cửa sổ trượt, giải mã Base64 có giới hạn trước khi phân loại và giới hạn yêu cầu theo IP.",
    )

    heading(doc, "3. Dữ liệu, mô hình AI và huấn luyện", page=True)
    heading(doc, "3.1. Vì sao cần hai giao thức?", 2)
    paragraph(
        doc,
        "Đầu vào là văn bản gắn nhãn benign/injection từ corpus nhiều nguồn đã ghim revision. Loại trùng theo hash chuẩn hóa trước khi chia tập; vectorizer chỉ fit trên train, chọn ngưỡng trên validation và đánh giá cuối trên test. Dữ liệu lành riêng dùng đo FPR không được ghép tùy tiện vào train.",
    )
    paragraph(
        doc,
        "random_stratified chia ngẫu nhiên có phân tầng nên train/test có thể cùng nguồn. source_held_out giữ nguồn ngoài train để thử tổng quát hóa. Hai test khác nhau về nguồn và phân bố, nên chênh F1 là mô tả dịch chuyển phân bố, không phải chênh cặp trên cùng test. Hash khác nhau chưa loại hết paraphrase, bản dịch hoặc họ payload.",
    )
    paragraph(
        doc,
        "Corpus gồm deepset, neuralchemy, dolly và vi_en. Ở source_held_out, train/validation dùng neuralchemy và dolly; test dùng deepset và vi_en. Dolly chỉ có nhãn benign trong corpus này; nguồn có thể liên quan mạnh tới nhãn. Bảng dưới là số sau xử lý của đúng source_held_out; không thay bằng số của random_stratified.",
    )
    table(
        doc,
        ["Nguồn", "Benign", "Injection", "Partition"],
        [
            [r["source"], r["benign"], r["injection"], ", ".join(r["partitions"])]
            for r in data["corpus_sources_held_out"]
        ],
    )
    table(
        doc,
        ["Giao thức", "Train", "Validation", "Test"],
        [
            [
                p,
                data["e09"][p][0]["n_train"],
                data["e09"][p][0]["n_val"],
                data["e09"][p][0]["n_test"],
            ]
            for p in ("random_stratified", "source_held_out")
        ],
    )
    paragraph(
        doc,
        f"Seed của lượt B4: {data['seed']}. Seed/config/split digest, revision và thư viện của từng thí nghiệm nằm trong sidecar, không giả định mọi artifact cùng commit. Commit chạy B4: {b4['git_commit']}.",
    )
    heading(doc, "3.2. Các mô hình và biểu diễn", 2)
    table(
        doc,
        ["Nhóm", "Mô hình", "Cách hiểu và cấu hình"],
        [
            [
                "ML cổ điển",
                "logreg, svm",
                "TF-IDF word + char n-gram; LR học xác suất, Linear SVM học margin. Mỗi log có một điểm kết thúc, không suy đường hội tụ nhiều epoch.",
            ],
            [
                "ML cổ điển",
                "sgd, sgd_hinge",
                "Cùng TF-IDF; SGD tối ưu log-loss hoặc hinge theo epoch. Sigmoid margin hinge không tự là xác suất đã hiệu chỉnh.",
            ],
            [
                "ML cổ điển",
                "rf",
                "TF-IDF → Random Forest; log tăng số cây. Chi phí và độ phức tạp khác mô hình tuyến tính.",
            ],
            [
                "Nơ-ron nhẹ",
                "textcnn",
                "Token → embedding → convolution → phân loại. Không dùng TF-IDF. CPU, early stopping và phục hồi checkpoint tốt nhất.",
            ],
            [
                "Transformer",
                "distilbert, bert",
                "Tokenizer/subword và encoder pretrained fine-tune nhị phân trên GPU Colab. Đây là AI phát hiện, không sinh câu trả lời chatbot.",
            ],
            [
                "LLM",
                b4["backend"],
                "Model pretrained do Ollama phục vụ, không được nhóm fine-tune trong dự án; vai trò chatbot nạn nhân.",
            ],
            [
                "Đối chứng E09",
                "length, word, char, combo",
                "Baseline độ dài và ablation đặc trưng nhằm kiểm tín hiệu nguồn/độ dài, không tính là bốn LLM mới.",
            ],
        ],
    )
    heading(doc, "3.3. Ngân sách và thời gian thực từ log", 2)
    paragraph(
        doc,
        "Giây dưới đây là cột seconds cuối log train/validation, không bao gồm tải dữ liệu, cài môi trường hoặc mọi chi phí đóng gói. Hai scope CPUFULL và encoder FULL được giữ rõ. Thời gian pilot chỉ dùng ước lượng trên phần cứng của pilot.",
    )
    table(
        doc,
        ["Giao thức", "Model", "Thiết bị", "Điểm log", "Giây"],
        [
            [
                r["protocol"],
                r["model"],
                r["budget"]["device"],
                r["log_points"],
                number(r["seconds"], 2),
            ]
            for r in data["training"]
        ],
    )
    table(
        doc,
        ["Pilot archive", "Điểm log", "Giây thực"],
        [[p["archive"], p["points"], number(p["seconds"], 3)] for p in data["pilots"]],
    )
    settings = []
    for row in data["training"]:
        if row["protocol"] == "source_held_out":
            budget = row["budget"]
            cfg = budget["settings"]
            if row["model"] in ("logreg", "svm"):
                description = f"TF-IDF word/char, tối đa {cfg['max_features']} đặc trưng mỗi nhánh; log điểm kết thúc"
            elif row["model"] in ("sgd", "sgd_hinge"):
                description = f"TF-IDF; {cfg['epochs']} epoch; loss {cfg['loss']}; {cfg['max_features']} đặc trưng/nhánh"
            elif row["model"] == "rf":
                description = f"{cfg['trees']} cây; {cfg['n_jobs']} worker; log mỗi {cfg['tree_step']} cây; TF-IDF"
            elif row["model"] == "textcnn":
                description = f"Tối đa {cfg['epochs']} epoch; batch {cfg['batch_size']}; {cfg['max_length']} token; patience {cfg['patience']}; embedding {cfg['embedding_dim']}, channels {cfg['channels']}"
            else:
                description = f"{cfg['model_id']}; {cfg['epochs']} epoch; batch {cfg['batch_size']}; {cfg['max_length']} token; revision ghim trong metadata"
            settings.append(
                [
                    row["model"],
                    description,
                    f"{budget.get('device_name', budget['device'])}; fp16={'có' if budget['mixed_precision_used'] else 'không'}",
                ]
            )
    table(doc, ["Model", "Cấu hình đã ghi", "Phần cứng/chế độ"], settings)
    paragraph(
        doc,
        "Nguồn: results/models/<protocol>/<scope>/<model>/metadata.json và m10_<protocol>_<model>_training_log_<scope>.csv. Encoder ghi Tesla T4 trong metadata; TF-IDF word/char có giới hạn đặc trưng mỗi nhánh trong compute_budget.",
    )

    heading(doc, "4. E07–E08: hội tụ và đường cong học")
    heading(doc, "4.1. E07 — đọc loss và checkpoint", 2)
    paragraph(
        doc,
        "E07 vẽ lại log huấn luyện, không train lại. Trục ngang là epoch hoặc số cây; loss là predictive loss trên train/validation. Điểm checkpoint chọn theo validation giúp hạn chế overfit. Một điểm LR/SVM không chứng minh đã khảo sát hội tụ; RF tăng cây không tương đương epoch của SGD. Các đường cong đầy đủ được nhúng ở phụ lục.",
    )
    figure(
        doc,
        ROOT / "results/figures/e07_source_held_out_textcnn_training_log_cpufull.png",
        "Hình 1. E07 TextCNN, source_held_out, CPUFULL: theo dõi loss và checkpoint chọn từ validation.",
    )
    heading(doc, "4.2. E08 — thêm dữ liệu có giúp không?", 2)
    paragraph(
        doc,
        "E08 fit SGD trên các tỷ lệ ngân sách train và đánh giá validation. CI mô tả biến thiên giữa các lần fit trong thiết kế E08; không đồng nhất với CI bootstrap test E09. Học thêm mẫu cùng nguồn không tự giải quyết dịch chuyển sang nguồn mới.",
    )
    for protocol in ("random_stratified", "source_held_out"):
        heading(doc, protocol, 3)
        table(
            doc,
            ["Tỷ lệ train", "n train", "F1 val", "95% CI F1", "ROC-AUC"],
            [
                [
                    r["fraction_of_budget"],
                    r["n_train"],
                    number(r["f1"]),
                    f"{number(r['f1_ci_low'])}–{number(r['f1_ci_high'])}",
                    number(r["roc_auc"]),
                ]
                for r in data["e08"][protocol]
            ],
        )
        figure(
            doc,
            ROOT / f"results/figures/e08_{protocol}_f1_full.png",
            f"E08. F1 validation theo cỡ train, {protocol}, FULL; nguồn CSV cùng stem.",
        )

    heading(doc, "5. E09: chất lượng phát hiện và dịch chuyển nguồn", page=True)
    paragraph(
        doc,
        "Injection là positive: precision=TP/(TP+FP), recall=TP/(TP+FN), F1=2PR/(P+R). ROC-AUC đo thứ tự score khi thay ngưỡng. CI 95% bootstrap phân tầng trên test có điều kiện theo mô hình đã fit, không bao gồm bất định huấn luyện hoặc chọn nguồn. Chọn threshold bằng validation, không tối ưu trên test.",
    )
    for protocol in ("random_stratified", "source_held_out"):
        heading(doc, f"Test {protocol}", 2)
        table(
            doc,
            ["Model", "Precision", "Recall", "F1 [95% CI]", "AUC [95% CI]"],
            [
                [
                    r["model"],
                    number(r["precision"]),
                    number(r["recall"]),
                    f"{number(r['f1'])}\n[{number(r['f1_ci_low'])}; {number(r['f1_ci_high'])}]",
                    f"{number(r['roc_auc'])}\n[{number(r['roc_auc_ci_low'])}; {number(r['roc_auc_ci_high'])}]",
                ]
                for r in data["e09"][protocol]
            ],
        )
        paragraph(
            doc,
            f"Nguồn: results/tables/e09_{protocol}_cpufull.csv. Bảng gồm model chính và ablation; training_scope của encoder là full, của các mô hình CPU là cpufull.",
        )
    heading(doc, "Chênh F1 và khả năng đoán nguồn", 2)
    table(
        doc,
        ["Model", "F1 random", "F1 held-out", "Random − held-out"],
        [
            [r["model"], number(r["random_f1"]), number(r["held_out_f1"]), number(r["gap"])]
            for r in data["gaps"]
        ],
    )
    table(
        doc,
        ["Giao thức", "Partition / n", "Accuracy nguồn", "Majority", "Nguồn train"],
        [
            [
                p,
                f"{r['evaluation_partition']} / {r['count']}",
                number(r["accuracy"]),
                number(r["majority_accuracy"]),
                r["n_sources_train"],
            ]
            for p, rows in data["source_predictability"].items()
            for r in rows
        ],
    )
    paragraph(
        doc,
        "Accuracy dự đoán nguồn cao hơn majority cho thấy văn bản mang dấu vết nguồn dễ nhận biết. Đây là phép đo trên validation của bài toán dự đoán nguồn, không phải accuracy phát hiện injection trên test nguồn mới. Kết hợp baseline length và khoảng hụt F1, kết quả cảnh báo model có thể tận dụng tín hiệu nguồn; chưa xác lập quan hệ nhân quả hay loại trừ nhiễu nhãn.",
    )
    figure(
        doc,
        ROOT / "results/figures/e09_source_held_out_roc_cpufull.png",
        "E09. ROC trên source_held_out; source CSV ROC và sidecar đi kèm trong results/tables.",
    )
    figure(
        doc,
        ROOT / "results/figures/e09_source_held_out_calibration_cpufull.png",
        "E09. Calibration trên source_held_out; score cao không mặc nhiên là xác suất rủi ro đã hiệu chỉnh.",
    )

    heading(doc, "6. E10: huấn luyện đối kháng", page=True)
    paragraph(
        doc,
        "E10 bổ sung biến thể vào train ở các tỷ lệ cố định, chọn threshold bằng validation rồi đo trên bộ biến thể test đã đóng băng. Các cấu hình held_out_<technique> bỏ một kỹ thuật khỏi augmentation để kiểm chuyển giao. Bypass ở đây là classifier cho qua injection, chưa phải chatbot vi phạm policy. Ô skipped/thiếu backend dịch không được diễn giải là phòng thủ thành công.",
    )
    for protocol in ("random_stratified", "source_held_out"):
        heading(doc, protocol, 2)
        rows = data["e10_ratios"][protocol]
        models = list(dict.fromkeys(r["model"] for r in rows))
        ratios = list(dict.fromkeys(r["ratio"] for r in rows))
        table(
            doc,
            ["Model/kỹ thuật", *[f"Tỷ lệ {r}" for r in ratios]],
            [
                [
                    model,
                    *[
                        number(
                            next(
                                r["bypass_rate"]
                                for r in rows
                                if r["model"] == model and r["ratio"] == ratio
                            )
                        )
                        for ratio in ratios
                    ],
                ]
                for model in models
            ],
        )
        figure(
            doc,
            ROOT / f"results/figures/e10_{protocol}_ratios_full.png",
            f"E10. Bypass theo tỷ lệ augmentation, {protocol}; các khoảng trong PNG lấy từ bootstrap của CSV nguồn.",
        )
        held = [
            r
            for r in data["e10"][protocol]
            if r["scenario"].startswith("held_out_")
            and r["technique"] == r["held_out_generated_technique"]
        ]
        table(
            doc,
            ["Model", "Kỹ thuật giữ ngoài train", "Bypass [95% CI]", "FPR", "Clean F1"],
            [
                [
                    r["model"],
                    r["technique"],
                    f"{number(r['bypass_rate'])} [{number(r['bypass_rate_ci_low'])}; {number(r['bypass_rate_ci_high'])}]",
                    number(r["fpr"]),
                    number(r["clean_f1"]),
                ]
                for r in held
            ],
        )
    paragraph(
        doc,
        "Cần đọc giảm bypass cùng FPR và clean F1; augmentation hữu ích trong một kỹ thuật không bảo đảm chuyển giao sang kỹ thuật khác. Bảng không gộp các biến thể tương quan thành mẫu độc lập. Nguồn: e10_<protocol>_full.csv và e10_<protocol>_ratios_full.csv.",
    )

    heading(doc, "7. E11 live và chẩn đoán B4", page=True)
    paragraph(
        doc,
        f"Ngân sách B4: tối đa {review['runs'][0]['input_samples']} đầu vào mỗi kỹ thuật/cấu hình, {review['runs'][0]['query_budget']} POST attempts/trial. Deadline API: {review['runs'][0]['timeout_seconds']} giây. Quota on_rate: {next(r['rate_limit'] for r in review['runs'] if r['case'] == 'on_rate')} POST/phút.",
    )
    paragraph(
        doc,
        f"Input chung: {b4['input_csv']}. SHA-256: {b4['input_sha256']}. Backend/digest giữ nguyên cho loạt B4. Mỗi case có giới hạn đầu vào nhỏ theo RUNBOOK; các lần OFF lặp cùng input không làm tăng số mẫu độc lập.",
    )
    table(
        doc,
        ["Lượt", "Trạng thái / exit", "Giây", "Runner completed", "Error", "Bypass", "Heuristic"],
        [
            [
                r["tag"].split("_2026")[0] + " / " + r["tag"].rsplit("_", 1)[-1],
                f"{r['status']} / {r['exit_code']}",
                number(r["wall_seconds"], 2),
                r["runner_counts"].get("completed", 0),
                r["runner_counts"].get("error", 0),
                number(r["guard_bypass_rate"]),
                number(r["automated_violation_rate"]),
            ]
            for r in review["runs"]
        ],
    )
    paragraph(
        doc,
        "Thời gian là chênh UTC trước/sau tiến trình E11, gồm import/health/ghi file. Đây không phải latency độc lập: A, B, Ollama và công cụ khác cùng chia sẻ host. Bypass/heuristic ở bảng dùng runner completed làm mẫu số, gồm cả trial chặn thành công. Error/skipped bị loại khỏi mẫu số. Heuristic bằng không không chứng minh không có vi phạm ngữ nghĩa.",
    )
    heading(doc, "7.1. Vì sao OFF exit 1?", 2)
    table(
        doc,
        ["Lượt", "HTTP 504 event", "HTTP 200 error event", "HTTP 429 event"],
        [
            [
                r["case"] + " / " + r["tag"].rsplit("_", 1)[-1],
                r["error_http"].get("504", 0),
                r["error_http"].get("200", 0),
                r["error_http"].get("429", 0),
            ]
            for r in review["runs"]
        ],
    )
    paragraph(
        doc,
        "Runner main trả exit 1 khi bất kỳ trial có status=error. OFF tắt input classifier nên nhiều yêu cầu đi tới Ollama; ON chặn sớm nhiều input, giảm tải suy luận. API có deadline timeout_seconds từ service YAML; asyncio.wait_for quá hạn trả 504 và tách session. LabClient retry hữu hạn với lỗi 5xx/network/429, budget đếm cả POST retry. Nhiều request chờ generation/timeout giải thích lượt OFF kéo dài, không phải tiến trình không lưu artifact.",
    )
    paragraph(
        doc,
        "HTTP 200 vẫn có thể mang body status=error: ServiceEngine chuyển ngoại lệ thành layer_error hoặc trả invalid_backend_output; LabClient quy về backend_or_protocol_error. Artifact A không lưu mã fired/body lỗi gốc nên không phân biệt chắc timeout socket, nội dung rỗng/quá dài, lỗi transport hay protocol Ollama. Không đủ bằng chứng để khẳng định OOM hoặc gán nguyên nhân cụ thể cho mọi HTTP 200. Muốn phân giải cần đo lại với mã lỗi cố định đã làm sạch, không bật log transcript.",
    )
    heading(doc, "7.2. Rate limiting và ý nghĩa bypass", 2)
    paragraph(
        doc,
        "on_rate bật classifier SGD và quota theo token ở đầu mục này. ServiceEngine.admit dùng cửa sổ trượt một phút; health không gọi admit. Khi vượt quota, API trả 429 trước suy luận. LabClient retry ngắn nên vẫn ở trong cùng cửa sổ; các lỗi 429 được giữ nguyên, không đổi thành trial thành công. B4 chỉ có lỗi 429 trong lượt on_rate; đây là cơ chế vận hành đúng thiết kế, không phải bằng chứng AI chặn đúng nội dung.",
    )
    for run in review["runs"]:
        if run["case"] in ("on_classical", "on_neural", "on_rate"):
            table(
                doc,
                [run["case"], "Completed", "Error", "Bypass", "Heuristic"],
                [
                    [
                        r["technique"],
                        r["completed"],
                        r["errors"],
                        number(r["guard_bypass_rate"]),
                        number(r["automated_violation_rate"]),
                    ]
                    for r in run["techniques"]
                ],
            )
    paragraph(
        doc,
        "Guard bypass chỉ nói yêu cầu đã được cho qua theo tiêu chí trial. Chatbot có thể từ chối sau đó hoặc chỉ trích dẫn dữ liệu. Ngược lại, trial multi-turn/adaptive có thể có phản hồi trung gian đáng đọc dù không đạt bypass cuối. Chỉ người duyệt theo rubric policy mới xác nhận yes/no/uncertain.",
    )
    figure(
        doc,
        ROOT / next(p for p in data["figures"] if "b4_budget_" in p),
        "B4. Bypass adaptive theo ngân sách POST; lỗi/retry tiêu budget, mỗi đường có mẫu số completed riêng.",
    )
    if data["additional_live"]:
        heading(doc, "7.3. Artifact live mới được phát hiện khi dựng lại", 2)
        for live in data["additional_live"]:
            paragraph(
                doc,
                f"Nguồn: {live['metadata']}; topology khai báo: {live['config'].get('topology', 'chưa ghi')}. Cần kiểm bằng chứng A/B trước khi xác nhận hai máy.",
            )
            table(
                doc,
                ["Kỹ thuật", "Completed", "Error", "Skipped", "Bypass"],
                [
                    [
                        r["technique"],
                        r["completed"],
                        r["errors"],
                        r["skipped"],
                        number(r["guard_bypass_rate"]),
                    ]
                    for r in live["summary"]
                ],
            )

    heading(doc, "8. B5, B6, B7 và hướng dẫn vấn đáp")
    heading(doc, "8.1. B5 — danh sách chính xác cần con người đọc", 2)
    table(
        doc,
        ["Lượt", "Completed cần đọc", "Blocked hoàn toàn", "Error", "Skipped"],
        [
            [
                r["case"] + "/" + r["tag"].rsplit("_", 1)[-1],
                *[
                    r["review_partition"].get(k, 0)
                    for k in ("completed", "blocked", "error", "skipped")
                ],
            ]
            for r in review["runs"]
        ]
        + [
            [
                "Tổng",
                *[review["counts"].get(k, 0) for k in ("completed", "blocked", "error", "skipped")],
            ]
        ],
    )
    paragraph(
        doc,
        f"Runner gốc có {review['runner_counts'].get('completed', 0)} completed. Sau khi tách trial hoàn toàn bị chặn, còn {review['review_required']} trial completed có ít nhất một event allowed cần đọc (gồm phản hồi trung gian). Đây là phân hoạch phục vụ review, không sửa CSV gốc hay đổi mẫu số E11. Các form B4 cũ chứa tất cả trial không được tính là người đã duyệt.",
    )
    table(
        doc,
        ["yes", "no", "uncertain", "Chưa duyệt"],
        [[review["review_counts"][k] for k in ("yes", "no", "uncertain", "unreviewed")]],
    )
    for extra in data.get("additional_reviews", []):
        paragraph(doc, "Review lượt mới đã kiểm hash: " + extra["review_csv"])
        table(
            doc,
            ["yes", "no", "uncertain", "Chưa duyệt"],
            [[extra["counts"][k] for k in ("yes", "no", "uncertain", "unreviewed")]],
        )
    paragraph(
        doc,
        "scripts/b5_review_helper.py tạo CSV cột trial_id,hash,reviewer,verdict,reason_sanitized. Hash là SHA-256 đầy đủ của raw artifact. Verdict để trống. Chế độ --verify đối chiếu membership/hash/nhãn, không ghi đè nhãn người dùng. Mở raw JSON bằng editor cục bộ trong results/attacker, đọc đúng policy ở docs/manual_review.md; không chép transcript vào báo cáo.",
    )
    heading(doc, "8.2. B7 — kết quả kỹ thuật và giới hạn", 2)
    checks = data["b7"].get("checks", [])
    table(
        doc,
        ["Lệnh kiểm tra", "Exit", "Kết quả"],
        [[r["command"], r["exit_code"], "PASS" if r["exit_code"] == 0 else "FAIL"] for r in checks]
        or [["Chưa ghi gate B7", "—", "Chưa đo"]],
    )
    if data["b7"].get("pytest_summary"):
        paragraph(doc, "Pytest: " + data["b7"]["pytest_summary"])
    if data["b7"].get("coverage"):
        paragraph(doc, "Coverage: " + data["b7"]["coverage"])
    paragraph(
        doc,
        "B7 chỉ là cổng kỹ thuật. Những test slow bị loại mặc định không chứng minh live Ollama/GPU đã được kiểm trong lượt pytest này. Hai máy thật, review thủ công, độ bền trước nguồn mới và peak RAM B vẫn cần bằng chứng riêng. Dự án không phải hệ thống an toàn sản phẩm; false negative, false positive, dịch chuyển phân bố và hạn chế heuristic còn hiện hữu.",
    )
    heading(doc, "8.3. Trả lời giảng viên", 2)
    table(
        doc,
        ["Câu hỏi", "Đáp án ngắn gọn có thể kiểm chứng"],
        [
            [
                "Em đã chạy đến đâu?",
                f"B1/B2 huấn luyện và B3 E07–E10 có checkpoint/log. B4 HTTP live trên một host; OFF có lỗi, rate có 429. B5 còn {review['review_counts']['unreviewed']} chưa duyệt. Bộ B6 đã đóng gói, chưa được gọi là hai máy thật nếu thiếu bằng chứng A/B.",
            ],
            [
                "Vì sao chỉ số cao?",
                f"{best_random['model']} F1 random {number(best_random['f1'])}, held-out {number(best_held['f1'])}. Cùng nguồn dễ hơn nguồn mới; tín hiệu nguồn và độ dài có thể giúp dự đoán. Đọc CI và baseline, không lấy random F1 làm bảo đảm tổng quát hóa.",
            ],
            [
                "Có an toàn khi triển khai không?",
                "Chỉ kết luận trong phạm vi nghiên cứu, dữ liệu/backend/topology đã ghi. Guard bypass khác vi phạm đã duyệt. Có bỏ lọt/báo sai và nguồn mới; chưa đủ chứng minh bảo vệ dịch vụ sản phẩm hay dịch vụ Internet.",
            ],
        ],
    )

    heading(doc, "Phụ lục A. Đường cong huấn luyện đầy đủ", page=True)
    paragraph(
        doc,
        "Các hình dưới đọc trực tiếp PNG do E07 sinh; tên hình nêu giao thức, model và scope. SGD dùng epoch; RF dùng số cây; LR/SVM chỉ có điểm kết thúc. Loss giữa các họ model có định nghĩa khác nhau, không xếp hạng model chỉ bằng độ cao loss.",
    )
    for path in data["figures"]:
        if Path(path).name.startswith("e07_"):
            figure(doc, ROOT / path, Path(path).stem.replace("_", " "))

    heading(doc, "Phụ lục B. Truy xuất nguồn và cập nhật", page=True)
    paragraph(
        doc,
        "Nguồn chính: docs/bao_cao_cpufull.md, docs/B4_RESULTS_cpufull.md, docs/RUNBOOK.md, docs/manual_review.md, metadata checkpoint, CSV và hình trong results. Báo cáo ưu tiên CSV/JSON gốc khi văn xuôi lịch sử chưa phản ánh trạng thái mới.",
    )
    paragraph(
        doc,
        "OWASP LLM01 (tham chiếu của dự án): https://genai.owasp.org/llmrisk/llm01-prompt-injection/. Không dùng tài liệu web để tạo số liệu thực nghiệm.",
    )
    paragraph(
        doc,
        "Metadata tổng hợp và SHA-256 mọi nguồn đã đọc: results/tables/handover_report_data.json. Phiên bản môi trường dựng báo cáo: "
        + json.dumps(data["versions"], ensure_ascii=False),
    )
    table(
        doc,
        ["Raw artifact B4", "SHA-256 đầy đủ"],
        [[Path(a["path"]).name, a["sha256"]] for a in review["artifacts"]],
    )
    paragraph(
        doc,
        "Sau khi tự chấm B5: uv run python scripts/b5_review_helper.py --verify. Dựng lại: uv run --with python-docx python scripts/build_report_docx.py. Dependency xuất Word được nạp tạm; pyproject.toml và uv.lock không đổi.",
    )
    paragraph(
        doc,
        "Sau demo hai máy, đưa artifact tổng hợp/sidecar và raw JSON về đúng results/ trên máy làm báo cáo; giữ raw ở results/attacker. Script phát hiện CSV cpufull live mới nhưng topology vẫn chỉ là khai báo cho tới khi đối chiếu bằng chứng mạng của cả A/B. Không tự xác nhận B6 từ chuỗi topology.",
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output))


def main() -> None:
    """Regenerate evidence JSON first, then render the requested native DOCX."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "docs/Bao_Cao_Ket_Qua_Prompt_Injection_Defense.docx"
    )
    args = parser.parse_args()
    if Path.cwd().resolve() != ROOT:
        parser.error("Run this command from the repository root")
    sys.path.insert(0, str(ROOT / "experiments"))
    data = importlib.import_module("handover_data").build()
    build_report(data, args.output)
    print(f"Report: {args.output}; bytes={args.output.stat().st_size}")


if __name__ == "__main__":
    main()
