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
    with open(path, encoding="utf-8") as trace_file:
        for line in trace_file:
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict) or row.get("split") != "dev":
                raise SplitError("Trace chỉ được chứa các dòng split=dev")
            rows.append(row)
    return rows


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
        raise ValueError("min_size phải lớn hơn hoặc bằng 1")

    grouped = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("split") != "dev":
            raise SplitError("Trace chỉ được chứa các dòng split=dev")
        if row.get("passed") is not False:
            continue

        task_id = row["task_id"]
        family = row["family"]
        events = row["events"]
        for tag in row["failed_tags"]:
            key = f"{family}:{tag}"
            group = grouped.setdefault(key, {"task_ids": [], "evidence": []})
            if task_id not in group["task_ids"]:
                group["task_ids"].append(task_id)
            for event in events:
                if (event.get("type") == "test_result"
                        and event.get("passed") is False
                        and tag in event.get("failed_tags", [])):
                    group["evidence"].append({
                        "task_id": task_id,
                        "split": "dev",
                        "event": event,
                    })

    return [
        Cluster(key=key, task_ids=group["task_ids"], evidence=group["evidence"])
        for key, group in sorted(grouped.items())
        if len(group["task_ids"]) >= min_size and len(group["evidence"]) >= 2
    ]
