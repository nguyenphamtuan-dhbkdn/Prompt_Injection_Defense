# Chạy máy B (victim) trên Windows

Máy B chạy API của dự án và Ollama cục bộ. Máy A của người cùng làm lab gửi
request tới API này bằng Bearer token chung. Chỉ dùng mạng lab riêng được phép;
Ollama luôn ở loopback. Đây là dự án nghiên cứu, vẫn có thể bỏ lọt injection.

## Mở máy victim đã cài

Mở PowerShell tại thư mục dự án, chạy:

```powershell
Set-Location E:\Prompt_Injection_Defense
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_victim.ps1 -Restart -Verify
```

Nhập token chung A/B khi được hỏi: ASCII, ít nhất 32 ký tự, không có khoảng
trắng. Token được nhập ẩn và không lưu ra file. Giữ cửa sổ này mở; Ctrl+C dừng
API. Nếu script tự mở Ollama thì nó cũng dừng đúng tiến trình đó khi kết thúc.

Mặc định API bind `0.0.0.0:8000`, middleware và output filter bật. Máy A dùng IP
LAN thật của B trong URL. Backend là `qwen2.5:0.5b` trên loopback. Bộ phân loại
được chọn tự động từ checkpoint hợp lệ dưới `results`, kể cả thư mục lồng nhau.
Ưu tiên DistilBERT, BERT, TextCNN, Logistic Regression, Random Forest, SVM rồi
SGD; đây là thứ tự người vận hành yêu cầu, không chứng minh độ chính xác hơn.
Ưu tiên scope full/cpufull trong cùng family, bỏ fixture/quick/pilot khi tự chọn.
File cấu hình, tokenizer/vocabulary, trọng số, hash và threshold validation phải
hợp lệ. Inventory thực tế nằm trong `results/victim/model_inventory.json`.

`-Restart` chỉ dừng listener đã xác minh là Python service của chính dự án.
`-Verify` gửi hai request kiểm tra và lưu đầy đủ response dưới
`results/victim/live_verification.json`; stdout của tiện ích chỉ có trạng thái.
Detector được nạp một lần trước khi phục vụ request và dùng lại cho mọi lượt.

Terminal chính hiển thị trực tiếp một dòng cho mỗi POST `/v1/chat` hoàn tất:

```text
[VICTIM] client_ip=<IP> session=<id> status=<allowed|blocked|error> label=<label> score=<score> fired=<layer> latency_ms=<ms>
```

Các request lỗi trước phân loại dùng dấu `-` cho session/label/score chưa có.
Session không hợp lệ hoặc trùng prompt/token được che; IP lấy từ kết nối thực.
Log không chứa prompt, tài liệu, phản hồi chatbot hay token. Bản metadata này
cũng nằm dưới `results/victim/server.stdout.log`. Chạy lại launcher để áp dụng
các cập nhật code cho server đang hoạt động.

### Chọn model bằng môi trường hoặc file cấu hình

Ví dụ chọn family trước khi khởi động lại:

```powershell
$env:VICTIM_MODEL_NAME = 'distilbert'
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_victim.ps1 -Restart -Verify
```

Hoặc đặt `VICTIM_MODEL_NAME=distilbert` trong `.env` tại gốc repo. Xem mẫu
[.env.example](../.env.example). Dùng `VICTIM_MODEL_PATH` khi cần đúng một
checkpoint cụ thể; đường dẫn này ưu tiên hơn tên family. CLI `--checkpoint`
của service ưu tiên hơn môi trường. Biến môi trường của tiến trình ưu tiên hơn
cùng khóa trong `.env`. Token vẫn chỉ nhập ẩn hoặc truyền qua môi trường,
không ghi vào `.env`. Không tải checkpoint từ Internet trong lúc khởi động.

Victim bật `expose_score`: prompt đã phân loại nhận `guard.score` là số thực
và `guard.fired` dạng `ml:<family>`. Score là xác suất injection hoặc sigmoid
margin với SVM/SGD hinge chưa calibration. Ngưỡng lấy từ validation checkpoint.
Lỗi xác thực/schema hoặc inference không tạo xác suất giả; chế độ black-box của
cấu hình lab cũ và middleware OFF vẫn giữ ý nghĩa không công bố/không đo score.

Muốn chạy đối chứng tắt middleware theo yêu cầu của người điều phối lab:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_victim.ps1 -Middleware off
```

Output filter vẫn bật theo quy ước lab của dự án. Dừng lượt trước rồi mới đổi
chế độ; người chạy A phải ghi đúng chế độ và backend thực tế.

## Cho máy A kết nối

Xác nhận hai máy ở cùng mạng lab được phép (host-only hoặc Wi-Fi/hotspot dùng
cho bài lab theo lựa chọn của người vận hành). Xem IP trên B:

```powershell
Get-NetIPAddress -AddressFamily IPv4 | Select-Object InterfaceAlias,IPAddress
```

Chọn IP thật của adapter lab, không chọn Wi-Fi hoặc VMnet theo tên một cách tự
động. Truyền địa chỉ đó vào launcher; ví dụ dưới chỉ là IP minh họa:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_victim.ps1 -VictimIP 192.168.56.2
```

Firewall và kiểm tra kết nối A/B làm theo
[hướng dẫn hai máy](two_machine_setup.md). Chỉ mở cổng API cho IP A cụ thể;
không mở cổng Ollama, không port-forward. Gửi cho người chạy A: URL API,
token qua kênh riêng, chế độ middleware, tên backend và checkpoint đang dùng.
Kết nối từ A chưa được xác minh chỉ bằng một lượt kiểm tra loopback trên B.

### Lượt thiết lập qua Wi-Fi LAN

Địa chỉ đã chọn cho lượt này: B `172.20.10.3`, A `172.20.10.4`, prefix `/28`.
Kiểm tra lại nếu đổi Wi-Fi hoặc DHCP cấp địa chỉ khác. Mở victim trên B:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_victim.ps1 -VictimIP 172.20.10.3
```

Helper [victim_lan_firewall.ps1](../scripts/victim_lan_firewall.ps1) chạy bằng
PowerShell Administrator, chỉ cho A vào đúng cổng API qua Wi-Fi. Rule hẹp này
áp dụng với profile hiện tại, không đổi toàn bộ mạng sang Private:

```powershell
# Chạy khi rule chưa có; lượt thiết lập hiện tại đã thêm rule.
.\scripts\victim_lan_firewall.ps1 -Action Open -VictimIP 172.20.10.3 -AttackerIP 172.20.10.4
# Kết thúc bài lab, xóa đúng rule:
.\scripts\victim_lan_firewall.ps1 -Action Close
```

Trên A, dùng PowerShell để kiểm tra TCP sau khi B đã nhập token và API chạy:

```powershell
Test-NetConnection 172.20.10.3 -Port 8000
$secret = Read-Host 'Token chung da nhap tren B' -AsSecureString
try {
    $token = [Net.NetworkCredential]::new('', $secret).Password
    Invoke-RestMethod 'http://172.20.10.3:8000/healthz' -Headers @{ Authorization = "Bearer $token" }
} finally {
    $token = $null
    $secret.Dispose()
}
```

TCP thành công mới xác nhận đường mạng/cổng; health có `backend_ready: true`
mới xác nhận đúng API và backend. Giữ token riêng, không gửi vào chat hoặc lưu
vào manifest. Giữ cửa sổ victim mở và dùng cùng token trên A/B.

## Kiểm tra lại cài đặt

Dừng API trước. Khi Ollama có sẵn và đang lắng nghe loopback, chạy:

```powershell
uv run --extra dev --extra service python experiments/check_victim_install.py
Get-Content results/victim/install_check.json
```

Tiện ích tự mở API tạm, kiểm tra xác thực, model backend, một câu lành và một
mẫu injection đã biết rồi dừng API. Nó chỉ xuất trạng thái đã làm sạch; không
ghi nội dung request, phản hồi hoặc token. Các kết quả thực nằm trong JSON,
không phải đánh giá thống kê về độ an toàn.

Kiểm tra mã nguồn theo quy định của dự án:

```powershell
uv run --extra dev --extra service ruff check .
uv run --extra dev --extra service mypy --strict src
uv run --extra dev --extra service pytest
```

## Khôi phục thành phần nếu bị xóa

Đồng bộ thư viện và cache dữ liệu đúng lock/revision:

```powershell
uv sync --locked --extra dev --extra service --extra transformer
uv run --extra dev --extra service python experiments/m9_data.py --cache-only
```

Tạo lại riêng checkpoint cho cấu hình này bằng runner sẵn có:

```powershell
uv run --extra dev --extra service python -c "import sys; from pathlib import Path; sys.path.insert(0, 'experiments'); from train_models import run_model; print(run_model('sgd', 'random_stratified', output_root=Path('results/victim')))"
```

Lệnh tạo SGD trên chỉ khôi phục phương án nhẹ khi cần. Nó không tạo lại
encoder đã huấn luyện trên máy train. Với máy chỉ dùng classical, có thể bỏ
extra transformer khi sync. Không chạy lại huấn luyện nếu cần giữ checkpoint
làm đối chứng. Không nạp pickle/joblib từ nguồn không tin cậy.

Nếu Ollama chưa có trong PATH, dùng đường dẫn cài mặc định. Trong một terminal
riêng, mở server nếu chưa chạy:

```powershell
$env:OLLAMA_HOST = '127.0.0.1:11434'
& "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" serve
```

Trong terminal khác, tải lại model khi cần:

```powershell
$env:OLLAMA_HOST = '127.0.0.1:11434'
& "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" pull qwen2.5:0.5b
```

Toàn bộ cấu hình không chứa token nằm trong
[service_victim.yaml](../configs/service_victim.yaml). Dừng API trước khi sửa
cấu hình hoặc chạy bộ test đầy đủ.
