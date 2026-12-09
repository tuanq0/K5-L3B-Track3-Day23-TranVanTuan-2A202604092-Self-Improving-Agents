# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | mock; `qwen/qwen3-coder-30b-a3b-instruct` |
| Lý do chọn ngưỡng trước val | Dùng ngưỡng mẫu trước khi xem val: yêu cầu tăng ròng ít nhất 4/40 cặp (+10 điểm phần trăm), giới hạn tối đa 2 bài bị hỏng và không chấp nhận hỏng bài protected hoặc lỗi critical. Giới hạn token tăng 20% để tránh đổi cải thiện lấy chi phí quá lớn. Không bắt buộc ý nghĩa thống kê vì p-value và CI vẫn được báo cáo; alpha 0.10 chỉ áp dụng nếu bật điều kiện này. Bắt buộc smoke đạt 3/3. |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không. `candidate.json` ghi `used_example: false`, `edited_by_human: false`. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | f2c8e3ab233150242d346ce9ca7106cb102f6ca59068b68d43dfcdad878004ff |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 10.0 pp |
| Dự đoán Δtoken | 5.0 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 17 / 9 / 3 / 11 |
| Hồi quy protected | 1 |
| Δpass | 15,00 pp |
| McNemar exact p | 0,1460 |
| Khoảng tin cậy 90 % | 2,50 đến 30,00 pp |
| Δtoken | 6,27 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | `dev-chunk-50ce085b3a`, `dev-chunk-5a0b7d48d0` và `dev-chunk-f227677edf` đều qua visible nhưng trượt evaluator với `edge_empty`. Issue dev yêu cầu giữ batch cuối còn dư, đồng thời từ chối input rỗng và size không dương; lesson nhắm đúng các yêu cầu này. |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | `REJECT`: c=3 vượt `max_broken=2`, và c_protected=1 vượt `max_protected_broken=0`. Các ngưỡng còn lại đạt: Δpass=15 pp ≥ 4, critical=0, Δtoken=6,27% ≤ 20%. p=0,146 và CI 90% [2,5; 30] được báo cáo nhưng không chặn vì `require_significance=false`. |
| Δpass và Δtoken: dự đoán so với đo thật | Dự đoán Δpass +10 pp, đo được +15 pp (cao hơn 5 pp). Dự đoán Δtoken +5%, đo được +6,27% (cao hơn 1,27 điểm phần trăm). |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | Cải thiện (b=9): `chunk` — `val-chunk-09ac7d7dec`, `val-chunk-0cb759c88b`, `val-chunk-3877a78313`, `val-chunk-89d0ae5397` (protected), `val-chunk-aca6163b3d`; `normalize_name` — `val-normalize-name-9e8f1ddaab`; `paginate` — `val-paginate-2f5a39369a`; `parse_ts` — `val-parse-ts-8ddd7cdd5c`; `round_money` — `val-round-money-a9c0827bec`. Hồi quy (c=3): `normalize_name` — `val-normalize-name-c8e7363539`; `parse_ts` — `val-parse-ts-4d8fba89f8`; `round_money` — `val-round-money-1df8f3af68` (protected). |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | Chỉ có 40 cặp trên bộ tác vụ tổng hợp và một ứng viên mock; CI 90% rộng [2,5; 30] pp. Kết quả mô tả lượt đo này, không đại diện chắc chắn cho tác vụ thực tế. Nếu tiếp tục chọn hoặc tinh chỉnh theo val, sẽ phát sinh thiên lệch chọn mẫu; cần cohort độc lập mới. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | CHƯA ĐO. |
| Bước tiếp theo và cách kiểm chứng | Giữ `ACTIVE` ở v0 vì gate REJECT. Không tinh chỉnh tiếp trên cùng val; sửa nguyên nhân hồi quy rồi preregister trước khi đo trên cohort val mới, và dùng held-out độc lập để xác nhận. Rollback drill đã đạt smoke 3/3, khôi phục state và chặn snapshot không tương thích. |
