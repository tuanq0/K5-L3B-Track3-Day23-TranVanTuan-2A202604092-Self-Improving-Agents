import json
import re
import shutil
from pathlib import Path

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.proposals import Proposal, parse_proposal, write_candidate_record

_SYSTEM_MESSAGE = (
    "Bạn là proposer. Dựa trên các card lỗi dev và cấu hình v0 trong message người dùng, "
    "hãy đề xuất đúng một thay đổi cấu hình. Chỉ trả về một đối tượng JSON duy nhất có "
    "đúng 7 trường: change_type (edit_prompt, add_skill hoặc add_memory), target_file, "
    "content, target_cluster, hypothesis, predicted_delta_pp, predicted_token_change_pct."
)

_EVENT_KEYS = ("suite", "passed", "attempt", "failed_tags")
_SKILL_RE = re.compile(r"skills/[\w-]+\.md")


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def _summarize_event(event) -> dict:
    if not isinstance(event, dict):
        return {}
    return {k: event[k] for k in _EVENT_KEYS if k in event}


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
    # Từ chối mọi cụm (hoặc evidence) không thuộc dev.
    for cluster in clusters:
        if cluster.get("split") != "dev":
            raise ValueError(f"Cụm {cluster.get('key')!r} không thuộc split dev")
        for ev in cluster.get("evidence", []) or []:
            if isinstance(ev, dict) and ev.get("split", "dev") != "dev":
                raise ValueError(f"Evidence của cụm {cluster.get('key')!r} không thuộc split dev")

    limit = max(0, min(3, int(max_cards)))
    cards = []
    for cluster in clusters[:limit]:
        events = [_summarize_event(ev.get("event")) for ev in cluster.get("evidence", []) or []
                  if isinstance(ev, dict)]
        cards.append({
            "key": cluster["key"],
            "count": len(cluster.get("task_ids", [])),
            "events": events,
        })

    config_dir = Path(config_dir)
    config: dict[str, str] = {}
    prompt = config_dir / "system_prompt.md"
    if prompt.is_file():
        config["system_prompt.md"] = _read(prompt)
    skills_dir = config_dir / "skills"
    if skills_dir.is_dir():
        for path in sorted(skills_dir.glob("*.md")):
            if path.is_file():
                config[f"skills/{path.name}"] = _read(path)
    memory = config_dir / "memory.jsonl"
    if memory.is_file():
        config["memory.jsonl"] = _read(memory)

    payload = json.dumps({"split": "dev", "cards": cards, "config": config}, ensure_ascii=False)
    return [
        {"role": "system", "content": _SYSTEM_MESSAGE},
        {"role": "user", "content": payload},
    ]


def _memory_lines(content: str) -> list[str]:
    lines = [ln for ln in content.strip().splitlines() if ln.strip()]
    if not 1 <= len(lines) <= 5:
        raise ValueError("Memory cần từ 1 đến 5 đối tượng JSON")
    for ln in lines:
        try:
            obj = json.loads(ln)
        except ValueError as exc:
            raise ValueError("Dòng memory không phải JSON hợp lệ") from exc
        if not isinstance(obj, dict):
            raise ValueError("Mỗi dòng memory phải là một đối tượng JSON")
    return lines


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
        raise ValueError("Thư mục ứng viên đã tồn tại, không ghi đè")

    kind, target = proposal.change_type, proposal.target_file
    ok_target = {
        "edit_prompt": target == "system_prompt.md",
        "add_memory": target == "memory.jsonl",
        "add_skill": bool(_SKILL_RE.fullmatch(target)),
    }
    if not ok_target.get(kind):
        raise ValueError("change_type hoặc target_file không hợp lệ")

    target_path = base_dir / target
    before = _read(target_path) if target_path.is_file() else ""

    if kind == "edit_prompt":
        after = proposal.content
    elif kind == "add_skill":
        if target_path.exists() or target_path.is_symlink():
            raise ValueError("Skill đã tồn tại")
        after = proposal.content
    else:  # add_memory
        lines = _memory_lines(proposal.content)
        sep = "" if (not before or before.endswith("\n")) else "\n"
        after = before + sep + "\n".join(lines) + "\n"

    if not after.strip() or after.replace("\r\n", "\n") == before.replace("\r\n", "\n"):
        raise ValueError("Thay đổi rỗng")

    try:
        shutil.copytree(base_dir, out_dir, symlinks=True)
        dest = out_dir / target
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open(dest, "w", encoding="utf-8", newline="") as fh:
            fh.write(after)
        write_candidate_record(out_dir, proposal, before, after)
    except BaseException:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise
    return out_dir