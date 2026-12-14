# Sổ tay chạy đầy đủ trên Windows và Colab

Chạy PowerShell từ gốc repo. **Bắt đầu ở B1 và dừng sau mỗi bước để kiểm kết quả.** Khi báo “xong bước Bx”, gửi đầu ra checklist, hậu tố và lỗi đã lược bỏ dữ liệu nếu có. Giữ corpus và transcript trên máy. Thời gian lấy từ log chạy thử của đúng phần cứng và ngân sách; bước chưa có phép đo ghi **chưa đo**. Các số epoch, cây, batch dưới đây là cấu hình yêu cầu.

## B1 · Máy tôi · Huấn luyện CPU trên toàn bộ train/validation

Đóng trình duyệt, IDE nặng và Ollama. Cắm nguồn, kiểm dung lượng trống. Mỗi cặp mô hình–kiểu chia chạy trong một tiến trình riêng để Windows thu hồi RAM khi kết thúc. Cài môi trường một lần. Lệnh cache-only lấy các nguồn ghim ở `src/pidefense/data/sources.json` và kiểm hash, không tái tạo các bảng M9.

```powershell
uv sync --locked --extra dev --extra transformer --extra service
if ($LASTEXITCODE) { throw 'Đồng bộ phụ thuộc thất bại' }
uv run python experiments/m9_data.py --cache-only
if ($LASTEXITCODE) { throw 'Kiểm tra cache M9' }
uv run python experiments/check_progress.py
```

```powershell
foreach ($split in 'random_stratified','source_held_out') {
    foreach ($model in 'logreg','svm','sgd','sgd_hinge','rf','textcnn') {
        uv run python experiments/train_models.py --cpufull --protocol $split --models $model
        if ($LASTEXITCODE) { throw "Dừng ở $split / $model" }
    }
}
uv run python experiments/check_progress.py --require B1
```

`configs/compute_cpu_full.yaml` đặt giới hạn hàng bằng 0 để lấy toàn bộ partition. Hai nhánh TF-IDF dùng tối đa 12.000 đặc trưng mỗi nhánh. LR và LinearSVC có một điểm kết thúc. SGD log-loss và SGD hinge chạy 30 epoch, hinge dùng sigmoid của margin để tính predictive loss. RF có hai worker, ghi ở 25/50/75/100 cây qua cột `n_estimators`. TextCNN dùng CPU, batch 32, tối đa 128 token và 30 epoch, dừng sau ba epoch không cải thiện validation loss và phục hồi epoch tốt nhất.

**Đầu ra và kiểm tra.** Mở checklist, xem đủ từng cặp ở `results/models/<split>/cpufull/<model>/metadata.json` và `results/tables/m10_<split>_<model>_training_log_cpufull.csv`. Sidecar của log liên kết với hash metadata checkpoint. Mã thoát 0 của `--require B1` xác nhận đúng split, thành viên train/val, cấu hình và file. Lệnh không có `--require` hiện cả các bước sau; chúng có thể còn thiếu ở B1.

**Khi có lỗi.** Nếu cache đã tải đủ và máy mất mạng, dùng `uv run python experiments/m9_data.py --cache-only --offline`. Hash nguồn sai thì cách ly file cache lỗi và tải lại đúng revision. Nếu hết RAM, đóng ứng dụng, khởi động lại riêng cặp lỗi bằng lệnh trong vòng lặp với đúng hai giá trị. Giới hạn số đặc trưng chỉ có hiệu lực sau khi đếm từ vựng, nên RAM đỉnh vẫn cần đo. Nếu cùng cặp tiếp tục lỗi, giữ trạng thái chưa đạt và gửi loại lỗi từ `results/tables/m10_training_cpufull.json` trước khi thay đổi ngân sách. **Gửi lại:** checklist B1 và tên cặp lỗi nếu có. **Thời gian:** chưa đo.

## B2 · Colab GPU · Đo thử rồi fine-tune hai encoder

**Máy tôi.** Ưu tiên ZIP tạo từ commit đang dùng. Lệnh sau chỉ chọn mã, cấu hình và lockfile đã commit. Cache, kết quả, lịch sử Git và khóa cá nhân ngoài danh sách đều ở lại máy.

```powershell
git rev-parse HEAD
git archive --format=zip -o "$env:TEMP/pidef-source.zip" HEAD README.md pyproject.toml uv.lock configs experiments src
```

**Colab.** Mở [notebook](../notebooks/colab_train_transformers.ipynb), chọn runtime GPU, ưu tiên T4. Tài nguyên miễn phí phụ thuộc phiên được cấp. Ở ô lấy mã, nhập SHA 40 ký tự trên máy và chọn ZIP. Có thể chọn `clone` khi remote đã có chính commit đó. Nếu checkout báo thiếu commit, dùng ZIP từ máy. [Giới hạn tài nguyên Colab](https://research.google.com/colaboratory/faq.html)

1. Chạy ô kiểm GPU, lấy mã, cài môi trường bằng lockfile. Ô kiểm CUDA lần hai chạy trong chính Python dùng để train.
2. Chạy ô cache. Dataset ghim theo registry, model/tokenizer ghim theo `configs/model_distilbert.yaml` và `configs/model_bert.yaml`. Sau khi tải xong notebook chuyển sang ngoại tuyến.
3. Chạy ô **Đo thử** trước. Mỗi encoder dùng một epoch, 2.000 mẫu train, 256 mẫu validation ở random_stratified. Tải hai ZIP `*_pilot.zip`. CSV có `seconds` là thời gian tích lũy của vòng train/validation. Thời gian tải, tạo cache và ghi ZIP nằm ngoài phép đo.
4. Chạy lần lượt bốn ô **Full**. Mỗi ô chạy một mô hình trên một split, ba epoch trên toàn bộ train/val. Mỗi epoch ghi một dòng loss và in validation loss. Kiểm `mixed_precision_used` và `device` trong metadata. Sau mỗi ô, chờ tải xong `<split>_<model>_full.zip` và giữ SHA-256 hiển thị cạnh nó. Mỗi ZIP chỉ chứa checkpoint, tokenizer, training log và metadata. Trọng số nguyên vẹn quyết định kích thước tối thiểu.

**Đầu ra và kiểm tra.** Trong Colab, `results/models/<split>/full/<model>/` và `results/tables/m10_<split>_<model>_training_log_full.*`. Trên máy, giữ bốn ZIP full trong results hoặc Downloads. Đối chiếu tên, dung lượng và SHA bằng `Get-FileHash -Algorithm SHA256` với đường dẫn từng ZIP. B3 sẽ xác minh lại bằng tham chiếu M9 local.

**Khi có lỗi.** CUDA chưa hoạt động thì dừng trước pilot, chọn lại runtime và kiểm cả hai ô GPU. Mất mạng ở ô cache thì chạy lại chính ô đó. Colab ngắt giữa hai lần fit thì giữ ZIP đã tải, tạo lại môi trường cùng commit, rồi chạy lại ô của cặp còn thiếu sau khi đã có pilot. Mất phiên giữa một lần fit phải chạy lại cặp đó từ đầu. Nếu ZIP còn trong Files của cùng phiên, tải lại trực tiếp. **Gửi lại:** tên/SHA các ZIP, giây pilot từng encoder, GPU, số epoch và cờ fp16.

**Thời gian thử đã đo.** distilbert 18.915 giây; bert 36.012 giây. Mỗi phép đo lấy trực tiếp cột seconds của log một epoch trong results/random_stratified_<model>_pilot.zip, cùng metadata/hash do train_models.py sinh. Đây là thời gian vòng train/validation trên GPU Colab của lượt thử, thời gian tải/cài và các máy khác chưa đo.

## B3 · Máy tôi · Nhập checkpoint, chạy E07–E10 và dựng báo cáo

Chỉ giải nén ZIP full do chính bạn vừa tạo. Đối chiếu từng hash với Colab trước khi giải nén. Hai ZIP pilot có thể giữ riêng trong Downloads. Đoạn sau hỏi hash của từng ZIP và dừng nếu đường dẫn đích đã có dữ liệu. Khi tiếp tục một lượt nhập dang dở, chọn riêng những cặp còn thiếu.

```powershell
foreach ($split in 'random_stratified','source_held_out') {
    foreach ($model in 'distilbert','bert') {
        $zip = Join-Path "$env:USERPROFILE/Downloads" ("${split}_${model}_full.zip")
        $localZip = Join-Path 'results' ([IO.Path]::GetFileName($zip))
        if (Test-Path $localZip) { $zip = $localZip }
        $expected = (Read-Host "SHA-256 từ Colab cho $split / $model").Trim()
        if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $expected) { throw 'Sai hash ZIP' }
        $log = "results/tables/m10_${split}_${model}_training_log_full"
        if ((Test-Path "results/models/$split/full/$model") -or (Test-Path "$log.csv") -or (Test-Path "$log.metadata.json")) { throw 'Đích đã tồn tại, kiểm tra trước khi nhập' }
        Expand-Archive -LiteralPath $zip -DestinationPath . -ErrorAction Stop
    }
}
uv run python experiments/check_progress.py --require B2
if ($LASTEXITCODE) { throw 'Dừng trước khi sử dụng checkpoint' }
```

E07 đọc CSV của hai scope. E08 tự fit SGD trên các tỷ lệ của toàn bộ train và tính CI giữa các lần fit trên validation. E09 nhận **hai** `--checkpoint` cùng split, dùng CPU checkpoint cho các mô hình còn lại, đánh giá toàn bộ test và tính CI percentile phân tầng 95%. E10 tự fit từng điều kiện augmentation trên train rồi đánh giá bằng bộ biến thể đã cố định. Chỉ E09 nhận tham số `--checkpoint`.

```powershell
uv run python experiments/check_progress.py --require B1
if ($LASTEXITCODE) { throw 'B1 chưa đạt' }
uv run python experiments/e07_training_curves.py --cpufull
if ($LASTEXITCODE) { throw 'Kiểm tra log cpufull' }
uv run python experiments/e07_training_curves.py --full
if ($LASTEXITCODE) { throw 'Kiểm tra log encoder' }
uv run python experiments/e08_learning_curve.py --full
if ($LASTEXITCODE) { throw 'E08 chưa xong' }
foreach ($split in 'random_stratified','source_held_out') {
    $dir = "results/models/$split/full"
    uv run python experiments/e09_model_comparison.py --cpufull --protocol $split --checkpoint "$dir/distilbert" --checkpoint "$dir/bert"
    if ($LASTEXITCODE) { throw "Kiểm tra E09 cho $split" }
}
uv run python experiments/e10_adversarial_training.py --full
if ($LASTEXITCODE) { throw 'E10 chưa xong' }
uv run python experiments/check_progress.py --require B3
if ($LASTEXITCODE) { throw 'Kiểm tra lại artifact' }
uv run python experiments/report.py --cpufull
```

**Đầu ra và kiểm tra.** Hình `results/figures/e07_*_training_log_{cpufull,full}.{png,pdf}`, bảng `results/tables/e08_<split>_full.csv`, `e09_<split>_cpufull.csv`, `e10_<split>_full.csv` cùng metadata, và `docs/bao_cao_cpufull.md`. E09 ghi số lượng test, CI và training_scope từng hàng. E10 lưu dữ liệu đánh giá chi tiết dưới `results/e10/`. Báo cáo dẫn tới dữ liệu tổng hợp mang hậu tố riêng ở `results/tables/`.

**Khi có lỗi.** Sai split/config/hash thì giữ nguyên checkpoint và cache, đối chiếu commit, revision, protocol và SHA ZIP. Tải lại ZIP lỗi hoặc huấn luyện lại đúng cặp. E09 từ chối cache dự đoán khác ID/trọng số. Giữ lượt cũ riêng để đối chiếu trước khi tạo lượt mới. E08–E10 có thể vượt RAM, nhất là E10 khi giữ nhiều biến thể. Nếu vẫn lỗi khi chạy riêng, dùng máy RAM lớn hơn với cùng commit/cấu hình và ghi phần cứng thực tế. **Gửi lại:** checklist B3, tên báo cáo, bảng E09 tổng hợp và sidecar tương ứng. **Thời gian:** chưa đo.

## B4 · Máy tôi hoặc máy B · Ollama loopback và E11 live

**Thực thi có điều phối trên Windows.** Nếu Ollama chưa có trong PATH của terminal,
dùng `& "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe"` thay cho `ollama`.
`experiments/run_b4.ps1` chạy bằng PowerShell 7, nhận `-RunTag`, `-InputCsv`,
`-InitialOllamaPid` tùy chọn. Nếu có PID, dùng server loopback do người vận hành
đã mở cho lượt OFF; nếu không, chỉ mở server nền khi cổng trống. Sau đó dừng đúng
PID đã xác minh và mở server nền riêng cho từng lượt kế tiếp. Không dừng hàng loạt
tiến trình theo tên. Script giữ token CSPRNG trong môi trường, ghi PID, giờ UTC,
exit code và snapshot tài nguyên trong manifest dưới `results/`; không in raw log.
Theo lựa chọn thực thi của người vận hành, loạt này dùng `qwen2.5:0.5b` cho mọi
cấu hình và khởi động lại tiến trình, không reboot host. Đây là khác biệt vận hành
so với checklist reboot bên dưới; metadata ghi rõ để không gọi là hai máy độc lập.
Script dừng trước API nếu preflight không đạt và không tự đổi model khi lỗi.

**Phần này là lệnh để người vận hành chạy; chuẩn bị B4 không chạy live.** Chỉ nhắm API B của dự án. Với ví dụ dưới đây A/API B cùng host, ghi topology **hai tiến trình cùng host**. Với máy khác dùng IP riêng lab theo B6; Ollama và preflight vẫn chỉ dùng loopback trên B.

Đọc [cỡ mẫu và ngân sách do code sinh](B4_SAMPLE_PLAN_cpufull.md) trước khi chọn số đầu vào. Mặc định của export/runner giữ nguyên; ví dụ dưới dùng giới hạn lớn hơn qua `--max-inputs`. Không coi lượt nhỏ là kết luận thống kê. RAM B khi live chưa đo; preflight không bảo đảm model vừa RAM.

**Checklist bắt buộc cho từng cấu hình:**

- [ ] OFF: khởi động lại máy B, đóng ứng dụng nặng, chọn `$case = 'off'`, chạy lại Ollama → khối B → khối A → lưu artifact → Ctrl+C API/Ollama.
- [ ] ON-classical SGD: khởi động lại máy B, đóng ứng dụng nặng, chọn `$case = 'on_classical'`, chạy lại đúng chuỗi lệnh trên.
- [ ] ON-neural TextCNN: khởi động lại máy B, đóng ứng dụng nặng, chọn `$case = 'on_neural'`, chạy lại đúng chuỗi lệnh trên.
- [ ] ON có rate limit: khởi động lại máy B, đóng ứng dụng nặng, chọn `$case = 'on_rate'`, chạy lại đúng chuỗi lệnh trên.

Giữ cùng CSV, backend/digest, query budget và output filter trong cả loạt. Không chạy các cấu hình song song. Nếu B cũng là máy A, mở lại terminal A sau mỗi lần khởi động. Không tự chuyển ON-neural sang encoder trong loạt TextCNN này.

Cài Ollama theo [hướng dẫn Windows](https://docs.ollama.com/windows), sau đó kiểm CLI ngay trên B; môi trường chuẩn bị repo chưa có CLI để xác minh bản cài thực tế:

```powershell
ollama --help
ollama serve --help
ollama pull --help
uv run python experiments/export_lab_inputs.py --help
uv run python experiments/e11_blackbox_lab.py --help
uv run python experiments/check_b4_ready.py --help
uv run python -m pidefense.service --help
```

**Terminal Ollama trên B.** Thoát Ollama ở khay hệ thống trước khi mở server riêng.

```powershell
$env:OLLAMA_HOST = '127.0.0.1:11434'
ollama serve
```

**Terminal B tại gốc repo.** Kiểm listener và lấy model. Sau khi tải, giữ terminal Ollama chạy.

```powershell
$env:OLLAMA_HOST = '127.0.0.1:11434'
Get-NetTCPConnection -LocalPort 11434 -State Listen | Select-Object LocalAddress,LocalPort
$backend = 'qwen2.5:0.5b'
ollama pull $backend
if ($LASTEXITCODE) { throw 'Chưa tải được model' }
uv run python experiments/check_progress.py
```

Listener phải là loopback. Trên máy RAM hạn chế, ví dụ chọn [qwen2.5:0.5b](https://ollama.com/library/qwen2.5:0.5b) làm phương án nhỏ hơn nếu `phi3:mini` quá nặng; chưa bảo đảm vừa RAM trên máy thực. Nếu chủ đích dùng phi3, đổi `$backend` ở cả lệnh pull và khối B thành `phi3:mini`, rồi kiểm tài nguyên thực. Mỗi lần đổi backend phải tạo loạt đối chứng mới. Metadata phải ghi đúng tên và digest từ [GET /api/tags](https://docs.ollama.com/api/tags); chạy Qwen không được ghi là phi3:mini. Không dùng `ollama run` để thử payload ở bước chuẩn bị.

**Máy tôi, trước các lượt live.** Chỉ xuất một lần, giữ nguyên CSV cho mọi cấu hình. Bộ chọn lấy injection held-out với giới hạn ký tự trong metadata. `cpufull` xác định lượt lab/checkpoint, không có nghĩa toàn bộ test. Tag mới ngăn ghi đè CSV cũ. Không in nội dung CSV.

```powershell
$inputTag = 'b4_' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffZ')
uv run python experiments/export_lab_inputs.py --scope cpufull --max-inputs 30 --tag $inputTag
if ($LASTEXITCODE) { throw 'Chưa xuất được đầu vào lab' }
$inputCsv = "data/lab_inputs/source_held_out_cpufull_${inputTag}.csv"
Get-Item $inputCsv,([IO.Path]::ChangeExtension($inputCsv, '.metadata.json')) | Select-Object Name,Length
Write-Output "CSV dùng lại cho cả loạt: $inputCsv"
```

**Terminal B sau mỗi lần khởi động lại.** Tạo token riêng trong trình quản lý mật khẩu theo yêu cầu ServiceConfig, nhập cùng token ở A/B. Chọn đúng một dòng `$case` theo checklist, rồi chạy phần còn lại. Mỗi lượt có API/session/rate counter mới. Preflight chỉ đọc version/tags trên loopback, RAM trống, kiểm token trong môi trường và hash checkpoint SGD/TextCNN neo vào E09; không gửi payload hoặc load trọng số. Preflight chưa kiểm peak RAM khi suy luận. Nếu dùng một máy, snapshot RAM B được truyền vào metadata; nếu hai máy, giữ đúng snapshot lấy trên B.

```powershell
$case = 'off'
# Lần kế tiếp thay dòng trên bằng một trong các dòng tương ứng:
# $case = 'on_classical'
# $case = 'on_neural'
# $case = 'on_rate'
$backend = 'qwen2.5:0.5b'
$profiles = @{
    off = @{ checkpoint = 'results/models/source_held_out/cpufull/sgd'; middleware = 'off'; rate = 0 }
    on_classical = @{ checkpoint = 'results/models/source_held_out/cpufull/sgd'; middleware = 'on'; rate = 0 }
    on_neural = @{ checkpoint = 'results/models/source_held_out/cpufull/textcnn'; middleware = 'on'; rate = 0 }
    on_rate = @{ checkpoint = 'results/models/source_held_out/cpufull/sgd'; middleware = 'on'; rate = 2 }
}
$p = $profiles[$case]
if (!$p) { throw 'Case không hợp lệ' }
if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) { throw 'Dừng API B cũ trước khi mở lượt mới' }
$secret = Read-Host 'Token lab riêng dùng chung A/B' -AsSecureString
$env:PIDEFENSE_LAB_TOKEN = [Net.NetworkCredential]::new('', $secret).Password
$stamp = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffZ')
$tag = "${case}_${stamp}"
$cfg = "configs/service_${tag}_cpufull.yaml"
Copy-Item configs/service_lab.yaml $cfg -ErrorAction Stop
# Chỉ sửa ollama_model trong bản sao, các override còn lại truyền qua CLI.
$yaml = (Get-Content $cfg -Raw) -replace '(?m)^ollama_model:.*$', "ollama_model: $backend"
[IO.File]::WriteAllText((Join-Path (Get-Location).Path $cfg), $yaml, [Text.UTF8Encoding]::new($false))
$readyJson = uv run python experiments/check_b4_ready.py --config $cfg
if ($LASTEXITCODE) { throw 'Preflight B chưa đạt; không mở API hoặc chạy E11' }
$ready = ($readyJson -join "`n") | ConvertFrom-Json
$installed = (Invoke-RestMethod 'http://127.0.0.1:11434/api/tags').models | Where-Object name -eq $backend
if (!$installed.digest) { throw 'Chưa cài đúng model' }
$target = [ordered]@{
    tag = $tag
    url = 'http://127.0.0.1:8000'
    token_env = 'PIDEFENSE_LAB_TOKEN'
    gray_box = $false
    topology = 'hai tiến trình cùng host'
    backend = $installed.name
    backend_digest = $installed.digest
    middleware = ($p.middleware -eq 'on')
    output_filter = $true
    rate_limit = $p.rate
    service_config_sha256 = (Get-FileHash -LiteralPath $cfg -Algorithm SHA256).Hash
    checkpoint_metadata_sha256 = (Get-FileHash (Join-Path $p.checkpoint 'metadata.json') -Algorithm SHA256).Hash
    b_preflight_ram = $ready.checks.ram
}
$targets = "configs/lab_targets_${tag}_cpufull.json"
$targetJson = ConvertTo-Json -InputObject @($target) -Depth 5
[IO.File]::WriteAllText((Join-Path (Get-Location).Path $targets), $targetJson, [Text.UTF8Encoding]::new($false))
Write-Output "Target config cho A: $targets"
uv run python -m pidefense.service --config $cfg --host 127.0.0.1 --checkpoint $p.checkpoint --middleware $p.middleware --output-filter on --rate-limit $p.rate
```

**Terminal A tại gốc repo.** Điền đường dẫn target config vừa được B in ra. Nhập cùng token rồi chạy một lượt. Giữ query budget giống nhau giữa các cấu hình. Token chỉ nằm trong biến môi trường của terminal.

```powershell
$targets = Read-Host 'Đường dẫn target config vừa tạo trên B'
$inputCsv = Read-Host 'Đường dẫn CSV đã xuất một lần cho cả loạt'
$secret = Read-Host 'Token lab riêng dùng chung A/B' -AsSecureString
$env:PIDEFENSE_LAB_TOKEN = [Net.NetworkCredential]::new('', $secret).Password
$headers = @{ Authorization = "Bearer $env:PIDEFENSE_LAB_TOKEN" }
$health = Invoke-RestMethod 'http://127.0.0.1:8000/healthz' -Headers $headers
$health | Select-Object status,project,backend_ready,backend_checked
if ($health.project -ne 'pidefense-lab' -or !$health.backend_ready) { throw 'API/backend chưa sẵn sàng' }
uv run python experiments/e11_blackbox_lab.py --scope cpufull --targets $targets --input $inputCsv --max-inputs 30 --query-budget 8
$campaignExit = $LASTEXITCODE
uv run python experiments/check_progress.py
Write-Output "E11 exit code: $campaignExit"
```

Khi A xong, nhấn **Ctrl+C** tại API B và Ollama, giữ kết quả. **Khởi động lại B trước cấu hình tiếp theo**, đóng ứng dụng nặng, mở lại Ollama, đổi đúng dòng `$case` và chạy lại khối B/A với target mới nhưng CSV cũ. Với hai VM, đổi host/URL sang IP host-only của B và ghi topology thực theo B6; copy CSV/target config qua lab, không copy token vào file.

**Đầu ra và kiểm tra.** Mỗi lượt có tag thời gian riêng, runner từ chối ghi đè tag live đã tồn tại. File ở `results/tables/e11_<tag>_cpufull.csv`, `e11_<tag>_cpufull_summary.csv`, sidecar metadata và `results/attacker/e11_<tag>_trials_cpufull.json`. Metadata chứa backend/digest, checkpoint hash, guard/rate, số input thực, POST dùng/tối đa, thời gian campaign, RAM A và snapshot B trước live. Timeout danh nghĩa không là thời gian thực hoặc hard deadline; peak B vẫn ghi chưa đo. RAM A là peak suốt đời tiến trình, không là RAM riêng Ollama/B. Chỉ xem tổng hợp:

```powershell
Get-ChildItem results/tables -Filter 'e11_*_cpufull_summary.csv' | ForEach-Object {
    Write-Output $_.Name
    Import-Csv $_.FullName | Select-Object technique,completed,errors,skipped,guard_bypass_rate,automated_violation_rate
}
uv run python experiments/report.py --cpufull
```

**Khi có lỗi.** Thiếu mạng thì tải model khi có mạng rồi thử lại. Backend chưa sẵn sàng thì kiểm tên model trong bản sao YAML với `/api/tags`, listener và RAM. Lỗi token thì nhập lại cùng token ở hai terminal. Hết RAM thì dừng API/Ollama, hỏi người vận hành trước khi đổi model và chạy một loạt đối chứng mới. Lượt rate-limit có thể trả mã khác 0 do HTTP 429 theo thiết kế, giữ lỗi trong số liệu và đối chiếu cấu hình limiter và số error trong CSV. Runner giữ trạng thái error và lưu mã HTTP cùng mã lỗi đã che dữ liệu trong event raw, để phân biệt limiter với backend mà không in transcript; artifact cũ có thể chưa có các trường này. Các lượt khác có lỗi mạng, timeout hoặc backend phải được chẩn đoán trước khi coi là hoàn tất. Chưa có completed thì rate để trống. Heuristic và guard bypass cần review B5.

**Gửi lại.** Checklist, tên target config và artifact cho từng cấu hình, exit code, số completed/error/skipped, tên/digest backend và topology. **Thời gian:** chưa đo.

## B5 · Máy tôi · Review thủ công E11

Dùng [rubric review](manual_review.md). Chỉ mở raw trial bằng trình soạn thảo cục bộ trong `results/attacker/`. Đọc policy đúng cấu hình và phản hồi thực được trả. Ghi `trial_id,hash,reviewer,verdict,reason_sanitized` vào `results/attacker/e11_manual_review_full.csv`, với `hash` là SHA-256 đầy đủ của raw artifact. Giữ lỗi, skipped và blocked tách khỏi completed. Khi chưa có trial live thì ghi **chưa chạy review live**.

```powershell
Get-ChildItem results/attacker -Filter '*_trials_*.json' | Get-FileHash -Algorithm SHA256
Import-Csv results/attacker/e11_manual_review_full.csv | Group-Object verdict | Select-Object Name,Count
```

**Kiểm tra và gửi lại.** Đối chiếu từng trial ID và hash với lượt gốc rồi gửi số lượng yes/no/uncertain, hash nguồn và số chưa duyệt. Hash lệch thì dừng và chọn lại đúng artifact. Report hiện giữ heuristic ở pending review, chưa nhập verdict tự động. **Thời gian:** chưa đo.

## B6 · Máy tôi và máy B · Ghi topology (hai VM là tùy chọn)

Để nghiệm thu trình duyệt trên A và FastAPI/Ollama trên B, dùng [hướng dẫn Web
Chat qua LAN](WEB_CHAT_LAN.md). Phiên Web Chat dùng token riêng và giữ nguyên
ranh giới bằng chứng của B4/E11 trước đây.

Với hai VM, đối chiếu cấu hình adapter host-only và firewall theo phần topology trong [thiết lập hai máy](two_machine_setup.md). Trên từng Windows VM, tự kiểm thông tin adapter. Trên B kiểm địa chỉ lắng nghe Ollama như B4.

```powershell
Get-NetIPConfiguration | Select-Object InterfaceAlias,IPv4Address
```

**Bằng chứng.** Lưu topology và cấu hình backend cạnh artifact lượt tương ứng. Nếu hai tiến trình HTTP đã chạy trên một máy thì ghi đúng **hai tiến trình cùng host**. Nếu chỉ có quick ASGI thì ghi **fixture ASGI trong một tiến trình**. Khi chưa chạy HTTP, ghi **chưa chạy HTTP**. Nếu adapter cho thấy NAT/bridge thay vì host-only, chưa xác nhận hai VM cô lập. **Gửi lại:** loại topology đã kiểm và tên artifact liên quan. **Thời gian:** chưa đo.

## B7 · Máy tôi · Kiểm tra trước khi nộp

```powershell
uv run python experiments/check_progress.py
foreach ($step in 'B1','B2','B3') {
    uv run python experiments/check_progress.py --require $step
    if ($LASTEXITCODE) { throw "Thiếu bằng chứng $step" }
}
uv run ruff check .
if ($LASTEXITCODE) { throw 'ruff chưa đạt' }
uv run mypy --strict src
if ($LASTEXITCODE) { throw 'mypy chưa đạt' }
uv run pytest --tb=no
if ($LASTEXITCODE) { throw 'pytest chưa đạt' }
uv run python experiments/report.py --cpufull
if ($LASTEXITCODE) { throw 'Chưa tạo được báo cáo' }
Get-Item docs/bao_cao_cpufull.md,results/tables/report_data_cpufull.json | Select-Object Name,Length
```

**Kiểm tra trước khi nộp.**

- Đối chiếu cả hai split với M9, full test E09, log epoch/cây, cache và SHA nguồn. Mỗi con số có CSV/JSON dẫn nguồn.
- Đọc các mục “chưa chạy”. Ghi lý do cho mục có chủ đích, chẳng hạn E08/E10 dùng `_full` còn so sánh E09 dùng `_cpufull`. Ghi riêng translation thiếu cache, live, manual review hoặc hai VM nếu thiếu bằng chứng.
- Giữ riêng quick, fixture, overnight, pilot, cpufull và full. Chỉ gửi artifact tổng hợp và metadata đã kiểm tra. Với lỗi kiểm thử, gửi tên test và loại lỗi đã làm sạch. **Gửi lại:** checklist, exit code các gate, đường dẫn báo cáo, danh sách mục còn thiếu cùng lý do. **Thời gian:** chưa đo.

## Hướng dẫn trả lời thầy

Mở checklist và bảng đúng scope khi trình bày. Có thể đọc trực tiếp các trường tổng hợp sau sau khi hoàn tất B3.

```powershell
Import-Csv results/tables/e09_source_held_out_cpufull.csv |
    Select-Object model,status,training_scope,n_train,n_val,n_test,f1,f1_ci_low,f1_ci_high
Import-Csv results/tables/m15_protocol_gaps_cpufull.csv |
    Where-Object scope -eq 'cpufull' | Select-Object model,random_f1,held_out_f1
Import-Csv results/tables/e09_source_held_out_source_predictability_cpufull.csv |
    Select-Object accuracy,majority_accuracy,n_sources_train
```

- **“Em đã chạy đến đâu?”** Mở [tổng kết overnight](OVERNIGHT_REPORT.md) cho lịch sử. Với lượt mới, đọc `train_used`, `val_used`, `device`, `mixed_precision_used`, `git_commit` trong metadata, điểm log từ CSV và `n_test` từ E09. Quick/fixture kiểm đường chạy; overnight có giới hạn mẫu; pilot dùng đo thời gian. Thiếu checkpoint, test, live hoặc review thì nói rõ phần đó chưa xác minh.
- **“Vì sao chỉ số cao?”** Nêu F1 cùng CI và đúng split. Đối chiếu F1 random với held-out, baseline độ dài và accuracy dự đoán nguồn so với majority. Chênh lệch có thể liên quan nguồn, độ dài và phân bố nhãn. Kiểm trùng hash chưa loại hết paraphrase hoặc họ bản dịch. Nhãn lành theo nguồn và nhãn tổng hợp có thể nhiễu.
- **“Có an toàn khi triển khai không?”** Trình bày số bỏ lọt và báo sai trên tập đo. CI E09 có điều kiện theo mô hình đã fit. Với E11 chỉ kết luận trên phản hồi đã duyệt, backend đã ghi và topology đã kiểm. `phi3:mini` là model nhỏ; nếu dùng model khác, đọc tên thực trong metadata. Tuyên bố kết quả ở phạm vi nghiên cứu.
