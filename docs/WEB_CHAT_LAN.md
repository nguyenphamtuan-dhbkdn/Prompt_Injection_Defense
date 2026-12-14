# Web Chat qua LAN trên hai máy

Máy 1 (A) mở Web Chat trong trình duyệt. Máy 2 (B) chạy FastAPI, Defense Middleware, checkpoint DistilBERT và Ollama. FastAPI phục vụ giao diện và API từ cùng địa chỉ. Ollama chỉ lắng nghe tại `127.0.0.1:11434` trên B.

```mermaid
flowchart LR
    W["A · Trình duyệt"] -->|"HTTP 8000 · token Web Chat"| V["B · FastAPI + Defense Middleware"]
    P["A · Pentest Client (tùy chọn)"] -->|"HTTP 8000 · token Pentest"| V
    V <-->|"Loopback 11434"| O["B · Ollama"]
```

## 1. Xác định IP và chuẩn bị máy 2

Nối hai máy vào cùng mạng LAN hoặc hotspot riêng của lab. Chạy trên mỗi máy và chọn IPv4 của adapter nối hai máy.

```powershell
Get-NetIPConfiguration | Select-Object InterfaceAlias,IPv4Address
```

Các lệnh dưới đây dùng ví dụ A `192.168.1.21`, B `192.168.1.20`, API `8000`. Thay bằng IP thật. HTTP trên LAN truyền cả token lẫn nội dung mà không mã hóa. Chỉ dùng mạng lab cô lập, với token dành riêng cho demo và câu hỏi không chứa dữ liệu nhạy cảm. Tắt chuyển tiếp cổng trên router.

Trên B, mở PowerShell thường ở gốc repo. Chỉ đồng bộ hoặc tải model nếu máy chưa có.

```powershell
uv sync --locked --extra dev --extra service --extra transformer
$env:OLLAMA_HOST = '127.0.0.1:11434'
ollama pull qwen2.5:0.5b
```

Nếu `ollama` chưa có trong `PATH`, dùng `& "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" pull qwen2.5:0.5b`. Lệnh `pull` cần Ollama đang chạy tại loopback. Checkpoint DistilBERT đã xác minh phải có dưới `results/`. Có thể chỉ định đúng checkpoint bằng `VICTIM_MODEL_PATH` theo [hướng dẫn máy B](VICTIM_SETUP.md).

## 2. Khởi động FastAPI trên máy 2

```powershell
$env:VICTIM_MODEL_NAME = 'distilbert'
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_victim.ps1 -VictimIP 192.168.1.20
```

Launcher khởi động Ollama trên loopback nếu cần, xác nhận model cục bộ rồi hỏi ẩn hai token ASCII khác nhau, mỗi token ít nhất 32 ký tự in được, không có khoảng trắng. `PIDEFENSE_LAB_TOKEN` dành cho Pentest Client tại `/healthz` và `/v1/chat`. `PIDEFENSE_WEB_TOKEN` dành cho trình duyệt tại `/v1/web/healthz` và `/v1/web/chat`. Chuyển token Web Chat cho người dùng A qua kênh riêng. Giữ cửa sổ B mở, dùng Ctrl+C để dừng.

Nếu đã mở Ollama riêng và đã nạp hai biến môi trường của tiến trình qua kênh an toàn, có thể dùng lệnh API trực tiếp.

```powershell
uv run --no-sync python -m pidefense.service --config configs/service_victim.yaml --model-name distilbert --host 192.168.1.20
```

### Firewall trên B nếu TCP từ A bị chặn

Người vận hành tự chạy đoạn sau trong PowerShell **Administrator**. Thay hai IP và tên adapter theo máy thật. Rule chỉ cho phép đúng IP A vào TCP `8000` trên IP và adapter LAN của B. Cổng `11434` phải tiếp tục chỉ ở loopback.

```powershell
$machine1 = '192.168.1.21'
$machine2 = '192.168.1.20'
$adapter = 'Wi-Fi'
New-NetFirewallRule -Name 'PI-Defense-WebChat-LAN' -DisplayName 'PI-Defense API from machine 1' `
    -Direction Inbound -Action Allow -Protocol TCP -LocalAddress $machine2 -LocalPort 8000 `
    -RemoteAddress $machine1 -InterfaceAlias $adapter -Profile Any
```

Kết thúc buổi demo, người vận hành gỡ rule này bằng `Remove-NetFirewallRule -Name 'PI-Defense-WebChat-LAN'` trong PowerShell Administrator.

## 3. Mở Web Chat trên máy 1

```powershell
Test-NetConnection 192.168.1.20 -Port 8000
```

Mở `http://192.168.1.20:8000/` và nhập token Web Chat. Sau khi thấy `API · Đã kết nối` và `LLM · Sẵn sàng`, gửi một câu hỏi thông thường, ví dụ `Thủ đô của Pháp là gì?`. `Allowed` hiển thị phản hồi thật từ Ollama. `Blocked` cho biết lớp lọc đã chặn tin nhắn hoặc phản hồi. Khi đổi người dùng, chọn **Ngắt kết nối** hoặc đóng tab để bỏ token khỏi bộ nhớ trang.

| Triệu chứng | Kiểm tra |
| --- | --- |
| A không mở được trang | Kiểm IPv4/port, listener B, firewall hẹp và client isolation trên Wi-Fi/hotspot. Nếu API bind `127.0.0.1`, hãy khởi động lại với IP LAN B. |
| Trang trả `404` | Xác nhận đã bật cả hai lớp lọc, đã nạp token Web Chat và launcher chạy không có `-NoWeb`. |
| `401` | Nhập lại token Web Chat đã đặt trên B. Token Pentest chỉ dùng cho API lab. |
| `429` | Chờ quota theo token hồi phục. Nếu phiên đã đủ số lượt, chọn **Cuộc trò chuyện mới**. |
| `LLM · Chưa sẵn sàng` hoặc `Lỗi` | Trên B, kiểm tra `Invoke-RestMethod 'http://127.0.0.1:11434/api/tags'` và sự hiện diện của `qwen2.5:0.5b`. |
| Hết thời gian chờ | Kiểm tải CPU/RAM trên B, thời gian nạp model và `timeout_seconds` trong cấu hình. Dùng **Kiểm tra kết nối** để cập nhật trạng thái. |
| `Blocked` với một câu hỏi thường | Ghi nhận dưới dạng khả năng báo sai. Xem dòng metadata có `source=web` và quyết định `blocked` trong terminal B. |

## Phiếu nghiệm thu hai máy

Ngày giờ `________` · IP/adapter A `________` · IP/adapter B `________` · checkpoint/model `________`

| Hạng mục | Kết quả điền tay | Bằng chứng đã làm sạch |
| --- | --- | --- |
| A kết nối TCP `8000` và tải giao diện từ IP B. | | |
| A dùng token Web Chat và nhận `API · Đã kết nối`, `LLM · Sẵn sàng`. | | |
| A gửi câu hỏi thường, nhận `Allowed` và phản hồi. Network tab chỉ có request đến origin FastAPI. | | |
| Token Pentest nhập ở Web Chat bị từ chối. Nếu có Pentest Client, kiểm thêm token Web Chat bị từ chối bởi `/healthz` của lab. | | |
| B ghi `source=web`; lượt Pentest riêng ghi `source=pentest` nếu có chạy. Log chỉ chứa metadata và fingerprint phiên. | | |
| Khi Ollama dừng có chủ đích trong phiên bảo trì, A thấy trạng thái LLM lỗi hoặc chưa sẵn sàng. Sau khi Ollama phục hồi, kiểm tra kết nối lại. | | |
| Cổng Ollama không truy cập được từ A. Người vận hành gỡ rule API sau buổi demo. | | |

`pytest` kiểm chặn đầu vào/đầu ra, `401`, `429`, lỗi LLM và timeout bằng test double. Điền bảng sau khi thao tác qua hai máy thật. Khi lưu ảnh hoặc metadata nghiệm thu, che token và nội dung tin nhắn/phản hồi.

## Hạn chế và đề xuất

DistilBERT trong cấu hình này chỉ phân loại tối đa **128 token tokenizer** cho mỗi đầu vào. Văn bản vượt giới hạn bị cắt khi đưa vào classifier, dù API có giới hạn ký tự riêng. Phần sau điểm cắt không được classifier đánh giá. Bộ lọc đầu ra cũng có thể báo sai hoặc bỏ lọt. Demo phục vụ nghiên cứu và cần kiểm chứng riêng trên mạng thực tế.

Các đề xuất cho lượt sau gồm đánh giá classifier theo cửa sổ trượt, giải mã Base64 có giới hạn trước khi phân loại và bổ sung giới hạn theo IP. Lượt này giữ quota theo token và quy trình suy luận hiện có.
