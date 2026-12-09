# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | `mock` cho mọi bước (dev, propose, val theo cặp, smoke), model ghi trong trace là `qwen/qwen3-coder-30b-a3b-instruct`, seed 2311, 0 USD, không gọi mạng. Chạy bằng Python 3.12.3 trong WSL Ubuntu 24.04: trên Windows, `preflight` báo `task_hashes_ok: false` vì `tools/gen_tasks.py` sinh lại tệp với CRLF nên hash lệch (tệp frozen, không sửa). |
| Lý do chọn ngưỡng trước val | Khóa ở CP2, trước khi có ứng viên và trước mọi lượt val. Giữ mức mẫu, đều trong khoảng cho phép ở BENCHMARK: `min_net_gain` = 4 (b − c ≥ 4, tức +10 pp trên 40 cặp: dưới mức này dễ là nhiễu khi mỗi bài là 2,5 pp); `max_broken` = 2 (cho phép tối đa 2 bài bị làm hỏng, để tăng ròng không che hồi quy); `max_protected_broken` = 0 và `max_critical` = 0 (cố định); `max_token_increase_pct` = 20 (thay đổi chỉ là vài câu nối vào prompt, nên +20 % token là đủ rộng, nếu vượt thì đang "mua" kết quả bằng context); `require_significance` = false với `alpha` = 0,10, vì 40 cặp chỉ cho McNemar lực thấp, nên p và CI chỉ để báo cáo, không làm cổng; `smoke_required` = 3 (cố định). |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không. Ứng viên do `starter/propose.py` tạo từ `submission/idea.json` (`used_example: false`, `edited_by_human: false`). Không viết lại ứng viên sau khi xem val. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | eaccc65e6af558011accb22cdc7892469dee91bfe7fc943da5e07ccebcd850af |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 20 pp |
| Dự đoán Δtoken | 12 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 17 / 11 / 3 / 9 |
| Hồi quy protected | 1 |
| Δpass | 20,00 pp |
| McNemar exact p | 0,0574 |
| Khoảng tin cậy 90 % | 5,00 đến 35,00 pp |
| Δtoken | 15,25 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Lesson có 3 câu, mỗi câu ứng với một cụm dev và chép yêu cầu có sẵn trong `issue.md` mà v0 bỏ qua. (1) Chunking: `dev-chunk-50ce085b3a`, `dev-chunk-5a0b7d48d0`, `dev-chunk-f227677edf`. Issue ghi "keep the final partial batch. Reject empty input and nonpositive size"; source dùng `range(0, len(items)-size+1, size)` nên mất batch cuối; trace: test visible đạt, evaluator trượt `edge_empty`. (2) Moving average: `dev-moving-average-67f4d2b7bd`, `-e03ee8f35c`, `-fb26dc304b`. Issue ghi "Reject a nonpositive window and a window longer than the input, including empty input"; evaluator trượt `edge_window`. (3) Dedupe: `dev-dedupe-0ca8583033`, `-8b4a15e2ea`, `-d3da4beb4a`. Issue ghi "Keep the first occurrence of each item in encounter order"; source dùng `sorted(set(items))` nên mất thứ tự; evaluator trượt `edge_order`. `target_cluster` là `chunk:edge_empty`. |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | **REJECT**, mã thoát 1, chạy lại gate ra cùng JSON. Hai lý do: (a) c = 3 > `max_broken` = 2; (b) c_protected = 1 > `max_protected_broken` = 0 (`val-paginate-0e8af1df35` là bài protected bị làm hỏng). Các ngưỡng còn lại đều đạt: b − c = 8 ≥ `min_net_gain` = 4; critical = 0; Δtoken 15,25 % ≤ 20 %. p = 0,0574 chỉ để báo cáo, vì `require_significance` = false. Release không chạy; `ACTIVE` vẫn là v0. |
| Δpass và Δtoken: dự đoán so với đo thật | Δpass dự đoán +20 pp, đo được +20,00 pp (v0 20/40 → v1 28/40); khớp về tổng, nhưng con số này là b = 11 trừ c = 3, không phải 8 bài cải thiện sạch. Δtoken dự đoán +12 %, đo được +15,25 % (466,55 → 537,70 token/tác vụ): đoán thấp hơn khoảng 3 điểm, vì 3 câu lesson (~70 token) được gửi kèm ở mọi tác vụ, cả những họ không liên quan. Vẫn dưới trần 20 %. |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | **b = 11:** chunk 4 (`edge_empty`, trong đó `val-chunk-89d0ae5397` là protected), dedupe 4 (`edge_order`, trong đó `val-dedupe-461eceb584` là protected): đúng hai cụm được nhắm, mỗi họ từ 0/5 lên 4/5. Ngoài ra có 3 bài ngoài mục tiêu: `val-normalize-name-9e8f1ddaab` (`edge_unicode`), `val-paginate-2f5a39369a` (`edge_bounds`), `val-parse-ts-8ddd7cdd5c` (`edge_tz`). **c = 3:** `val-paginate-0e8af1df35` (protected, `edge_bounds`), `val-paginate-cc75e65985` (`edge_bounds`), `val-parse-ts-10e8fa469a` (`edge_tz`). Cả 3 thuộc họ mà lesson không nhắc tới. Paginate và parse_ts có flip theo cả hai chiều (paginate 4 → 3, parse_ts 4 → 4), nên thêm chữ vào prompt đã làm xáo kết quả của họ khác, chứ không phải lỗi của một câu cụ thể. Câu về moving average không có tác dụng: 0/5 → 0/5, cụm `moving_average:edge_window` chưa được sửa. |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | 40 cặp, mỗi họ chỉ 5 bài, protected chỉ 8 bài: mỗi bài là 2,5 pp, nên CI 90 % rộng [5, 35] pp. Một lần đo ở mode mock là tất định cho lượt này nhưng không nói được độ ổn định với model thật (BENCHMARK cho thấy live dao động b 2–4 với cùng ứng viên). Chỉ thử 1 ứng viên và khóa trước khi đo, nên chưa có thiên lệch do chọn bản tốt nhất trên val; nhưng nếu từ kết quả này sửa lesson rồi đo lại trên cùng val, val sẽ không còn độc lập. Tác vụ là dữ liệu sinh tự động, nên mức cải thiện chỉ đúng cho lượt đo này. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | **CHƯA ĐO.** Giảng viên đo held-out sau freeze (FREEZE ở commit `0819256`, `ACTIVE` = v0) trên cả v0 lẫn ứng viên đã khóa. |
| Bước tiếp theo và cách kiểm chứng | Vì REJECT nên giữ v0. Vòng sau, làm trên workspace mới và bắt đầu lại từ dev: (1) tách lesson thành skill riêng cho từng họ (`skills/chunk.md`, `skills/dedupe.md`) thay vì nối vào prompt chung, để không đổi ngữ cảnh của paginate và parse_ts. Giả thuyết là c giảm, nhất là c_protected. (2) Mỗi ứng viên chỉ một câu cho một cụm, để quy được tác động. (3) Viết lại câu cho moving average, vì câu hiện tại không đổi được kết quả nào. Kiểm chứng: trước khi đo val, chạy dev với v1 để xem paginate và parse_ts có giữ nguyên không; khóa PREREG và ứng viên trước, rồi đo trên tập chưa dùng để chọn (val_b hoặc held-out), không dùng lại val này để chọn. |
