import shutil
import tempfile
from pathlib import Path

# Giữ nguyên tên smoke ở mức module: test thay hàm này bằng bản giả.
# Cho sẵn thêm: harness.registry_ops.snapshot(registry_dir, version) kiểm schema
# state, checksum memory và manifest <version>.sha256.json; harness.contracts có
# file_hash, tree_hash, write_json, atomic_text; tools.lock có verify.
from harness.registry_ops import ReleaseBlocked, smoke, smoke_label
from harness.registry_ops import snapshot
from harness.contracts import atomic_text, file_hash, read_json, tree_hash, write_json
from tools.lock import verify


def _smoke_ok(result) -> bool:
    return (isinstance(result, dict) and result.get("passed") == 3
            and result.get("total") == 3)


def release(version: str, gate_report: Path, lock: Path, approve: bool) -> dict:
    """Nhận phiên bản v1, đường dẫn biên bản gate, lock và phê duyệt tường minh.

    lock là <workspace>/results/lock.json, vì vậy workspace = lock.parent.parent
    và registry = workspace/"versions". Trình tự:

    1. Chặn khi approve khác True hoặc version khác "v1".
    2. tools.lock.verify(workspace, lock) xác minh ứng viên và PREREG còn khớp.
    3. Biên bản gate phải ACCEPT, exit_code 0, lock_hash bằng file_hash(lock),
       cand_hash và prereg_hash khớp lock.
    4. Chép candidates/<tên trong lock> sang thư mục tạm, ghi lại
       state.json.memory_sha256 = file_hash(memory.jsonl).
    5. smoke(thư mục tạm, workspace) trả {"passed": 3, "total": 3} mới đi tiếp.
    6. Tạo versions/v1 (đã có mà tree_hash khác thì chặn), ghi
       versions/v1.sha256.json = {"snapshot_hash": ...}, rồi atomic_text ACTIVE.

    Trả {"active": "v1", "smoke": "3/3", "snapshot_hash": ...}; smoke là chuỗi
    do smoke_label tạo. Mọi điều kiện không đạt ném ReleaseBlocked và giữ
    ACTIVE. Ví dụ smoke 2/3 chặn phát hành v1.

    Xem docs/GUIDE.md § CP5, docs/CONTRACTS.md § Registry.
    """
    # 1. Phê duyệt và phiên bản.
    if approve is not True:
        raise ReleaseBlocked("Cần phê duyệt tường minh (approve=True)")
    if version != "v1":
        raise ReleaseBlocked("Chỉ được release v1")

    lock = Path(lock)
    workspace = lock.parent.parent
    registry = workspace / "versions"

    # 2. Ứng viên và PREREG còn khớp lúc khóa.
    try:
        ok = verify(workspace, lock)
    except Exception as exc:
        raise ReleaseBlocked(f"Xác minh khóa thất bại: {exc}") from exc
    if ok is False:
        raise ReleaseBlocked("Ứng viên hoặc PREREG đã khác lúc khóa")

    # 3. Biên bản gate.
    try:
        locked = read_json(lock)
        report = read_json(Path(gate_report))
    except (OSError, ValueError) as exc:
        raise ReleaseBlocked("Không đọc được lock hoặc biên bản gate") from exc
    if not isinstance(report, dict) or not isinstance(locked, dict):
        raise ReleaseBlocked("Lock hoặc biên bản gate sai cấu trúc")
    if report.get("decision") != "ACCEPT" or report.get("exit_code") != 0:
        raise ReleaseBlocked("Biên bản gate không phải ACCEPT")
    if report.get("lock_hash") != file_hash(lock):
        raise ReleaseBlocked("lock_hash của biên bản không khớp lock")
    if report.get("cand_hash") != locked.get("cand_hash"):
        raise ReleaseBlocked("cand_hash của biên bản không khớp lock")
    if report.get("prereg_hash") != locked.get("prereg_hash"):
        raise ReleaseBlocked("prereg_hash của biên bản không khớp lock")

    name = locked.get("candidate")
    if not isinstance(name, str) or not name or Path(name).name != name:
        raise ReleaseBlocked("Tên ứng viên trong lock không hợp lệ")
    source = workspace / "candidates" / name
    if not source.is_dir() or source.is_symlink():
        raise ReleaseBlocked("Không tìm thấy thư mục ứng viên")

    registry.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".tmp-v1-", dir=registry))
    staged = tmp / "v1"
    try:
        # 4. Chép sang thư mục tạm, tính lại checksum memory.
        try:
            shutil.copytree(source, staged, symlinks=True)
            state_path = staged / "state.json"
            state = read_json(state_path)
            state["memory_sha256"] = file_hash(staged / "memory.jsonl")
            write_json(state_path, state)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise ReleaseBlocked("Ứng viên thiếu state hoặc memory") from exc

        # 5. Smoke phải 3/3.
        result = smoke(staged, workspace)
        if not _smoke_ok(result):
            raise ReleaseBlocked(f"Smoke không đạt: {smoke_label(result)}")

        # 6. Tạo versions/v1.
        target = registry / "v1"
        new_hash = tree_hash(staged)
        if target.exists() or target.is_symlink():
            if target.is_symlink() or not target.is_dir() or tree_hash(target) != new_hash:
                raise ReleaseBlocked("versions/v1 đã tồn tại với nội dung khác")
        else:
            staged.rename(target)
        snapshot_hash = tree_hash(target)
        write_json(registry / "v1.sha256.json", {"snapshot_hash": snapshot_hash})
        atomic_text(registry / "ACTIVE", "v1\n")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    return {"active": "v1", "smoke": smoke_label(result), "snapshot_hash": snapshot_hash}


def rollback(to: str, registry_dir: Path) -> dict:
    """Nhận phiên bản đích và thư mục registry, trả biên bản khôi phục.

    snapshot(registry_dir, to) kiểm snapshot và state trước, sau đó
    smoke(đường dẫn snapshot) phải đạt, cuối cùng mới đổi ACTIVE nguyên tử bằng
    atomic_text. registry_dir có thể là bản nháp ngoài versions/, smoke mặc
    định lấy tác vụ từ workspace của lab. Trả active, smoke (chuỗi "3/3"),
    state_restored, state_sha256 (file_hash của state.json), memory_sha256
    (giá trị trong state). Nếu ACTIVE đã đúng đích, không ghi lại con trỏ và
    trả cùng biên bản. Snapshot thiếu, lỗi schema hoặc smoke trượt gây
    ReleaseBlocked. Ví dụ v1 về v0 cho active="v0", state_restored=True.

    Xem docs/GUIDE.md § CP5, docs/CONTRACTS.md § Registry.
    """
    registry_dir = Path(registry_dir)
    path, state = snapshot(registry_dir, to)

    result = smoke(path.absolute())
    if not _smoke_ok(result):
        raise ReleaseBlocked(f"Smoke không đạt: {smoke_label(result)}")

    record = {
        "active": to,
        "smoke": smoke_label(result),
        "state_restored": True,
        "state_sha256": file_hash(path / "state.json"),
        "memory_sha256": state["memory_sha256"],
    }

    pointer = registry_dir / "ACTIVE"
    try:
        current = pointer.read_text(encoding="utf-8").strip()
    except OSError:
        current = None
    if current != to:
        atomic_text(pointer, to + "\n")
    return record