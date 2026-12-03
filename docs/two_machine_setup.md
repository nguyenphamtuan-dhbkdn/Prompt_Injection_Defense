# Hai máy của dự án trong mạng lab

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
