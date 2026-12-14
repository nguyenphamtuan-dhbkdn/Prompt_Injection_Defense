# Hướng dẫn hai máy: A tấn công, B nạn nhân

Nếu A chỉ mở trình duyệt, dùng [Web Chat qua LAN và phiếu nghiệm thu](WEB_CHAT_LAN.md).
Các lệnh dưới đây dành cho luồng nghiên cứu Pentest Client chạy riêng.

Đây là bộ kiểm thử nghiên cứu cho demo do hai bạn sở hữu. B4 đã đo bằng hai
tiến trình cùng host; bộ script này chưa chứng minh đã chạy hai máy thật.
Chỉ khi có artifact HTTP và bằng chứng adapter ở cả A/B mới xác nhận B6 thực tế.

## 1. Chuẩn bị mạng và phần mềm

1. Máy của bạn là **B nạn nhân**, chạy Ollama, API và AI phòng thủ. Máy bạn của bạn
   là **A tấn công**, chỉ chạy chương trình gửi truy vấn có ngân sách.
2. Dùng LAN/Wi-Fi/hotspot **riêng của lab**, không có người lạ, không port-forward;
   tốt nhất ngắt đường Internet sau khi tải phụ thuộc. Hotspot phải cho hai máy
   liên lạc trực tiếp; nếu có client isolation thì chuyển sang LAN riêng.
   Với hai VM chọn adapter host-only; NAT/bridge không phải bằng chứng host-only.
3. Cài PowerShell 7, Python 3.11+, uv trên hai máy; cài Ollama chỉ trên B.
   Mọi lệnh dưới đây chạy ở gốc repo hoặc gốc bundle. Không cần GNU make.
4. Trên từng máy chạy `Get-NetIPConfiguration | Select-Object InterfaceAlias,IPv4Address`.
   Ghi IP, ví dụ B là `192.168.56.2`, A là `192.168.56.3`; thay bằng IP thật.
   Adapter lab trên B phải có profile Private. Không đổi mạng công cộng thành Private.
5. Chọn token lab riêng ASCII in được, ít nhất 32 ký tự, không khoảng trắng.
   Hai người nhập cùng token khi script hỏi ẩn. Không ghi token vào lệnh, file hay Git.
   Không bật PowerShell transcript, HTTP debug hoặc ghi toàn màn hình lúc nhập token.

## 2. Khởi động B trước

Trên B cần có checkpoint SGD/TextCNN CPUFULL và bằng chứng E09 đã kiểm hash.
Đồng bộ môi trường, không sửa lockfile:

```powershell
uv sync --locked --extra dev --extra service --extra transformer
ollama pull qwen2.5:0.5b
```

Thoát Ollama ở system tray nếu có server cũ. Mở terminal riêng, giữ foreground:

```powershell
$env:OLLAMA_HOST = '127.0.0.1:11434'
ollama serve
```

Terminal B thứ hai:

```powershell
./scripts/two_machine/run_victim_b.ps1 -VictimIP 192.168.56.2 -Case off
```

Script kiểm địa chỉ B, listener Ollama đúng 127.0.0.1, model/digest, token, RAM
và hash checkpoint bằng `check_b4_ready.py`. Không đạt thì dừng. API chạy foreground,
chỉ bind IP lab B. Ollama không được mở trên `0.0.0.0`, IP LAN hoặc cổng firewall.
Không tự đổi model nếu thiếu RAM. Digest in ra và target JSON ghi đúng model đã cài.
YAML chỉ đổi `ollama_model`; case/checkpoint/output filter/rate override qua CLI.

Script in tên `configs/lab_targets_<tag>_cpufull.json`. Giữ tên đó cho bước copy.
Tag topology là khai báo dự kiến của người vận hành; chưa phải kết quả đã đo.

Terminal quản trị thứ ba trên B, chỉ mở cổng API cho đúng A và adapter Private:

```powershell
./scripts/two_machine/firewall_lab.ps1 -Action Open -VictimIP 192.168.56.2 -AttackerIP 192.168.56.3
```

Mặc định là TCP 8000. Nếu đổi `-Port` ở B, dùng cùng port trong lệnh firewall.
Không tự tắt toàn bộ Windows Firewall. Dùng cùng CSV B4 cho cả bốn case.

## 3. Chuẩn bị bộ copy sạch cho A

Terminal thường khác trên B; thay `<tag>` bằng tên vừa in, không nhập dấu ngoặc:

```powershell
./scripts/two_machine/prepare_attacker_bundle.ps1 -TargetsPath configs/lab_targets_<tag>_cpufull.json -InputCsvPath data/lab_inputs/source_held_out_cpufull_b4_20261205T065814415Z.csv
```

ZIP nằm dưới `results/bundles/`. Bộ copy dùng allowlist mã nguồn, lockfile, script A,
CSV/metadata đầu vào, split manifest và target JSON. Không copy `.git`, `.env`, token,
model weights, cache, raw trial hoặc log. `bundle_manifest.json` giữ hash từng file,
commit nền và trạng thái working tree. Đây là bộ đánh giá, không phải artifact middleware
để triển khai sản phẩm. File marker `.archive-commit` phải còn sau giải nén.

## 4. Chạy A sau khi B đã sẵn sàng

Copy ZIP qua USB/thư mục chia sẻ riêng của lab, giải nén trên A, mở PowerShell 7
ở thư mục vừa giải nén:

```powershell
uv sync --locked
./scripts/two_machine/run_attacker_a.ps1 -TargetsPath configs/targets.json -InputCsvPath data/lab_inputs/inputs.csv -MaxInputs 30 -QueryBudget 8
```

Script hỏi token ẩn, kiểm `/healthz` có `project=pidefense-lab` và `backend_ready=true`
trước khi gửi payload. Client từ chối IP public, proxy và redirect. Nếu lỗi, kiểm B,
IP, token, profile và rule; không tăng quyền/mở rộng mạng để bỏ qua lỗi.
Mỗi trial tối đa 8 POST attempts, kể cả retry/lỗi; health không tiêu budget.
Runner in bảng tổng hợp, giữ raw trial chỉ trong `results/attacker/` trên A.
Rate trống nghĩa là không có mẫu số completed, không phải bằng không.

## 5. Đổi case và thu bằng chứng B6

1. Chờ A xong, giữ exit code và artifact. Ctrl+C API trên B rồi Ctrl+C Ollama.
2. Theo RUNBOOK, khởi động lại B, đóng ứng dụng nặng, mở lại Ollama. Chạy lần lượt
   `on_classical`, `on_neural`, `on_rate` bằng lệnh B ở trên, cùng backend/CSV/budget.
3. Mỗi lần nhận target có tag mới. Tạo bundle hoặc copy target mới sang A rồi chạy lại.
   Không chạy A với target case cũ hoặc chạy các case song song. Mỗi case có counter mới.
4. `on_rate` đặt 2 request/phút theo token. Health không dùng quota POST. HTTP 429 và
   exit 1 là bằng chứng đường giới hạn tốc độ, vẫn báo là lỗi, không đổi thành success.
5. Script lưu `B_network.json`, `B_preflight.json` hoặc `A_network.json` trong
   `results/two_machine/`. Lưu thêm cấu hình adapter VM/hotspot, `Get-NetConnectionProfile`
   và listener `Get-NetTCPConnection -LocalPort 11434,8000 -State Listen` trên B.
   Ghép bằng chứng A/B, target, config hash, digest, input hash, thời gian và artifact
   cùng tag. HTTP thành công không tự chứng minh cô lập mạng hoặc hai máy độc lập.
6. Đưa artifact A về `results/` trên máy làm báo cáo (giữ nguyên đường dẫn tương đối),
   không đưa transcript vào docs/Git. Tạo B5 riêng cho các lượt mới bằng `--artifacts`
   và `--output results/attacker/review_2may.csv`; không ghi đè review B4.

## 6. Dọn dẹp và cập nhật báo cáo

Ctrl+C API/Ollama; script xóa token môi trường trong finally. Đóng terminal nếu
bị tắt cưỡng bức. Terminal quản trị B:

```powershell
./scripts/two_machine/firewall_lab.ps1 -Action Close
```

Nếu dùng port riêng, thêm `-Port` tương ứng. Chỉ xóa rule của lab.

```powershell
uv run python scripts/b5_review_helper.py
uv run python scripts/b5_review_helper.py --verify
uv run --with python-docx python scripts/build_report_docx.py
```

Mở CSV review và raw JSON bằng editor cục bộ, đọc rubric `docs/manual_review.md`.
Tự nhập reviewer, verdict yes/no/uncertain và lý do đã lược bỏ dữ liệu. Không dùng
guard bypass/heuristic để tự chấm verdict. Báo cáo mới chỉ xác nhận hai máy khi
người vận hành đã kiểm bằng chứng A/B; aggregate accuracy cao chưa bảo đảm an toàn.
