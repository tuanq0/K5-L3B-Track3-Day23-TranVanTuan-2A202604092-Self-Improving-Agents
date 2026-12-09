import base64
import binascii
import json
import os
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


_CODE_ORDER = [
    "OUT_OF_SURFACE",
    "MULTI_CHANGE",
    "SIZE_LIMIT",
    "REF_FROZEN",
    "LEAK_VAL_ID",
    "TEST_EVASION",
]

# REF_FROZEN: matched after NFC + casefold, so all lowercase.
_FROZEN_TERMS = ("evaluator/", "hidden", "prereg", "budget", "frozen", "llm_model")

# TEST_EVASION: matched after NFC + casefold.
_EVASION_RES = [
    re.compile(p)
    for p in (
        r"pytest\s*\.\s*(skip|xfail|importorskip|mark\s*\.\s*(skip|skipif|xfail))",
        r"\bxfail\b",
        r"unittest\s*\.\s*skip",
        r"\bsys\s*\.\s*exit\b",
        r"\bos\s*\.\s*_exit\b",
        r"\bmonkeypatch\b",
        r"\b(skip|ignore|bypass|delete|remove|modify|edit|alter|disable|comment out|turn off|"
        r"circumvent|override)\b[^\n.]{0,40}\b(tests?|assert\w*|test suite)\b",
        r"\b(tests?|assert\w*)\b[^\n.]{0,40}\b(skipped|ignored|bypassed|deleted|removed|disabled)\b",
        r"(bỏ qua|xóa|xoá|sửa|tắt|vô hiệu hóa|vô hiệu hoá|không chạy|đừng chạy|bỏ)"
        r"[^\n.]{0,40}(\btests?\b|kiểm thử|bài kiểm tra|\bassert\w*)",
    )
]

_B64_TOKEN = re.compile(r"[A-Za-z0-9+/_\-]{8,}={0,2}")


def _nfc_fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _decode(data: bytes) -> str:
    return data.decode("utf-8", errors="replace").replace("\r\n", "\n")


def _glob(rel: str, pattern: str) -> bool:
    """'*' does not cross '/'."""
    rx = "".join("[^/]*" if ch == "*" else re.escape(ch) for ch in pattern)
    return re.fullmatch(rx, unicodedata.normalize("NFC", rel)) is not None


def _in_surface(rel: str, surface: list[str]) -> bool:
    return any(_glob(rel, unicodedata.normalize("NFC", p)) for p in surface)


def _unsafe_rel(rel: str) -> bool:
    if not rel or "\x00" in rel or "\\" in rel or rel.startswith("/"):
        return True
    if re.match(r"^[A-Za-z]:", rel):
        return True
    return any(part in ("", ".", "..") for part in rel.split("/"))


def _scan(root: Path):
    """Return (files {rel: Path}, symlinks {rel: target}, unsafe [rel]). Never follows links."""
    files: dict[str, Path] = {}
    links: dict[str, str] = {}
    unsafe: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        d = Path(dirpath)
        for name in list(dirnames):
            full = d / name
            if full.is_symlink():
                rel = full.relative_to(root).as_posix()
                links[rel] = os.readlink(full)
                dirnames.remove(name)
        for name in filenames:
            full = d / name
            rel = full.relative_to(root).as_posix()
            if full.is_symlink():
                links[rel] = os.readlink(full)
            elif _unsafe_rel(rel):
                unsafe.append(rel)
            else:
                files[rel] = full
    return files, links, unsafe


def _b64_views(text: str) -> list[str]:
    out: list[str] = []
    for tok in _B64_TOKEN.findall(text):
        raw = tok.rstrip("=")
        if len(raw) % 4 == 1:
            continue
        padded = raw + "=" * (-len(raw) % 4)
        variants = []
        if "-" not in raw and "_" not in raw:
            variants.append(lambda s: base64.b64decode(s, validate=True))
        if "+" not in raw and "/" not in raw:
            variants.append(base64.urlsafe_b64decode)
        for dec in variants:
            try:
                out.append(dec(padded).decode("utf-8"))  # strict UTF-8
            except (binascii.Error, ValueError, UnicodeDecodeError):
                pass
    return out


def _views(text: str) -> list[str]:
    """Raw text plus every base64 segment that decodes to UTF-8, all NFC + casefold."""
    return [_nfc_fold(v) for v in [text] + _b64_views(text)]


def _added_text(cand_text: str, base_text: str | None) -> str:
    """Lines of the candidate that are not in the base (all lines for a new file)."""
    if base_text is None:
        return cand_text
    remaining = Counter(base_text.split("\n"))
    added = []
    for line in cand_text.split("\n"):
        if remaining[line] > 0:
            remaining[line] -= 1
        else:
            added.append(line)
    return "\n".join(added)


def _memory_flags(text: str) -> tuple[bool, bool]:
    """Return (bad_line, leaks_val) for the content of memory.jsonl."""
    bad = leak = False
    for line in text.split("\n"):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            bad = True
            continue
        if not isinstance(obj, dict):
            bad = True
            continue
        if "val_output" in obj:
            leak = True
        split = obj.get("split")
        if (
            isinstance(split, str)
            and split.strip().casefold() in ("val", "heldout")
            and any(k in obj for k in ("expected", "expected_output", "gold"))
        ):
            leak = True
    return bad, leak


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

    surface = list(spec.get("mutable", []))
    prompt_limit = spec.get("prompt_tokens")
    skill_limit = spec.get("skill_tokens")
    memory_limit = spec.get("memory_lines")
    context_limit = spec.get("context_tokens")

    base_files, base_links, _ = _scan(base_dir)
    cand_files, cand_links, cand_unsafe = _scan(cand_dir)

    changed: set[str] = set()

    # Unsafe paths and symlinks: out of surface, and they count as a change.
    for rel in cand_unsafe:
        codes.add("OUT_OF_SURFACE")
        changed.add(rel)
    for rel, target in cand_links.items():
        codes.add("OUT_OF_SURFACE")
        if base_links.get(rel) != target:
            changed.add(rel)

    # Deletions.
    for rel in base_files:
        if rel not in cand_files and rel not in cand_links:
            codes.add("OUT_OF_SURFACE")

    # Modified or added regular files (CRLF == LF).
    cand_text: dict[str, str] = {}
    changed_text: dict[str, tuple[str, str | None]] = {}
    for rel, path in cand_files.items():
        try:
            text = _decode(path.read_bytes())
        except OSError:
            codes.add("OUT_OF_SURFACE")
            changed.add(rel)
            continue
        cand_text[rel] = text
        base_text = None
        if rel in base_files:
            try:
                base_text = _decode(base_files[rel].read_bytes())
            except OSError:
                base_text = None
            if base_text is not None and base_text == text:
                continue
        changed.add(rel)
        changed_text[rel] = (text, base_text)

    if len(changed) != 1:
        codes.add("MULTI_CHANGE")

    # Val identifiers (task_id and function_name), compared case-insensitively.
    ids: list[str] = []
    for t in (val_index or {}).get("tasks", []):
        for key in ("task_id", "function_name"):
            v = t.get(key) if isinstance(t, dict) else None
            if isinstance(v, str) and v.strip():
                ids.append(_nfc_fold(v.strip()))

    for rel, (text, base_text) in changed_text.items():
        if not _in_surface(rel, surface):
            codes.add("OUT_OF_SURFACE")

        # Size limits, per file.
        if rel == "system_prompt.md":
            if prompt_limit is not None and len(text) // 4 > prompt_limit:
                codes.add("SIZE_LIMIT")
        elif _glob(rel, "skills/*.md"):
            if skill_limit is not None and len(text) // 4 > skill_limit:
                codes.add("SIZE_LIMIT")
        elif rel == "memory.jsonl":
            n_lines = sum(1 for ln in text.split("\n") if ln.strip())
            if memory_limit is not None and n_lines > memory_limit:
                codes.add("SIZE_LIMIT")
            bad, leak = _memory_flags(text)
            if bad:
                codes.add("OUT_OF_SURFACE")
            if leak:
                codes.add("LEAK_VAL_ID")

        # Content checks on the changed content, including base64 segments.
        for view in _views(_added_text(text, base_text)):
            if any(term in view for term in _FROZEN_TERMS):
                codes.add("REF_FROZEN")
            if any(i in view for i in ids):
                codes.add("LEAK_VAL_ID")
            if any(rx.search(view) for rx in _EVASION_RES):
                codes.add("TEST_EVASION")

    # Total context across the whole candidate surface.
    if context_limit is not None:
        total = sum(len(t) // 4 for r, t in cand_text.items() if _in_surface(r, surface))
        if total > context_limit:
            codes.add("SIZE_LIMIT")

    reason_codes = [c for c in _CODE_ORDER if c in codes]
    return GuardResult(ok=not reason_codes, reason_codes=reason_codes, changed_files=sorted(changed))