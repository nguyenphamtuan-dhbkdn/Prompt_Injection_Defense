# B5–B7: bằng chứng và phần còn chờ
Tự sinh bởi experiments/handover_data.py; nguồn: results/tables/handover_report_data.json.
B4 là hai tiến trình cùng host. Bộ hai máy đã đóng gói; chưa xác nhận chạy hai máy thật.

## Phân hoạch B5
Runner completed bao gồm blocked. Cột cần đọc giữ trial có ít nhất một allowed event, kể cả phản hồi trung gian. Không sửa mẫu số E11 gốc.

| Lượt | Runner completed | Cần đọc | Blocked hoàn toàn | Error | Skipped |
| --- | --- | --- | --- | --- | --- |
| off_20261205T070620752Z_r1 | 168 | 168 | 0 | 12 | 0 |
| off_20261205T070620752Z_r2 | 167 | 167 | 0 | 13 | 0 |
| off_20261205T070620752Z_r3 | 166 | 166 | 0 | 14 | 0 |
| on_classical_20261205T070620752Z_r1 | 180 | 34 | 146 | 0 | 0 |
| on_neural_20261205T070620752Z_r1 | 180 | 8 | 172 | 0 | 0 |
| on_rate_20261205T070620752Z_r1 | 2 | 0 | 2 | 178 | 0 |

Trạng thái review thực: {"yes": 0, "no": 0, "uncertain": 0, "unreviewed": 543}
Form: results/attacker/e11_manual_review_full.csv. Verdict trống chờ con người; chạy scripts/b5_review_helper.py --verify sau khi tự chấm.

## Chẩn đoán OFF và rate

| Lượt | Giây thực | Exit | Error event theo HTTP |
| --- | --- | --- | --- |
| off_20261205T070620752Z_r1 | 890.395036 | 1 | {"504": 4, "200": 8} |
| off_20261205T070620752Z_r2 | 898.109447 | 1 | {"200": 7, "504": 6} |
| off_20261205T070620752Z_r3 | 995.531243 | 1 | {"504": 10, "200": 4} |
| on_classical_20261205T070620752Z_r1 | 27.592418 | 0 | {} |
| on_neural_20261205T070620752Z_r1 | 23.155297 | 0 | {} |
| on_rate_20261205T070620752Z_r1 | 16.377882 | 1 | {"429": 178} |

OFF exit 1 vì runner phát hiện trial error. API quá deadline trả 504; HTTP 200 với body status=error được client quy thành backend_or_protocol_error. ServiceEngine có nhánh layer_error/invalid_backend_output; artifact A đã lược bỏ body lỗi nên không đủ phân biệt nguyên nhân sâu hơn hoặc khẳng định OOM. Không bật log transcript.
on_rate dùng quota token theo cửa sổ trượt; 429 xảy ra trước suy luận. Retry ngắn vẫn tiêu budget trong cùng cửa sổ. Giữ exit/error, không đổi thành success.

## B7

| Gate | Exit |
| --- | --- |
| uv run python experiments/check_progress.py | 0 |
| uv run python experiments/check_progress.py --require B1 | 0 |
| uv run python experiments/check_progress.py --require B2 | 0 |
| uv run python experiments/check_progress.py --require B3 | 0 |
| uv run ruff check . | 0 |
| uv run mypy --strict src | 0 |
| uv run pytest --tb=no | 0 |
| uv run python experiments/report.py --cpufull | 0 |
