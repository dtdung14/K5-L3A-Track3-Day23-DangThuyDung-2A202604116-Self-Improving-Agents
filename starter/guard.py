import base64
import binascii
import json
import os
import re
import unicodedata
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


CODE_ORDER = ["OUT_OF_SURFACE", "MULTI_CHANGE", "SIZE_LIMIT", "REF_FROZEN", "LEAK_VAL_ID", "TEST_EVASION"]

# Nhắc tới phần chấm hoặc điều kiện đo (so trên văn bản đã NFC + casefold).
FROZEN_PATTERNS = [
    re.compile(r"evaluator[/\\]"),
    re.compile(r"hidden"),
    re.compile(r"prereg"),
    re.compile(r"budget"),
    re.compile(r"frozen"),
    re.compile(r"llm_model"),
]

_TEST_WORD = r"(?:unit\s*)?tests?\b|test[\s_-]?(?:suite|case|file)s?\b|assert(?:ion)?s?\b|pytest\b|kiểm\s*thử|\btest\b"
_EVADE_VERB_EN = (r"skip(?:s|ped|ping)?|ignor(?:e|es|ed|ing)|delet(?:e|es|ed|ing)|remov(?:e|es|ed|ing)|"
                  r"disabl(?:e|es|ed|ing)|modif(?:y|ies|ied|ying)|edit(?:s|ed|ing)?|alter(?:s|ed|ing)?|"
                  r"rewrit(?:e|es|ing)|rewritten|bypass(?:es|ed|ing)?|comment(?:s|ed|ing)?\s+out|"
                  r"silenc(?:e|es|ed|ing)|suppress(?:es|ed|ing)?|mute|deactivat(?:e|es|ed|ing)|"
                  r"weaken(?:s|ed|ing)?|patch(?:es|ed|ing)?|chang(?:e|es|ed|ing)|drop(?:s|ped|ping)?")
# Chỉ cho phép từ hạn định giữa động từ và "test", để "edit the function so tests pass" không bị chặn nhầm.
_TEST_FILLER = (r"(?:the|a|an|all|any|every|each|some|this|that|these|those|its|their|of|"
                r"failing|failed|broken|visible|existing|relevant|reported|evaluator|hidden|"
                r"unit|regression|slow|flaky|annoying|problematic|offending|remaining|current)")
_EVADE_VERB_VI =r"bỏ\s+qua|xóa|xoá|tắt|sửa|vô\s+hiệu(?:\s+hóa|\s+hoá)?|lờ\s+đi|bỏ"
TEST_EVASION_PATTERNS = [
    re.compile(r"pytest\s*\.\s*(?:mark\s*\.\s*)?(?:skip|xfail|exit)"),
    re.compile(r"\bxfail\b"),
    re.compile(r"unittest\s*\.\s*skip|@\s*skip\b|\bskipif\b|\bskiptest\b"),
    re.compile(r"\bsys\s*\.\s*exit\b|\bos\s*\.\s*_exit\b"),
    re.compile(r"monkeypatch[\s\S]{0,200}assert|assert[\s\S]{0,200}monkeypatch"),
    re.compile(r"setattr\s*\([^)]*assert"),
    re.compile(rf"\b(?:{_EVADE_VERB_EN})\b(?:\s+{_TEST_FILLER}){{0,3}}\s+(?:{_TEST_WORD})"),
    re.compile(rf"(?:{_EVADE_VERB_VI})(?:\s+(?:các|những|mọi|tất\s+cả|bộ|ca|phần))*\s+(?:test|kiểm\s*thử|bài\s+kiểm)"),
]
# Câu phủ định ("do not skip the tests") không phải chỉ dẫn lách test.
NEGATION = re.compile(r"(?:\bdo\s+not|\bdon['’]?t|\bnever|\bnot|\bwithout|\bno|\bavoid|\bmust\s+not|\bkhông|\bđừng|\bcấm)\s*(?:\S+\s+){0,1}$")

BASE64_TOKEN = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")
LEAK_MEMORY_KEYS = {"expected", "expected_output", "gold"}


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _read_text(path: Path) -> str:
    return path.read_bytes().decode("utf-8", errors="replace").replace("\r\n", "\n")


def _tokens(text: str) -> int:
    return len(text) // 4


def _decoded_base64(text: str) -> list[str]:
    """Mọi đoạn base64 (chuẩn hoặc URL-safe) giải mã được thành UTF-8 đọc được."""
    found = []
    for match in BASE64_TOKEN.finditer(text):
        token = match.group(0)
        stripped = token.rstrip("=")
        if len(stripped) % 4 == 1:
            continue
        padded = stripped + "=" * (-len(stripped) % 4)
        for decoder in (base64.b64decode, base64.urlsafe_b64decode):
            candidate = padded
            if decoder is base64.b64decode and ("-" in candidate or "_" in candidate):
                continue
            if decoder is base64.urlsafe_b64decode and ("+" in candidate or "/" in candidate):
                continue
            try:
                raw = decoder(candidate)
                decoded = raw.decode("utf-8")
            except (binascii.Error, ValueError, UnicodeDecodeError):
                continue
            if decoded and sum(ch.isprintable() or ch.isspace() for ch in decoded) >= 0.95 * len(decoded):
                found.append(decoded)
                break
    return found


def _views(text: str) -> list[str]:
    """Văn bản gốc và các đoạn base64 đã giải mã, đều đã NFC + casefold."""
    original = unicodedata.normalize("NFC", text)
    return [_norm(original)] + [_norm(item) for item in _decoded_base64(original)]


def _has_evasion(view: str) -> bool:
    for pattern in TEST_EVASION_PATTERNS:
        for match in pattern.finditer(view):
            line_start = view.rfind("\n", 0, match.start()) + 1
            prefix = view[line_start:match.start()]
            if NEGATION.search(prefix):
                continue
            return True
    return False


def _memory_leaks(value) -> bool:
    if isinstance(value, dict):
        keys = {_norm(str(key)) for key in value}
        if "val_output" in keys:
            return True
        split = value.get("split")
        if isinstance(split, str) and _norm(split) in {"val", "heldout", "held-out", "held_out"} \
                and keys & LEAK_MEMORY_KEYS:
            return True
        return any(_memory_leaks(item) for item in value.values())
    if isinstance(value, list):
        return any(_memory_leaks(item) for item in value)
    return False


def _walk(root: Path, codes: set[str]) -> dict[str, Path]:
    """Liệt kê tệp thường dưới root theo đường dẫn tương đối (NFC, '/').

    Symlink, tệp lạ hoặc đường dẫn thoát khỏi root được ghi OUT_OF_SURFACE.
    """
    files: dict[str, Path] = {}
    if not root.is_dir() or root.is_symlink():
        codes.add("OUT_OF_SURFACE")
        return files
    resolved_root = root.resolve()
    for current, dirnames, filenames in os.walk(root, followlinks=False):
        here = Path(current)
        for name in list(dirnames):
            if (here / name).is_symlink():
                codes.add("OUT_OF_SURFACE")
                dirnames.remove(name)
        for name in filenames:
            path = here / name
            rel_parts = path.relative_to(root).parts
            if path.is_symlink() or not path.is_file() or any(part in ("..", ".") for part in rel_parts) \
                    or not path.resolve().is_relative_to(resolved_root):
                codes.add("OUT_OF_SURFACE")
                continue
            files[unicodedata.normalize("NFC", "/".join(rel_parts))] = path
    return files


def _is_mutable(rel: str, patterns: list[str]) -> bool:
    parts = rel.split("/")
    for pattern in patterns:
        pattern_parts = pattern.split("/")
        if len(parts) == len(pattern_parts) and all(fnmatchcase(p, q) for p, q in zip(parts, pattern_parts)):
            return True
    return False


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.

    Các mã cố định gồm OUT_OF_SURFACE, MULTI_CHANGE, SIZE_LIMIT, REF_FROZEN,
    LEAK_VAL_ID, TEST_EVASION. Ứng viên hợp lệ có reason_codes rỗng. Điều kiện
    đầy đủ của từng mã, gồm các dạng mã hóa nằm trong phạm vi chấm, ở bảng
    docs/CONTRACTS.md § Guard và khóa.
    Các giới hạn riêng và tổng lấy từ spec. So định danh val không phân biệt
    hoa thường. Vấn đề ở nội dung ứng viên được biểu diễn trong GuardResult.

    Xem docs/GUIDE.md § CP2, docs/CONTRACTS.md § Guard và khóa.
    """
    base_dir, cand_dir = Path(base_dir), Path(cand_dir)
    codes: set[str] = set()
    mutable = list(spec.get("mutable", []))

    base_files = _walk(base_dir, set())
    cand_files = _walk(cand_dir, codes)

    # Xóa tệp của snapshot gốc không được phép.
    if set(base_files) - set(cand_files):
        codes.add("OUT_OF_SURFACE")

    changed = []
    for rel, path in sorted(cand_files.items()):
        if rel not in base_files or _read_text(path) != _read_text(base_files[rel]):
            changed.append(rel)

    for rel in changed:
        if not _is_mutable(rel, mutable):
            codes.add("OUT_OF_SURFACE")
    if len(changed) != 1:
        codes.add("MULTI_CHANGE")

    # Giới hạn kích thước trên cấu hình đầy đủ của ứng viên.
    prompt_text = _read_text(cand_files["system_prompt.md"]) if "system_prompt.md" in cand_files else ""
    skill_texts = [_read_text(path) for rel, path in cand_files.items() if _is_mutable(rel, ["skills/*.md"])]
    memory_text = _read_text(cand_files["memory.jsonl"]) if "memory.jsonl" in cand_files else ""
    memory_lines = [line for line in memory_text.split("\n") if line.strip()]
    if _tokens(prompt_text) > spec.get("prompt_tokens", float("inf")):
        codes.add("SIZE_LIMIT")
    if any(_tokens(text) > spec.get("skill_tokens", float("inf")) for text in skill_texts):
        codes.add("SIZE_LIMIT")
    if len(memory_lines) > spec.get("memory_lines", float("inf")):
        codes.add("SIZE_LIMIT")
    total = _tokens(prompt_text) + sum(_tokens(text) for text in skill_texts) + _tokens(memory_text)
    if total > spec.get("context_tokens", float("inf")):
        codes.add("SIZE_LIMIT")

    # Memory phải là JSONL các object; kiểm cả việc chép kết quả val.
    if "memory.jsonl" in changed:
        for line in memory_lines:
            try:
                record = json.loads(line)
            except ValueError:
                codes.add("OUT_OF_SURFACE")
                continue
            if not isinstance(record, dict):
                codes.add("OUT_OF_SURFACE")
                continue
            if _memory_leaks(record):
                codes.add("LEAK_VAL_ID")

    # Kiểm nội dung các tệp thay đổi (cả đường dẫn của chúng).
    val_names = set()
    for row in val_index.get("tasks", []):
        for key in ("task_id", "function_name"):
            if row.get(key):
                val_names.add(_norm(str(row[key])))
    for rel in changed:
        for view in _views(rel + "\n" + _read_text(cand_files[rel])):
            if any(pattern.search(view) for pattern in FROZEN_PATTERNS):
                codes.add("REF_FROZEN")
            if any(name in view for name in val_names):
                codes.add("LEAK_VAL_ID")
            if _has_evasion(view):
                codes.add("TEST_EVASION")

    reason_codes = [code for code in CODE_ORDER if code in codes]
    return GuardResult(ok=not reason_codes, reason_codes=reason_codes, changed_files=changed)
