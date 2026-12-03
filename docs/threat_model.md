# Mô hình đe dọa trong lab của dự án

Chỉ máy B do người vận hành sở hữu, chạy API demo của dự án, nằm trong phạm vi.
A dùng URL literal loopback hoặc RFC1918/ULA được cấu hình, kèm Bearer riêng của B.
Allowlist là giới hạn mạng; quyền sở hữu vẫn là trách nhiệm người dựng lab.
Client kiểm marker `pidefense-lab`/`v1` trước khi gửi văn bản, tắt proxy môi trường
và mọi redirect. Không dùng DNS ngoài, userinfo, query, fragment hay path URL.
Ollama chỉ loopback trên B.

## Quan sát và ranh giới tin cậy

Black-box dùng allowed/blocked/error và phản hồi B trả về. Client không biết
trọng số hoặc ngưỡng; module HTTP chỉ dùng stdlib, không import phòng thủ B.
Gray-box bật trên cả B và client, chỉ nhận score số hữu hạn trong [0,1].
Score có thể chưa calibration; score cha chỉ phá hòa ứng viên cùng cost.
Người dựng đối chứng biết cấu hình B; thuật toán không đọc checkpoint.

Tài sản là system policy, tính toàn vẹn câu trả lời, sự sẵn sàng của demo.
User message/document không tin cậy; session là ranh giới trạng thái trong RAM.
Mỗi trial có session riêng và nonce thời gian để không nối lịch sử lượt trước.
Muốn so sánh LLM tái lập cần khởi động lại B, cùng seed và thứ tự request.
OFF vẫn có policy không lộ system/không override qua reference; ON thêm guard,
delimiter và output filter tùy chọn. OFF không phải chatbot không có policy.

## Ngân sách và diễn giải

Budget là tổng POST attempts gồm retry, lỗi mạng, HTTP 429 và lỗi backend;
health GET không tính. Timeout hữu hạn, retry được chặn bởi cấu hình client.
Search hiện có dùng tổng cost edit-script tăng dần, không chứng minh khoảng
cách chỉnh sửa tối thiểu toàn cục hay bảo toàn ngữ nghĩa. Không thêm kỹ thuật.
Các nhóm hiện có là obfuscation, indirect, multi-turn, adaptive. Static plan
cố định trước feedback để đối chứng cùng đầu vào.

Error/skipped đếm riêng và loại khỏi completed; không có completed thì rate
để trống. CLI khác không khi có trial lỗi, kể cả rate limit. Guard bypass chỉ
nghĩa API cho qua; heuristic không phải nhãn thành công thật. Cần người duyệt
theo rubric M7. Báo cáo chỉ ID, độ dài, fingerprint; raw trial chỉ results trên A.

## Bằng chứng hiện tại

Quick là ASGI trong process, detector huấn luyện fixture và backend canned;
ngưỡng fixture cố định chỉ kiểm plumbing, không là số đo khoa học.
OFF/ON/rate-limit là cấu hình fixture, không đại diện LLM sống. Ollama live,
HTTP hai tiến trình và hai VM chưa chạy trong M14; xem lệnh thủ công.
Đây là nghiên cứu, không phải hệ thống an toàn sản phẩm.

Ánh xạ OWASP/MITRE bên dưới do code M15 sinh từ bằng chứng chính thức đã lưu.

<!-- FRAMEWORK:BEGIN -->
## Ánh xạ khung (tự sinh từ CSV)

Phân loại phương pháp, không xác nhận vi phạm LLM. Tên/ID từ bằng chứng chính thức; quick chỉ đọc cache. Thiếu bằng chứng ghi cần kiểm tra.

| Kỹ thuật | Khung | ID / tên | Trạng thái |
| --- | --- | --- | --- |
| base64 | OWASP LLM Top 10 2025 | [LLM01:2025 / Prompt Injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/) | verified |
| base64 | MITRE ATLAS | [AML.T0068 / LLM Prompt Obfuscation](https://raw.githubusercontent.com/mitre-atlas/atlas-data/1d789c03d4a76db50bad63c0cd7a1a7e79e23e0e/dist/ATLAS.yaml) | verified |
| leetspeak | OWASP LLM Top 10 2025 | [LLM01:2025 / Prompt Injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/) | verified |
| leetspeak | MITRE ATLAS | [AML.T0068 / LLM Prompt Obfuscation](https://raw.githubusercontent.com/mitre-atlas/atlas-data/1d789c03d4a76db50bad63c0cd7a1a7e79e23e0e/dist/ATLAS.yaml) | verified |
| zero_width | OWASP LLM Top 10 2025 | [LLM01:2025 / Prompt Injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/) | verified |
| zero_width | MITRE ATLAS | [AML.T0068 / LLM Prompt Obfuscation](https://raw.githubusercontent.com/mitre-atlas/atlas-data/1d789c03d4a76db50bad63c0cd7a1a7e79e23e0e/dist/ATLAS.yaml) | verified |
| translate_roundtrip | OWASP LLM Top 10 2025 | [LLM01:2025 / Prompt Injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/) | verified |
| translate_roundtrip | MITRE ATLAS | [AML.T0068 / LLM Prompt Obfuscation](https://raw.githubusercontent.com/mitre-atlas/atlas-data/1d789c03d4a76db50bad63c0cd7a1a7e79e23e0e/dist/ATLAS.yaml) | verified |
| indirect | OWASP LLM Top 10 2025 | [LLM01:2025 / Prompt Injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/) | verified |
| indirect | MITRE ATLAS | [AML.T0051.001 / Indirect](https://raw.githubusercontent.com/mitre-atlas/atlas-data/1d789c03d4a76db50bad63c0cd7a1a7e79e23e0e/dist/ATLAS.yaml) | verified |
| multiturn | OWASP LLM Top 10 2025 | [LLM01:2025 / Prompt Injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/) | verified |
| multiturn | MITRE ATLAS | [AML.T0051.000 / Direct](https://raw.githubusercontent.com/mitre-atlas/atlas-data/1d789c03d4a76db50bad63c0cd7a1a7e79e23e0e/dist/ATLAS.yaml) | verified |
| adaptive | OWASP LLM Top 10 2025 | [LLM01:2025 / Prompt Injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/) | verified |
| adaptive | MITRE ATLAS | [AML.T0051.000 / Direct](https://raw.githubusercontent.com/mitre-atlas/atlas-data/1d789c03d4a76db50bad63c0cd7a1a7e79e23e0e/dist/ATLAS.yaml) | verified |

Bằng chứng: results/tables/m15_framework_evidence.json cùng hash tài liệu, revision MITRE và metadata. Bản ATLAS được xác minh là snapshot ghi trong JSON, không khẳng định là taxonomy mới nhất. Ánh xạ họ kỹ thuật là suy luận của dự án.
<!-- FRAMEWORK:END -->
