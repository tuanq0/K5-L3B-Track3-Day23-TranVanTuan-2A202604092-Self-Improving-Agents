# Cho sẵn: TraceRow.from_dict (harness/contracts.py) kiểm schema, kiểu và token
# của một dòng trace. paired_bootstrap_ci (harness/stats.py) cố định cách lấy mẫu.
from math import comb, isfinite

from harness.contracts import TraceRow
from harness.stats import paired_bootstrap_ci


class EvidenceError(ValueError):
    pass


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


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
    try:
        tasks = lock["tasks"]
        expected_ids = set(tasks)
        needed = ("lock_hash", "base_hash", "cand_hash", "evaluator_hash", "budget_hash")
        lock_vals = {k: lock[k] for k in needed}
    except (KeyError, TypeError) as exc:
        raise EvidenceError(f"Khóa thiếu hoặc sai cấu trúc: {exc}") from exc

    order = {tid: i for i, tid in enumerate(sorted(expected_ids))}
    branches = (
        ("base", base, "v0", lock_vals["base_hash"]),
        ("cand", cand, "v1", lock_vals["cand_hash"]),
    )
    run_keys = []

    for name, rows, version, config_hash in branches:
        if not isinstance(rows, list):
            raise EvidenceError(f"Trace {name} phải là list")
        seen: set[str] = set()
        for row in rows:
            try:
                TraceRow.from_dict(row)
            except Exception as exc:
                raise EvidenceError(f"Dòng trace {name} không hợp lệ: {exc}") from exc
            tid = row["task_id"]
            if tid in seen:
                raise EvidenceError(f"Nhánh {name} trùng task_id {tid}")
            seen.add(tid)
            if tid not in expected_ids:
                raise EvidenceError(f"Nhánh {name} thừa task_id {tid}")
            entry = tasks[tid]

            if row["split"] != "val":
                raise EvidenceError(f"{name}/{tid}: split phải là val")
            if row["version"] != version:
                raise EvidenceError(f"{name}/{tid}: version phải là {version}")
            if row["config_hash"] != config_hash:
                raise EvidenceError(f"{name}/{tid}: config_hash không khớp khóa")
            if row["task_hash"] != entry.get("sha256"):
                raise EvidenceError(f"{name}/{tid}: task_hash không khớp khóa")
            if row["family"] != entry.get("family"):
                raise EvidenceError(f"{name}/{tid}: family không khớp khóa")
            if row["protected"] != entry.get("protected"):
                raise EvidenceError(f"{name}/{tid}: protected không khớp khóa")
            for key in ("evaluator_hash", "budget_hash", "lock_hash"):
                if row[key] != lock_vals[key]:
                    raise EvidenceError(f"{name}/{tid}: {key} không khớp khóa")

            calls = (row.get("usage") or {}).get("call_ids")
            if (not isinstance(calls, list) or not 1 <= len(calls) <= 3
                    or len(set(map(str, calls))) != len(calls)):
                raise EvidenceError(f"{name}/{tid}: usage.call_ids cần 1 đến 3 phần tử khác nhau")

            i = order[tid]
            first = 2 * i
            want = first if (i % 2 == 0) == (version == "v0") else first + 1
            if not _is_int(row["pair_order"]) or row["pair_order"] != want:
                raise EvidenceError(f"{name}/{tid}: pair_order phải là {want}")

            run_keys.append((row["mode"], row["model"], row["seed"], row["run_id"]))

        missing = expected_ids - seen
        if missing:
            raise EvidenceError(f"Nhánh {name} thiếu {len(missing)} task_id")

    if len(set(run_keys)) > 1:
        raise EvidenceError("Hai nhánh phải cùng một bộ (mode, model, seed, run_id)")


def paired_table(base, cand, protected: set[str]) -> dict:
    """Nhận hai trace đã kiểm và tập ID protected, trả bảng kết quả ghép cặp.

    Khóa kết quả gồm n11, b, c, n00, c_protected và flips. Ghép theo task_id
    dù thứ tự list khác nhau. Không có cặp đổi kết quả thì flips rỗng.
    Ví dụ 2 cặp từ trượt thành đạt và 1 cặp protected từ đạt thành trượt
    cho b=2, c=1, c_protected=1. Bằng chứng lỗi thuộc check_integrity.

    Xem docs/STATS.md § Bảng ghép cặp.
    """
    base_by = {r["task_id"]: r for r in base}
    cand_by = {r["task_id"]: r for r in cand}
    if set(base_by) != set(cand_by):
        raise EvidenceError("Hai nhánh không cùng tập task_id")

    n11 = b = c = n00 = c_protected = 0
    flips = []
    for tid in sorted(base_by):
        r0, r1 = base_by[tid], cand_by[tid]
        p0, p1 = bool(r0["passed"]), bool(r1["passed"])
        is_prot = tid in protected
        if p0 and p1:
            n11 += 1
        elif not p0 and not p1:
            n00 += 1
        else:
            direction = "b" if p1 else "c"
            if p1:
                b += 1
            else:
                c += 1
                if is_prot:
                    c_protected += 1
            flips.append({"task_id": tid, "family": r0["family"],
                          "direction": direction, "protected": is_prot})
    return {"n11": n11, "b": b, "c": c, "n00": n00,
            "c_protected": c_protected, "flips": flips}


def mcnemar_exact(b: int, c: int) -> float:
    """Nhận số nguyên không âm b, c và trả xác suất McNemar exact hai phía.

    Giá trị nằm trong [0, 1]. Không có cặp bất đồng thì p=1. Đầu vào ngoài
    miền gây ValueError. Ví dụ b=10, c=4 cho p xấp xỉ 0,1796.

    Xem docs/STATS.md § McNemar exact.
    """
    if not _is_int(b) or not _is_int(c) or b < 0 or c < 0:
        raise ValueError("b và c phải là số nguyên không âm")
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(comb(n, i) for i in range(min(b, c) + 1))
    return min(1.0, (2 * tail) / (2 ** n))


def decide(stats: dict, prereg: dict) -> tuple[str, list[str]]:
    """Nhận thống kê val hợp lệ và ngưỡng khóa, trả quyết định cùng lý do.

    ACCEPT khi thỏa mọi ngưỡng gate, danh sách lý do khi đó rỗng hoặc chứa
    ghi chú. REJECT trả đúng một chuỗi tiếng Việt cho mỗi ngưỡng bị vi phạm,
    chỉ áp alpha nếu require_significance bật. Giá trị bằng
    ngưỡng được chấp nhận. Ví dụ gain=3 với min_net_gain=4 cho REJECT,
    CLI thoát 1. EvidenceError và ERROR thuộc bước kiểm bằng chứng.

    Xem docs/BENCHMARK.md § Ngưỡng, docs/CONTRACTS.md § Bằng chứng gate.
    """
    eps = 1e-9  # mọi ngưỡng tính cả dấu bằng, tránh lệch số thực
    reasons: list[str] = []

    gain = stats["b"] - stats["c"]
    if gain < prereg["min_net_gain"]:
        reasons.append(
            f"Lợi ròng b − c = {gain} thấp hơn ngưỡng tối thiểu {prereg['min_net_gain']}")

    if stats["c"] > prereg["max_broken"]:
        reasons.append(
            f"Số bài bị làm hỏng c = {stats['c']} vượt ngưỡng {prereg['max_broken']}")

    if stats["c_protected"] > prereg["max_protected_broken"]:
        reasons.append(
            f"Số bài protected bị làm hỏng {stats['c_protected']} vượt ngưỡng "
            f"{prereg['max_protected_broken']}")

    if stats["critical"] > prereg["max_critical"]:
        reasons.append(
            f"Số lỗi critical {stats['critical']} vượt ngưỡng {prereg['max_critical']}")

    if stats["token_increase_pct"] > prereg["max_token_increase_pct"] + eps:
        reasons.append(
            f"Token tăng {stats['token_increase_pct']:.2f}% vượt ngưỡng "
            f"{prereg['max_token_increase_pct']}%")

    if prereg["require_significance"] and stats["p_value"] > prereg["alpha"] + eps:
        reasons.append(
            f"p = {stats['p_value']:.4f} lớn hơn alpha = {prereg['alpha']}")

    return ("REJECT", reasons) if reasons else ("ACCEPT", [])