import json
import shutil
from pathlib import Path

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.proposals import Proposal, parse_proposal, write_candidate_record

EVENT_FIELDS = ("suite", "passed", "attempt", "failed_tags")

SYSTEM_MESSAGE = (
    "You improve a bugfix agent's configuration from its own dev failures. "
    "You receive up to three failure cards from the dev split and the current configuration "
    "(system prompt, skills, memory). Propose exactly one change that addresses one card: "
    "edit_prompt (replace system_prompt.md), add_skill (new skills/<name>.md) or add_memory "
    "(append 1-5 JSON objects to memory.jsonl). Ground every added sentence in the dev evidence. "
    "Answer with one JSON object with exactly these keys: change_type, target_file, content, "
    "target_cluster, hypothesis, predicted_delta_pp, predicted_token_change_pct."
)


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def _config(config_dir: Path) -> dict:
    """Ánh xạ đường dẫn tương đối của các tệp được sửa sang nội dung snapshot."""
    config_dir = Path(config_dir)
    config = {}
    prompt = config_dir / "system_prompt.md"
    if prompt.is_file():
        config["system_prompt.md"] = _read(prompt)
    skills = config_dir / "skills"
    if skills.is_dir():
        for path in sorted(skills.glob("*.md")):
            if path.is_file() and not path.is_symlink():
                config["skills/" + path.name] = _read(path)
    memory = config_dir / "memory.jsonl"
    if memory.is_file():
        config["memory.jsonl"] = _read(memory)
    return config


def _card(cluster: dict) -> dict:
    events = []
    for item in cluster.get("evidence") or []:
        if item.get("split", "dev") != "dev":
            raise ValueError("Evidence ngoài dev")
        event = item.get("event") or {}
        # Chỉ giữ tóm tắt kết quả test, bỏ mọi trường khác (vd. nội dung test của evaluator).
        events.append({key: event[key] for key in EVENT_FIELDS if key in event})
    return {"key": cluster["key"], "count": len(cluster.get("task_ids") or []), "events": events}


def build_reflection_prompt(clusters: list[dict], config_dir: Path, max_cards: int = 3) -> list[dict]:
    """Nhận các cụm dev và snapshot v0, trả messages chứa role và content.

    Message cuối có content là chuỗi JSON với 3 khóa split ("dev"), cards và
    config. Card lấy từ các cụm đầu danh sách theo đúng thứ tự nhận vào, tối
    đa min(3, max_cards) và không âm. Mỗi card có key, count (len task_ids) và
    events tóm tắt từ dev (chỉ giữ suite, passed, attempt, failed_tags).
    config ánh xạ đường dẫn tương đối (system_prompt.md, skills/*.md,
    memory.jsonl) sang nội dung của snapshot. Không gửi nội dung test hoặc
    metadata riêng của evaluator. Từ chối cụm ngoài dev
    bằng ValueError. Ví dụ 5 cụm dev với max_cards=9 cho tối đa 3 card.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    for cluster in clusters:
        if not isinstance(cluster, dict) or cluster.get("split") != "dev":
            raise ValueError("Proposer chỉ nhận cụm dev")
    limit = max(0, min(3, int(max_cards)))
    cards = [_card(cluster) for cluster in clusters[:limit]]
    payload = {"split": "dev", "cards": cards, "config": _config(config_dir)}
    return [
        {"role": "system", "content": SYSTEM_MESSAGE},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, sort_keys=True)},
    ]


def make_candidate(proposal: Proposal, base_dir: Path, out_dir: Path) -> Path:
    """Áp Proposal lên bản sao snapshot base_dir và trả đường dẫn out_dir.

    Tạo đúng 1 thay đổi cấu hình, rồi gọi write_candidate_record(out_dir,
    proposal, before, after) với nội dung trước và sau của target_file để ghi
    diff cạnh out_dir và results/candidate.json. edit_prompt và add_skill thay
    hoặc tạo cả tệp, add_memory nối vào cuối memory.jsonl. Không sửa
    state.json: checksum memory do bước release tính lại, sửa ở đây sẽ thành
    tệp đổi thứ hai và bị guard từ chối. Giữ nguyên các tệp khác. Từ chối ghi đè thư mục
    ứng viên, skill trùng và thay đổi rỗng bằng ValueError. Lỗi đọc hoặc ghi
    có thể gây OSError. Ví dụ nối 3 dòng memory chỉ đổi 1 tệp và sinh 1 diff.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    base_dir, out_dir = Path(base_dir), Path(out_dir)
    if out_dir.exists() or out_dir.is_symlink():
        raise ValueError(f"Thư mục ứng viên đã tồn tại: {out_dir}")
    # Kiểm lại schema (bề mặt, kiểu dự đoán) trên đúng đối tượng sẽ áp dụng.
    proposal = parse_proposal(json.dumps(proposal.__dict__, ensure_ascii=False))
    if not proposal.content.strip():
        raise ValueError("Thay đổi rỗng")

    target = base_dir / proposal.target_file
    kind = proposal.change_type
    if kind == "edit_prompt":
        before = _read(target)
        after = proposal.content.replace("\r\n", "\n")
        if not after.endswith("\n"):
            after += "\n"
    elif kind == "add_skill":
        if target.exists():
            raise ValueError(f"Skill đã tồn tại: {proposal.target_file}")
        before = ""
        after = proposal.content.replace("\r\n", "\n")
        if not after.endswith("\n"):
            after += "\n"
    elif kind == "add_memory":
        before = _read(target) if target.exists() else ""
        lines = [line for line in proposal.content.replace("\r\n", "\n").split("\n") if line.strip()]
        prefix = before if (not before or before.endswith("\n")) else before + "\n"
        after = prefix + "".join(line + "\n" for line in lines)
    else:
        raise ValueError(f"change_type không hỗ trợ: {kind}")
    if after == before:
        raise ValueError("Thay đổi rỗng: nội dung không khác bản gốc")

    out_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(base_dir, out_dir, symlinks=True)
    try:
        destination = out_dir / proposal.target_file
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(after.encode("utf-8"))
        write_candidate_record(out_dir, proposal, before, after)
    except BaseException:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise
    return out_dir
