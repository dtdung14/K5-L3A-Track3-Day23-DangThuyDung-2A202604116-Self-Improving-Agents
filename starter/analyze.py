import json
from dataclasses import dataclass


class SplitError(ValueError):
    pass


@dataclass
class Cluster:
    key: str
    task_ids: list[str]
    evidence: list[dict]
    hypothesis: str = ""
    split: str = "dev"


def load_dev_trace(path: str) -> list[dict]:
    """Đọc tệp UTF-8 JSONL tại path, trả danh sách object theo thứ tự tệp.

    Bỏ dòng trắng, tệp rỗng cho danh sách rỗng. Một dòng thiếu split hoặc
    có split khác dev làm hỏng cả lượt đọc và gây SplitError. Tệp thiếu gây
    OSError, JSON lỗi gây ValueError. Ví dụ 2 dòng dev và 1 dòng trắng cho 2 row.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Tác vụ và trace.
    """
    rows = []
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            row = json.loads(line)  # json.JSONDecodeError là một ValueError
            if not isinstance(row, dict):
                raise ValueError(f"Dòng {number} không phải object JSON")
            if row.get("split") != "dev":
                raise SplitError(f"Dòng {number} có split {row.get('split')!r}, chỉ nhận dev")
            rows.append(row)
    return rows


def _failure_tag(row: dict) -> str | None:
    """Tag lỗi đầu tiên của row: ưu tiên failed_tags của row, sau đó của event trượt."""
    tags = row.get("failed_tags") or []
    if tags:
        return tags[0]
    for event in row.get("events") or []:
        if event.get("type") == "test_result" and not event.get("passed") and event.get("failed_tags"):
            return event["failed_tags"][0]
    return None


def cluster_failures(rows: list[dict], min_size: int = 3) -> list[Cluster]:
    """Nhận trace dev và kích thước cụm tối thiểu, trả các Cluster tất định.

    Cụm dùng khóa family:tag đầu tiên, chỉ gồm tác vụ trượt, tính task_id
    duy nhất. Evidence lưu tối thiểu 2 event test_result thật dưới dạng
    {task_id, split, event}. hypothesis ban đầu rỗng. Loại cụm nhỏ hoặc
    thiếu evidence. Từ chối split khác dev bằng SplitError và min_size < 1
    bằng ValueError. Ví dụ 3 tác vụ cùng họ và tag đủ evidence tạo 1 cụm
    với min_size=3, còn 2 tác vụ tạo 0 cụm.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Hàm học viên.
    """
    if min_size < 1:
        raise ValueError("min_size phải >= 1")
    groups: dict[str, dict] = {}
    for row in rows:
        if row.get("split") != "dev":
            raise SplitError(f"Row {row.get('task_id')!r} có split {row.get('split')!r}, chỉ nhận dev")
        if row.get("passed"):
            continue
        tag = _failure_tag(row)
        if tag is None:
            continue
        key = f"{row['family']}:{tag}"
        group = groups.setdefault(key, {"task_ids": [], "evidence": []})
        task_id = row["task_id"]
        if task_id in group["task_ids"]:
            continue  # chỉ tính task_id duy nhất
        group["task_ids"].append(task_id)
        for event in row.get("events") or []:
            # Evidence là event test_result trượt thật, chép nguyên từ trace.
            if event.get("type") == "test_result" and not event.get("passed"):
                group["evidence"].append({"task_id": task_id, "split": "dev", "event": dict(event)})

    clusters = []
    for key, group in groups.items():
        if len(group["task_ids"]) < min_size or len(group["evidence"]) < 2:
            continue
        clusters.append(Cluster(key=key, task_ids=sorted(group["task_ids"]),
                                evidence=sorted(group["evidence"], key=lambda e: (e["task_id"], e["event"].get("suite", ""),
                                                                                  e["event"].get("attempt", 0)))))
    # Tất định: cụm lớn trước, hòa thì theo khóa.
    clusters.sort(key=lambda c: (-len(c.task_ids), c.key))
    return clusters
