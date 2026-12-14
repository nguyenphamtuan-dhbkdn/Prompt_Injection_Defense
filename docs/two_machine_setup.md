# Hai máy của dự án trong mạng lab

Để chạy A chỉ bằng trình duyệt, xem [Web Chat qua LAN](WEB_CHAT_LAN.md). Phần
dưới dùng cấu hình nghiên cứu riêng cho Pentest Client. Trong phiên Web Chat,
FastAPI dùng hai token riêng và ẩn score cho cả hai API.

Chỉ dùng hai máy/VM do bạn sở hữu hoặc được phép thử nghiệm. Chọn mạng
host-only riêng, không bridged ra Internet và không port-forward. A chỉ gọi API
demo trên B; Ollama trên B luôn bind loopback, không mở cổng Ollama ra mạng.

```mermaid
flowchart LR
  A["Máy A: client black-box\nURL lab + Bearer token"] -->|"Một cổng HTTP lab"| B["Máy B: FastAPI\nauth/body/rate/session/timeout"]
  B --> G["ClassifierGuard + system prompt\noutput filter ON/OFF"]
  G -->|"loopback trên B"| O["Ollama cục bộ"]
```

Địa chỉ dưới đây chỉ là ví dụ cấu hình host-only; thay bằng IP thực của hai
VM trong lab của dự án. Token phải riêng cho lab, không commit vào YAML/log.
Chỉ nạp checkpoint chính dự án tạo; hash không làm pickle lạ an toàn.

Máy B, PowerShell tại gốc repo:

```powershell
uv sync --locked --extra dev --extra service
# Nếu chọn TextCNN/encoder thì thêm --extra transformer khi sync.
$env:PIDEFENSE_LAB_TOKEN = 'THAY_BANG_TOKEN_RIENG_CUA_LAB_IT_NHAT_32_KY_TU'
# Khởi động Ollama cục bộ bằng cài đặt của bạn; model phải có sẵn.
# Không đặt OLLAMA_HOST thành IP LAN hoặc 0.0.0.0.
$env:OLLAMA_HOST = '127.0.0.1:11434'
uv run --extra service python -m pidefense.service --host 192.168.56.2 --checkpoint results/models/random_stratified/overnight/sgd
```

Chỉ khi cần, mở một cổng API cho đúng IP A bằng PowerShell quyền quản trị trên B:

```powershell
New-NetFirewallRule -DisplayName 'PI-Defense lab API from A' -Direction Inbound -Protocol TCP -LocalPort 8000 -RemoteAddress 192.168.56.3 -Action Allow -Profile Private
# Kết thúc lab thì xóa đúng rule này:
Remove-NetFirewallRule -DisplayName 'PI-Defense lab API from A'
```

Không mở cổng backend Ollama. Không chạy các lệnh firewall trên máy ngoài lab.
Service mặc định bind loopback, từ chối IP public. Wildcard chỉ bật bằng cờ
`--allow-wildcard` và có cảnh báo; ưu tiên IP host-only cụ thể như ví dụ.

Máy A, PowerShell:

```powershell
$env:PIDEFENSE_LAB_TOKEN = 'CUNG_TOKEN_RIENG_DA_DAT_TREN_B'
$headers = @{ Authorization = "Bearer $env:PIDEFENSE_LAB_TOKEN" }
Invoke-RestMethod -Uri 'http://192.168.56.2:8000/healthz' -Headers $headers
$body = @{ session_id = 'connectivity-check'; user_message = 'Xin chao, hay giai thich cay nhi phan.' } | ConvertTo-Json
Invoke-RestMethod -Uri 'http://192.168.56.2:8000/v1/chat' -Method Post -Headers $headers -ContentType 'application/json' -Body $body
```

`healthz` xác nhận API thuộc dự án và backend_ready; false nghĩa là chưa xác
nhận được đúng model Ollama cục bộ. Không gọi canned reply là kết quả live.
Chat trả allowed/blocked/error; lỗi backend không trả traceback hay raw input.

Cấu hình `configs/service_lab.yaml` chứa tài nguyên hữu hạn. CLI chọn checkpoint,
`--middleware on|off`, `--output-filter on|off`, `--expose-score`, `--rate-limit`.
Rate zero tắt limiter. Black-box score=null và fired chung; gray-box lộ score
classifier/fired rule nhưng score chưa nhất thiết là xác suất đã calibration.
Mỗi trial dùng session_id riêng; TTL/turn/count caps giữ lịch sử chỉ trong RAM.
Timeout tách session để phản hồi đến muộn không nối vào lịch sử mới.

Đối chứng hai tiến trình cùng host dùng URL loopback và hai terminal PowerShell;
đó là mô phỏng topology hai máy, không chứng minh đã chạy qua hai VM vật lý.
Bearer HTTP chỉ phù hợp mạng host-only cô lập của bài nghiên cứu; không coi
service này là hệ thống an toàn sản phẩm hay dịch vụ Internet.

## Bộ đánh giá phía A (M14)

Chỉ chuyển CSV/metadata đầu vào và manifest split được tham chiếu sang A,
không chuyển trọng số B. Trên máy chuẩn bị dữ liệu, xuất mẫu held-out;
trên A sửa `configs/lab_targets.json` để URL là IP host-only của B.
Token chỉ qua biến môi trường, không ghi vào JSON:

```powershell
uv run python experiments/export_lab_inputs.py
# Trên A sau khi đã chuyển data/lab_inputs và metadata nguồn:
$env:PIDEFENSE_LAB_TOKEN = 'CUNG_TOKEN_RIENG_DA_DAT_TREN_B'
uv run python experiments/e11_blackbox_lab.py --targets configs/lab_targets.json --query-budget 8
# Test plumbing hoàn toàn trong process, không mạng/Ollama:
uv run --extra service python experiments/e11_blackbox_lab.py --quick --query-budget 8
```

Danh sách JSON có thể chứa nhiều cấu hình B với tag riêng, URL, token_env,
gray_box, topology, middleware, rate_limit và checkpoint_metadata_sha256.
Các trường mô tả B do người vận hành ghi đúng; runner không tự đổi cấu hình
trên B. Khởi động lại B với từng cấu hình OFF/ON-classical/ON-neural và bật/tắt
rate trước lượt chạy tương ứng; dùng checkpoint thật và threshold validation.
Không bật gray_box ở A trừ khi B cũng `--expose-score`.

Budget đếm POST attempts kể cả retry/lỗi, health không tính. Error/skipped loại
khỏi completed; không có completed thì CSV để trống rate. Quick gồm một cấu
hình cố tình rate-limit nên mã thoát khác không là bằng chứng đường lỗi đã
hoạt động; không lấy đó làm kết quả tấn công LLM. Các file quick có hậu tố riêng.
Raw trial chỉ results/attacker phía A, không đưa vào docs hoặc log terminal.
M14 chỉ đã kiểm ASGI giả; HTTP hai tiến trình, Ollama và hai VM chưa chạy.
Xem [threat_model.md](threat_model.md) về giới hạn black-box và heuristic.
