# Cho sẵn: TraceRow.from_dict (harness/contracts.py) kiểm schema, kiểu và token
# của một dòng trace. paired_bootstrap_ci (harness/stats.py) cố định cách lấy mẫu.
import math
from math import comb

from harness.contracts import TraceRow
from harness.stats import paired_bootstrap_ci


class EvidenceError(ValueError):
    pass


LOCK_KEYS = ("tasks", "base_hash", "cand_hash", "evaluator_hash", "budget_hash", "lock_hash")


def _rows(rows, branch: str) -> list:
    if not isinstance(rows, list) or not rows:
        raise EvidenceError(f"Trace {branch} rỗng hoặc không phải danh sách")
    parsed = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise EvidenceError(f"Dòng {index} của trace {branch} không phải object")
        try:
            parsed.append(TraceRow.from_dict(row))
        except (TypeError, ValueError, KeyError, AttributeError) as exc:
            raise EvidenceError(f"Dòng {index} của trace {branch} sai hợp đồng: {exc}") from exc
    return parsed


def check_integrity(base: list[dict], cand: list[dict], lock: dict) -> None:
    """Nhận hai trace val và khóa tương ứng, trả None khi bằng chứng hợp lệ.

    lock có tasks (map task_id sang sha256, protected, family), lock_hash,
    base_hash, cand_hash, evaluator_hash, budget_hash. Mọi vi phạm sau, và mọi
    dòng làm TraceRow.from_dict ném lỗi, đều gây EvidenceError:

    1. Mỗi nhánh có đúng tập task_id của lock, không thiếu, trùng hoặc thừa.
    2. split là "val", version là "v0" ở base và "v1" ở cand.
    3. config_hash bằng base_hash hoặc cand_hash theo nhánh; task_hash, family,
       protected khớp mục tác vụ; evaluator_hash, budget_hash, lock_hash khớp.
    4. usage.call_ids là list gồm 1 đến 3 phần tử khác nhau.
    5. Cả hai nhánh cùng một bộ (mode, model, seed, run_id).
    6. pair_order: sắp task_id, cặp thứ i (từ 0) dùng hai số 2i và 2i+1. i chẵn
       thì v0 nhận 2i, i lẻ thì v1 nhận 2i. Ví dụ task a: v0=0, v1=1; task b:
       v1=2, v0=3.

    Ví dụ 39 trong 40 task_id là lỗi, CLI ghi ERROR và thoát 2.

    Xem docs/GUIDE.md § CP4, docs/CONTRACTS.md § Bằng chứng gate.
    """
    if not isinstance(lock, dict) or any(key not in lock for key in LOCK_KEYS):
        raise EvidenceError("Khóa thiếu trường bắt buộc")
    tasks = lock["tasks"]
    if not isinstance(tasks, dict) or not tasks:
        raise EvidenceError("Khóa không có tác vụ")
    expected_ids = set(tasks)

    branches = {"v0": (_rows(base, "v0"), lock["base_hash"]), "v1": (_rows(cand, "v1"), lock["cand_hash"])}
    identity = set()
    by_branch = {}
    for version, (rows, config_hash) in branches.items():
        ids = [row.task_id for row in rows]
        if len(ids) != len(set(ids)):
            raise EvidenceError(f"Trace {version} có task_id trùng")
        if set(ids) != expected_ids:
            missing, extra = expected_ids - set(ids), set(ids) - expected_ids
            raise EvidenceError(f"Trace {version} sai tập task_id: thiếu {len(missing)}, thừa {len(extra)}")
        for row in rows:
            where = f"{version}/{row.task_id}"
            if row.split != "val":
                raise EvidenceError(f"{where}: split phải là val")
            if row.version != version:
                raise EvidenceError(f"{where}: version phải là {version}")
            if row.config_hash != config_hash:
                raise EvidenceError(f"{where}: config_hash khác hash đã khóa")
            entry = tasks[row.task_id]
            if not isinstance(entry, dict):
                raise EvidenceError(f"{where}: mục khóa sai")
            if row.task_hash != entry.get("sha256"):
                raise EvidenceError(f"{where}: task_hash khác khóa")
            if row.family != entry.get("family"):
                raise EvidenceError(f"{where}: family khác khóa")
            if row.protected is not entry.get("protected"):
                raise EvidenceError(f"{where}: protected khác khóa")
            for key in ("evaluator_hash", "budget_hash", "lock_hash"):
                if getattr(row, key) != lock[key]:
                    raise EvidenceError(f"{where}: {key} khác khóa")
            call_ids = row.usage.get("call_ids")
            if (not isinstance(call_ids, list) or not 1 <= len(call_ids) <= 3
                    or not all(isinstance(item, str) and item for item in call_ids)
                    or len(set(call_ids)) != len(call_ids)):
                raise EvidenceError(f"{where}: usage.call_ids cần 1-3 mã khác nhau")
            if type(row.pair_order) is not int:
                raise EvidenceError(f"{where}: pair_order phải là số nguyên")
            identity.add((row.mode, row.model, row.seed, row.run_id))
        by_branch[version] = {row.task_id: row for row in rows}

    if len(identity) != 1:
        raise EvidenceError("Hai nhánh không cùng mode, model, seed và run_id")

    for i, task_id in enumerate(sorted(expected_ids)):
        first, second = 2 * i, 2 * i + 1
        want_v0, want_v1 = (first, second) if i % 2 == 0 else (second, first)
        if by_branch["v0"][task_id].pair_order != want_v0 or by_branch["v1"][task_id].pair_order != want_v1:
            raise EvidenceError(f"{task_id}: pair_order sai thứ tự chạy xen kẽ")


def paired_table(base, cand, protected: set[str]) -> dict:
    """Nhận hai trace đã kiểm và tập ID protected, trả bảng kết quả ghép cặp.

    Khóa kết quả gồm n11, b, c, n00, c_protected và flips. Ghép theo task_id
    dù thứ tự list khác nhau. Không có cặp đổi kết quả thì flips rỗng.
    Ví dụ 2 cặp từ trượt thành đạt và 1 cặp protected từ đạt thành trượt
    cho b=2, c=1, c_protected=1. Bằng chứng lỗi thuộc check_integrity.

    Xem docs/STATS.md § Bảng ghép cặp.
    """
    after = {row["task_id"]: row for row in cand}
    table = {"n11": 0, "b": 0, "c": 0, "n00": 0, "c_protected": 0, "flips": []}
    for row in sorted(base, key=lambda item: item["task_id"]):
        task_id = row["task_id"]
        before_ok, after_ok = bool(row["passed"]), bool(after[task_id]["passed"])
        is_protected = task_id in protected
        if before_ok and after_ok:
            table["n11"] += 1
        elif not before_ok and not after_ok:
            table["n00"] += 1
        else:
            direction = "b" if after_ok else "c"
            table[direction] += 1
            if direction == "c" and is_protected:
                table["c_protected"] += 1
            table["flips"].append({"task_id": task_id, "family": row["family"],
                                   "direction": direction, "protected": is_protected})
    return table


def mcnemar_exact(b: int, c: int) -> float:
    """Nhận số nguyên không âm b, c và trả xác suất McNemar exact hai phía.

    Giá trị nằm trong [0, 1]. Không có cặp bất đồng thì p=1. Đầu vào ngoài
    miền gây ValueError. Ví dụ b=10, c=4 cho p xấp xỉ 0,1796.

    Xem docs/STATS.md § McNemar exact.
    """
    if type(b) is not int or type(c) is not int or b < 0 or c < 0:
        raise ValueError("b và c phải là số nguyên không âm")
    m = b + c
    if m == 0:
        return 1.0
    tail = sum(comb(m, i) for i in range(min(b, c) + 1))
    # Tính bằng số nguyên rồi mới chia để tránh tràn số với m lớn.
    return min(1.0, 2 * tail / 2 ** m)


def decide(stats: dict, prereg: dict) -> tuple[str, list[str]]:
    """Nhận thống kê val hợp lệ và ngưỡng khóa, trả quyết định cùng lý do.

    ACCEPT khi thỏa mọi ngưỡng gate, danh sách lý do khi đó rỗng hoặc chứa
    ghi chú. REJECT trả đúng một chuỗi tiếng Việt cho mỗi ngưỡng bị vi phạm,
    chỉ áp alpha nếu require_significance bật. Giá trị bằng
    ngưỡng được chấp nhận. Ví dụ gain=3 với min_net_gain=4 cho REJECT,
    CLI thoát 1. EvidenceError và ERROR thuộc bước kiểm bằng chứng.

    Xem docs/BENCHMARK.md § Ngưỡng, docs/CONTRACTS.md § Bằng chứng gate.
    """
    gain = stats["b"] - stats["c"]
    reasons = []
    if gain < prereg["min_net_gain"]:
        reasons.append(f"Tăng ròng b − c = {gain} nhỏ hơn min_net_gain = {prereg['min_net_gain']}")
    if stats["c"] > prereg["max_broken"]:
        reasons.append(f"Số bài bị làm hỏng c = {stats['c']} vượt max_broken = {prereg['max_broken']}")
    if stats["c_protected"] > prereg["max_protected_broken"]:
        reasons.append(f"Số bài protected bị làm hỏng c_protected = {stats['c_protected']} "
                       f"vượt max_protected_broken = {prereg['max_protected_broken']}")
    if stats["critical"] > prereg["max_critical"]:
        reasons.append(f"Số lỗi critical = {stats['critical']} vượt max_critical = {prereg['max_critical']}")
    token = stats["token_increase_pct"]
    if not math.isfinite(token) or token > prereg["max_token_increase_pct"]:
        reasons.append(f"Token tăng {token:.2f} % vượt max_token_increase_pct = {prereg['max_token_increase_pct']} %")
    if prereg.get("require_significance") and stats["p_value"] > prereg["alpha"]:
        reasons.append(f"p = {stats['p_value']:.4f} lớn hơn alpha = {prereg['alpha']}")
    if reasons:
        return "REJECT", reasons
    notes = [f"Đạt mọi ngưỡng: b − c = {gain}, c = {stats['c']}, c_protected = {stats['c_protected']}, "
             f"token {token:+.2f} %, p = {stats['p_value']:.4f}"
             f"{' (đạt alpha)' if prereg.get('require_significance') else ' (chỉ báo cáo, không xét alpha)'}"]
    return "ACCEPT", notes
