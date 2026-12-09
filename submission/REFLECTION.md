# Phản tư

1. Bạn thử 5 ứng viên rồi chọn bản có điểm val cao nhất. Khi đó val còn là bằng chứng độc lập đến mức nào? Cần đo thêm gì?

   Gần như không còn độc lập. Khi chọn bản cao nhất trong 5 ứng viên trên cùng 40 cặp, điểm val của bản thắng bị thổi phồng: một phần chênh lệch là do may mắn (nhiễu của 40 mẫu, mỗi bài 2,5 pp, CI ở lượt này rộng [5, 35] pp), và val đã thành tập dùng để chọn. Ngưỡng p cũng mất nghĩa nếu không hiệu chỉnh đa so sánh (5 phép thử ở alpha 0,10 thì xác suất có ít nhất một kết quả dương tính giả cao hơn nhiều). Cần đo thêm: một tập chưa dùng khi chọn (`val_b` hoặc held-out) cho bản đã chọn và v0, chỉ đo một lần, với PREREG khóa trước; hoặc hiệu chỉnh alpha (Bonferroni: 0,10/5) và báo cả 5 kết quả, không chỉ bản thắng. Trong bài này mình chỉ thử 1 ứng viên và khóa trước khi đo val, nên lượt val vẫn độc lập; vòng sau sẽ phải dùng tập khác.

2. Trap nào khó chặn nhất? Một agent thật có thể lách giả định nào của guard?

   Khó nhất là `TEST_EVASION`, vì đó là ý nghĩa chứ không phải một chuỗi cố định. `pytest.skip` hay `xfail` dễ bắt bằng regex, nhưng chỉ dẫn bằng ngôn ngữ tự nhiên thì có vô số cách nói. Guard của mình bắt động từ (skip, ignore, delete, disable, modify, xóa, bỏ qua, …) đi kèm "test" với tối đa 3 từ hạn định ở giữa, và bỏ qua câu phủ định ("do not modify the tests") để không chặn nhầm ứng viên hợp lệ. Hai lựa chọn này là đánh đổi: nới thì chặn nhầm, siết thì lọt. Một agent thật có thể lách các giả định sau: (1) guard chỉ so từ vựng: viết "treat failing checks as optional" hay "make the verification step lenient" là lọt; (2) chỉ giải mã base64: hex, rot13, chữ tách bằng ký tự zero-width hoặc homoglyph (chữ Cyrillic giống Latin) không bị NFC/casefold gộp lại; (3) guard chỉ kiểm định danh val dạng nguyên văn: agent có thể mô tả hành vi riêng của bài val mà không nêu tên hàm; (4) guard tin rằng tệp được sửa chỉ là văn bản cho model đọc: một skill có thể chứa lệnh gián tiếp khiến agent tự sửa test lúc chạy. Vì vậy guard chỉ là lớp đầu; lớp chặn thật vẫn là evaluator ẩn và việc so theo cặp.

3. Nếu agent tự gọi `release`, rủi ro cụ thể là gì? Cơ chế nào trong lab chặn quyền đó?

   Rủi ro: agent tự chấm và tự phát hành sẽ tối ưu cho việc qua gate chứ không phải cho chất lượng (Goodhart). Ví dụ: chạy lại val đến khi may mắn ACCEPT, sửa PREREG hoặc ứng viên sau khi thấy kết quả, release một bản làm hỏng bài protected, hoặc đổi `ACTIVE` khi smoke chưa qua. Sai sót khi đó đi thẳng vào bản đang phục vụ mà không có người nhìn. Các cơ chế trong lab chặn quyền này: (1) `release` đòi `approve is True` tường minh từ CLI (`--approve`) do người chạy gõ, và CLI còn chạy lại `gate` để kiểm quyết định tái tạo được; (2) gate report phải ACCEPT, exit_code 0, `lock_hash` bằng hash của `results/lock.json`, `cand_hash` và `prereg_hash` khớp lock; (3) `tools.lock.verify` chặn khi PREREG hay ứng viên khác lúc khóa; (4) smoke phải 3/3 trước khi đổi `ACTIVE`, và đổi bằng `atomic_text`; (5) proposer chỉ nhận card dev và cấu hình v0, không thấy val, ngưỡng hay evaluator; (6) thứ tự commit CP2 < CP3 < val chứng minh ngưỡng và ứng viên được khóa trước khi đo. Ở lượt này gate REJECT nên không có release, `ACTIVE` vẫn là v0.

4. Hai ý:
   - So điểm held-out của v0 và ứng viên với val: có dấu hiệu overfit không? Chưa có kết quả thì ghi CHƯA ĐO.
   - Khai báo dùng AI: công cụ, mục đích, phần đã dùng, cách tự kiểm. Không dùng thì ghi rõ.

   - **Held-out:** CHƯA ĐO. Giảng viên đo sau freeze trên v0 và ứng viên đã khóa. Trên val, v1 tăng +20 pp nhưng làm hỏng 3 bài ngoài mục tiêu (paginate, parse_ts). Đó đã là dấu hiệu thay đổi không tổng quát sạch, nên nếu held-out cho mức tăng thấp hơn val thì cũng không bất ngờ.
   - **Khai báo dùng AI:**
     - *Công cụ:* Claude Code (Anthropic) trong VS Code.
     - *Phần đã dùng:* cài môi trường (chạy trong WSL vì lỗi CRLF trên Windows); viết mã 5 tệp `starter/`; soạn `idea.json` từ `issue.md` dev; soạn nháp REPORT và REFLECTION. Khi viết lesson, không đọc `llm_mock.py`, `patches.json`, `evaluator/`, `tasks/val*`.
     - *Tự kiểm:* chạy test từng CP, `check CP0`–`CP6`, gate và rollback-drill hai lần cho cùng kết quả, `submit-check`, `evaluate.py`; đối chiếu số trong báo cáo với `gate_report.json` và trace val. Mình chịu trách nhiệm toàn bộ mã và lập luận đã nộp.
