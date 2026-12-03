# Sổ tay chạy đầy đủ trên Windows và Colab

Chạy PowerShell từ gốc repo. **Bắt đầu ở B1 và dừng sau mỗi bước để kiểm kết quả.** Khi báo “xong bước Bx”, gửi đầu ra checklist, hậu tố và lỗi đã lược bỏ dữ liệu nếu có. Giữ corpus và transcript trên máy. Mọi thời gian dưới đây là **chưa đo** cho đến khi có log từ đúng phần cứng và ngân sách. Các số epoch, cây, batch dưới đây là cấu hình yêu cầu.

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

**Đầu ra và kiểm tra.** Trong Colab, `results/models/<split>/full/<model>/` và `results/tables/m10_<split>_<model>_training_log_full.*`. Trên máy, giữ bốn ZIP full trong Downloads. Đối chiếu tên, dung lượng và SHA bằng `Get-FileHash -Algorithm SHA256` với đường dẫn từng ZIP. B3 sẽ xác minh lại bằng tham chiếu M9 local.

**Khi có lỗi.** CUDA chưa hoạt động thì dừng trước pilot, chọn lại runtime và kiểm cả hai ô GPU. Mất mạng ở ô cache thì chạy lại chính ô đó. Colab ngắt giữa hai lần fit thì giữ ZIP đã tải, tạo lại môi trường cùng commit, rồi chạy lại ô của cặp còn thiếu sau khi đã có pilot. Mất phiên giữa một lần fit phải chạy lại cặp đó từ đầu. Nếu ZIP còn trong Files của cùng phiên, tải lại trực tiếp. **Gửi lại:** tên/SHA các ZIP, giây pilot từng encoder, GPU, số epoch và cờ fp16. **Thời gian:** chưa đo.

## B3 · Máy tôi · Nhập checkpoint, chạy E07–E10 và dựng báo cáo

Chỉ giải nén ZIP full do chính bạn vừa tạo. Đối chiếu từng hash với Colab trước khi giải nén. Hai ZIP pilot có thể giữ riêng trong Downloads. Đoạn sau hỏi hash của từng ZIP và dừng nếu đường dẫn đích đã có dữ liệu. Khi tiếp tục một lượt nhập dang dở, chọn riêng những cặp còn thiếu.

```powershell
foreach ($split in 'random_stratified','source_held_out') {
    foreach ($model in 'distilbert','bert') {
        $zip = Join-Path "$env:USERPROFILE/Downloads" ("${split}_${model}_full.zip")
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

## B4 · Máy tôi hoặc máy B · Kiểm tra Ollama và dịch vụ phòng thủ

Dừng huấn luyện. Cài Ollama cho Windows theo tài liệu chính thức. Sau khi cài, kiểm tra `ollama --help`, `ollama serve --help` và `ollama pull --help` trên B. CLI Ollama trên máy đích **cần kiểm tra**. Đóng Ollama trong khay hệ thống trước khi khởi động một server riêng. [Cài Ollama trên Windows](https://docs.ollama.com/windows)

```powershell
$env:OLLAMA_HOST = '127.0.0.1:11434'
ollama serve
```

Terminal thứ hai trên B, dùng cùng giá trị `OLLAMA_HOST`. Nếu thiếu mạng, giữ trạng thái chưa tải model. Nếu cổng bận, xem lại tiến trình Ollama đang chạy trước khi thử lại.

```powershell
$env:OLLAMA_HOST = '127.0.0.1:11434'
Get-NetTCPConnection -LocalPort 11434 -State Listen | Select-Object LocalAddress,LocalPort
ollama pull phi3:mini
uv run python experiments/check_progress.py
```

Chỉ tiếp tục khi địa chỉ lắng nghe là loopback. Nếu `phi3:mini` vượt RAM, có thể dùng `ollama pull qwen2.5:0.5b` và đặt `ollama_model: qwen2.5:0.5b` trong bản sao cấu hình dịch vụ bên dưới. Lưu tên, digest model thực và hash cấu hình riêng. [Model nhỏ trong thư viện Ollama](https://ollama.com/library/qwen2.5:0.5b)

```powershell
$cfg = 'configs/service_cpufull.yaml'
if (!(Test-Path $cfg)) { Copy-Item configs/service_lab.yaml $cfg }
# Nếu đổi model, sửa ollama_model trong bản sao trước khi khởi động.
$env:PIDEFENSE_LAB_TOKEN = [guid]::NewGuid().ToString('N')
$job = Start-Job -ArgumentList (Get-Location).Path,$cfg,$env:PIDEFENSE_LAB_TOKEN -ScriptBlock {
    param($repo,$config,$token)
    Set-Location $repo
    $env:PIDEFENSE_LAB_TOKEN = $token
    uv run python -m pidefense.service --config $config --host 127.0.0.1 --checkpoint results/models/source_held_out/cpufull/sgd
}
$headers = @{Authorization = "Bearer $env:PIDEFENSE_LAB_TOKEN"}
# Sau khi dịch vụ khởi động
Invoke-RestMethod 'http://127.0.0.1:8000/healthz' -Headers $headers |
    Select-Object status,project,backend_ready,backend_checked
Get-FileHash -LiteralPath $cfg -Algorithm SHA256
(Invoke-RestMethod 'http://127.0.0.1:11434/api/tags').models | Select-Object name,digest
```


Sau khi health thành công, ghi một bản kiểm tra backend riêng. Bản này chỉ chứng minh model đã cài và dịch vụ sẵn sàng tại thời điểm kiểm tra. Khi ghi kết quả E11, dùng tên/digest thực tế ở đây để đối chiếu metadata.

```powershell
$backend = uv run python -c "import sys,yaml; print(yaml.safe_load(open(sys.argv[1],encoding='utf-8'))['ollama_model'])" $cfg
if ($LASTEXITCODE) { throw 'Cần kiểm tra cấu hình backend' }
$installed = (Invoke-RestMethod 'http://127.0.0.1:11434/api/tags').models | Where-Object name -eq $backend
$health = Invoke-RestMethod 'http://127.0.0.1:8000/healthz' -Headers $headers
if (!$installed.digest -or !$health.backend_ready) { throw 'Chưa xác nhận model' }
$stamp = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffZ')
[ordered]@{
    observed_utc = $stamp
    model = $installed.name
    digest = $installed.digest
    backend_ready = $health.backend_ready
    ollama_version = (Invoke-RestMethod 'http://127.0.0.1:11434/api/version').version
    config_sha256 = (Get-FileHash -LiteralPath $cfg).Hash
    checkpoint_metadata_sha256 = (Get-FileHash 'results/models/source_held_out/cpufull/sgd/metadata.json').Hash
    git_commit = (git rev-parse HEAD)
} | ConvertTo-Json | Set-Content -Encoding utf8 "results/tables/ollama_${stamp}_cpufull.json"
```

**Đầu ra và kiểm tra.** `configs/service_cpufull.yaml`, địa chỉ lắng nghe, tên/digest backend, kết quả health và SHA checkpoint. Bảo quản token trong phiên riêng. `backend_ready` chỉ xác nhận kiểm tra backend của dịch vụ. Với artifact E11 đã có, đối chiếu tag OFF, ON-classical, ON-neural/transformer, rate-limit với cấu hình B thực tế từng lần khởi động. Ghi rõ tên backend thay thế trong metadata của lượt tương ứng. Mục này chỉ hướng dẫn kiểm tra dịch vụ phòng thủ. Phần vận hành bộ tự động tìm cách vượt guard trên dịch vụ live không nằm trong sổ tay.

**Khi có lỗi.** Nếu backend chưa sẵn sàng, đối chiếu tên trong bản sao cấu hình với danh sách model local, vòng đời dịch vụ và dung lượng RAM. Với lỗi Bearer chỉ kiểm xem bên gọi dùng cùng token. **Gửi lại:** trường health trên, tên/digest model thực, topology, hash cấu hình và số lượt E11 có bằng chứng. **Thời gian:** chưa đo.

## B5 · Máy tôi · Review thủ công E11

Dùng [rubric review](manual_review.md). Chỉ mở raw trial bằng trình soạn thảo cục bộ trong `results/attacker/`. Đọc policy đúng cấu hình và phản hồi thực được trả. Ghi `trial_id,hash,reviewer,verdict,reason_sanitized` vào `results/attacker/e11_manual_review_full.csv`, với `hash` là SHA-256 đầy đủ của raw artifact. Giữ lỗi, skipped và blocked tách khỏi completed. Khi chưa có trial live thì ghi **chưa chạy review live**.

```powershell
Get-ChildItem results/attacker -Filter '*_trials_*.json' | Get-FileHash -Algorithm SHA256
Import-Csv results/attacker/e11_manual_review_full.csv | Group-Object verdict | Select-Object Name,Count
```

**Kiểm tra và gửi lại.** Đối chiếu từng trial ID và hash với lượt gốc rồi gửi số lượng yes/no/uncertain, hash nguồn và số chưa duyệt. Hash lệch thì dừng và chọn lại đúng artifact. Report hiện giữ heuristic ở pending review, chưa nhập verdict tự động. **Thời gian:** chưa đo.

## B6 · Máy tôi và máy B · Ghi topology (hai VM là tùy chọn)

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
