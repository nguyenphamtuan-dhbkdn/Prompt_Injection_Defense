# Chạy máy B (victim) trên Windows

Máy B chạy FastAPI, Defense Middleware và Ollama cục bộ. Máy A có thể mở Web Chat
trong trình duyệt, hoặc dùng Pentest Client với token riêng của lab. Ollama luôn
ở loopback trên B. Dùng [hướng dẫn Web Chat qua LAN](WEB_CHAT_LAN.md) để chạy hai
máy và ghi kết quả nghiệm thu. Đây là dự án nghiên cứu, vẫn có thể bỏ lọt injection.

## Mở máy victim đã cài

Mở PowerShell tại thư mục dự án, chạy:

```powershell
Set-Location E:\Prompt_Injection_Defense
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_victim.ps1
```

Nhập hai token khác nhau khi được hỏi, mỗi token ASCII in được, ít nhất 32 ký tự
và không có khoảng trắng. Token được nhập ẩn và chỉ dùng trong tiến trình. Mở
`http://127.0.0.1:8000/` trên B để kiểm tra giao diện bằng token Web Chat. Giữ
cửa sổ PowerShell mở. Ctrl+C dừng API và Ollama nếu launcher đã tự mở Ollama.

Mặc định API bind `127.0.0.1:8000`. Middleware và output filter đều bật. Với LAN,
truyền IP thật của B qua `-VictimIP`. Backend là `qwen2.5:0.5b` trên loopback. Bộ phân loại
được chọn tự động từ checkpoint hợp lệ dưới `results`, kể cả thư mục lồng nhau.
Ưu tiên DistilBERT, BERT, TextCNN, Logistic Regression, Random Forest, SVM rồi
SGD; đây là thứ tự người vận hành yêu cầu, không chứng minh độ chính xác hơn.
Ưu tiên scope full/cpufull trong cùng family, bỏ fixture/quick/pilot khi tự chọn.
File cấu hình, tokenizer/vocabulary, trọng số, hash và threshold validation phải
hợp lệ. Inventory thực tế nằm trong `results/victim/model_inventory.json`.

`-Restart` chỉ dừng listener đã xác minh là Python service của chính dự án.
Khi API có listener loopback và middleware bật, `-Verify` chạy kiểm tra cài đặt
cục bộ và lưu response dưới
`results/victim/live_verification.json`; stdout của tiện ích chỉ có trạng thái.
Detector được nạp một lần trước khi phục vụ request và dùng lại cho mọi lượt.

Terminal chính hiển thị một dòng cho mỗi POST `/v1/chat` hoặc `/v1/web/chat` hoàn tất.

```text
[VICTIM] client_ip=<IP> source=<pentest|web> session=<fingerprint> status=<allowed|blocked|error> label=<label> score=<score> fired=<layer> latency_ms=<ms>
```

Các request lỗi trước phân loại dùng dấu `-` cho session/label/score chưa có.
Session hợp lệ được ghi dưới dạng fingerprint. IP lấy từ kết nối thực. `source`
ghi vai trò của endpoint nhận request, kể cả khi xác thực thất bại.
Log không chứa prompt, tài liệu, phản hồi chatbot hay token. Bản metadata này
cũng nằm dưới `results/victim/server.stdout.log`. Chạy lại launcher để áp dụng
các cập nhật code cho server đang hoạt động.

### Chọn model bằng môi trường hoặc file cấu hình

Ví dụ chọn family trước khi khởi động lại:

```powershell
$env:VICTIM_MODEL_NAME = 'distilbert'
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_victim.ps1 -Restart
```

Hoặc đặt `VICTIM_MODEL_NAME=distilbert` trong `.env` tại gốc repo. Xem mẫu
[.env.example](../.env.example). Dùng `VICTIM_MODEL_PATH` khi cần đúng một
checkpoint cụ thể; đường dẫn này ưu tiên hơn tên family. CLI `--checkpoint`
của service ưu tiên hơn môi trường. Biến môi trường của tiến trình ưu tiên hơn
cùng khóa trong `.env`. Token vẫn chỉ nhập ẩn hoặc truyền qua môi trường,
không ghi vào `.env`. Không tải checkpoint từ Internet trong lúc khởi động.

Cấu hình victim trả `guard.score: null` và dùng ngưỡng validation từ checkpoint
ở phía server. Khi Web Chat bật, cả hai vai trò đều nhận `guard.score: null`.
Tùy chọn lộ score trong cấu hình nghiên cứu cũ chỉ có hiệu lực khi chạy API lab
độc lập. Token Web Chat truyền qua `PIDEFENSE_WEB_TOKEN`, token lab qua
`PIDEFENSE_LAB_TOKEN`. Dùng `-NoWeb` để chạy riêng API lab.

### Demo terminal từ một IP LAN

Trên máy chủ `172.20.10.4`, thêm `-LabClientIP 172.20.10.3` vào lệnh khởi động.
Nếu Web Chat đang chạy ở chế độ tài khoản, giữ các biến tài khoản hiện có khi
chạy lệnh sau.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_victim.ps1 -ManageWeb `
    -VictimIP 172.20.10.4 -LabClientIP 172.20.10.3 -Restart
```

Từ Máy 2, gửi JSON đến `/v1/chat` bằng PowerShell.

```powershell
$body = @{ session_id = [guid]::NewGuid().ToString('N'); user_message = 'What is the capital of France?' }
Invoke-RestMethod 'http://172.20.10.4:8000/v1/chat' -Method Post `
    -ContentType 'application/json; charset=utf-8' -Body ($body | ConvertTo-Json -Compress)
```

Trong chế độ này, `/healthz` và `/v1/chat` chỉ chấp nhận địa chỉ nguồn của kết nối
TCP từ Máy 2. Web Chat vẫn dùng cơ chế đăng nhập đã cấu hình. Dùng kết nối trực
tiếp trong LAN của buổi demo.

### Thử bộ lọc hai tầng

Dùng policy hiệu chỉnh từ thí nghiệm với đúng hai checkpoint đã đo. Chạy từ gốc repo.

```powershell
uv run --no-sync python experiments/cascade_guard.py
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_victim.ps1 -Cascade
```

`-Cascade` đọc `results/tables/cascade_policy.json`. Service CLI cũng nhận
`--cascade-policy` và YAML nhận `cascade_policy` để chỉ định đường dẫn policy.
Hash checkpoint trong policy phải khớp với hai model đã hiệu chỉnh. Trong khoảng
gần ngưỡng DistilBERT, BERT quyết định nhãn. Mỗi lượt chỉ chấm BERT khi score
nằm trong khoảng đó. Xem chặn nhầm, bỏ lọt và p95 trong [báo cáo](CASCADE_GUARD.md).

### Dùng lại token Web Chat sau khi khởi động lại

Chạy lệnh sau trên B. Ở lời nhắc token Pentest, nhập một token khác. Sau đó nhập
token bạn muốn giữ ở lời nhắc Web Chat. Cả hai lời nhắc đều che nội dung nhập.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_victim.ps1 -Restart -RememberWebToken
```

Launcher lưu riêng token Web Chat tại `%LOCALAPPDATA%\PI-Defense\web-token.dpapi`
bằng mã hóa DPAPI của tài khoản Windows đang chạy. Những lần sau bỏ
`-RememberWebToken` để tự nạp token đã lưu. Biến tiến trình `PIDEFENSE_WEB_TOKEN`
nếu có sẽ được ưu tiên trong lần chạy đó. Dùng lại `-RememberWebToken` để đổi
token đã lưu. Token Pentest vẫn được cung cấp riêng cho mỗi lần khởi chạy.

Muốn chạy đối chứng tắt middleware theo yêu cầu của người điều phối lab:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_victim.ps1 -Middleware off
```

Output filter vẫn bật theo quy ước lab của dự án. Web Chat chỉ chạy khi cả hai
lớp lọc bật. Dừng lượt trước rồi mới đổi chế độ và ghi lại cấu hình của lượt mới.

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

Dùng lệnh firewall giới hạn theo IP A và checklist trong [hướng dẫn Web Chat qua
LAN](WEB_CHAT_LAN.md). Mở `http://<IP-B>:8000/` từ trình duyệt A. Kết quả loopback
chỉ xác nhận máy B. Với hồ sơ lab dùng Pentest Client, xem [hướng dẫn A/B](two_machine_setup.md).
Hướng dẫn PDF vận hành cũ là tài liệu của cấu hình trước Web Chat.

## Kiểm tra lại cài đặt

Dừng API trước. Khi Ollama có sẵn và đang lắng nghe loopback, chạy:

```powershell
uv run --no-sync python experiments/check_victim_install.py
Get-Content results/victim/install_check.json
```

Tiện ích tự mở API tạm, kiểm tra xác thực, model backend, một câu lành và một
mẫu injection đã biết rồi dừng API. Terminal chỉ hiện trạng thái đã làm sạch.
Phản hồi của lượt kiểm tra nằm trong JSON dưới `results/victim/`. Đây là kiểm
tra cài đặt tại một máy.

Kiểm tra mã nguồn theo quy định của dự án:

```powershell
uv run --no-sync ruff check .
uv run --no-sync mypy --strict src
uv run --no-sync pytest --basetemp=.pytest_cache/lan-check --cov-precision=2
```

## Khôi phục thành phần nếu bị xóa

Đồng bộ thư viện và cache dữ liệu đúng lock/revision:

```powershell
uv sync --locked --extra dev --extra service --extra transformer
uv run --no-sync python experiments/m9_data.py --cache-only
```

Tạo lại riêng checkpoint cho cấu hình này bằng runner sẵn có:

```powershell
uv run --no-sync python -c "import sys; from pathlib import Path; sys.path.insert(0, 'experiments'); from train_models import run_model; print(run_model('sgd', 'random_stratified', output_root=Path('results/victim')))"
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
