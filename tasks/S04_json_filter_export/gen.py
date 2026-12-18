"""Generator for S04: filter JSON e-commerce orders and export sorted CSV.

Truth is computed constructively from generated order records using integer cents.
"""
from __future__ import annotations

import calendar
import hashlib
import json
from pathlib import Path

from lib.common import rng, write

_SURNAMES = ["林", "陈", "周", "许", "沈", "赵", "郑", "孙", "何", "唐", "宋", "顾", "韩", "方"]
_GIVEN = ["明远", "若溪", "嘉禾", "知夏", "思齐", "书瑶", "一航", "语桐", "景行", "清晏", "子昂", "安然", "星河", "沐辰"]
_CITIES = ["杭州", "成都", "南京", "苏州", "武汉", "青岛", "厦门", "西安", "长沙", "宁波"]
_OTHER_STATUSES = ["cancelled", "pending", "refunded"]


def _prev_month(year: int, month: int) -> tuple[int, int]:
    return (year - 1, 12) if month == 1 else (year, month - 1)


def _next_month(year: int, month: int) -> tuple[int, int]:
    return (year + 1, 1) if month == 12 else (year, month + 1)


def _cents_to_json_num(cents: int) -> int | float:
    if cents % 100 == 0:
        return cents // 100
    return round(cents / 100.0, 2)


def _cents_to_str(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def _build_dataset(seed: int) -> dict:
    r = rng(seed, "s04_orders")
    year = 2026
    target_m = r.choice([6, 7, 8, 9, 10, 11])
    target_month = f"{year}-{target_m:02d}"
    py, pm = _prev_month(year, target_m)
    ny, nm = _next_month(year, target_m)
    prev_last_day = calendar.monthrange(py, pm)[1]
    target_last_day = calendar.monthrange(year, target_m)[1]

    def rand_customer() -> str:
        return r.choice(_SURNAMES) + r.choice(_GIVEN)

    def rand_ts(y: int, m: int) -> str:
        last_d = calendar.monthrange(y, m)[1]
        d = r.randint(1, last_d)
        return f"{y}-{m:02d}-{d:02d} {r.randint(8, 22):02d}:{r.randint(0, 59):02d}:{r.randint(0, 59):02d}"

    raw_items: list[dict] = []

    def add_item(created_at: str, status: str, cents: int) -> None:
        raw_items.append({
            "customer": rand_customer(),
            "created_at": created_at,
            "status": status,
            "cents": cents,
            "city": r.choice(_CITIES),
        })

    # 1. Exact boundary cases in target month
    add_item(f"{target_month}-01 00:00:05", "completed", 20000)      # exact 200.00, start of month
    add_item(f"{target_month}-{target_last_day:02d} 23:59:50", "completed", 20000)  # exact 200.00, end of month
    add_item(rand_ts(year, target_m), "completed", 19999)            # just below threshold
    add_item(rand_ts(year, target_m), "completed", 19950)            # just below threshold

    # 2. Adjacent-month boundary distractors (completed, >= 200)
    add_item(f"{py}-{pm:02d}-{prev_last_day:02d} 23:59:59", "completed", 68000)
    add_item(f"{ny}-{nm:02d}-01 00:00:00", "completed", 54000)

    # 3. Tie-amount pairs in target month (completed, >= 200)
    tie_a = r.choice([29950, 32800, 41550])
    tie_b = r.choice([52000, 61240, 74900])
    add_item(rand_ts(year, target_m), "completed", tie_a)
    add_item(rand_ts(year, target_m), "completed", tie_a)
    add_item(rand_ts(year, target_m), "completed", tie_b)
    add_item(rand_ts(year, target_m), "completed", tie_b)

    # 4. More qualifying orders in target month (10-14 items)
    for _ in range(r.randint(10, 14)):
        cents = r.choice([
            r.randint(201, 980) * 100,
            r.randint(201, 980) * 100 + r.choice([10, 20, 50, 80]),
            r.randint(201, 980) * 100 + r.randint(1, 99),
        ])
        add_item(rand_ts(year, target_m), "completed", cents)

    # 5. Low-amount completed orders in target month (12-16 items)
    for _ in range(r.randint(12, 16)):
        cents = r.randint(1500, 19900)
        add_item(rand_ts(year, target_m), "completed", cents)

    # 6. Non-completed high-amount orders in target month (12-16 items)
    for _ in range(r.randint(12, 16)):
        cents = r.randint(20000, 95000)
        add_item(rand_ts(year, target_m), r.choice(_OTHER_STATUSES), cents)

    # 7. Other-month orders (16-22 items, mix of completed/non-completed and high/low)
    for _ in range(r.randint(16, 22)):
        ym_y, ym_m = r.choice([(py, pm), (ny, nm)])
        status = r.choice(["completed", "completed", "cancelled", "pending", "refunded"])
        cents = r.randint(5000, 92000)
        add_item(rand_ts(ym_y, ym_m), status, cents)

    r.shuffle(raw_items)

    orders_json: list[dict] = []
    orders_internal: list[dict] = []
    for idx, item in enumerate(raw_items, start=1):
        oid = f"ORD-{year}-{idx:04d}"
        rec_json = {
            "order_id": oid,
            "customer": item["customer"],
            "created_at": item["created_at"],
            "status": item["status"],
            "amount": _cents_to_json_num(item["cents"]),
            "city": item["city"],
        }
        orders_json.append(rec_json)
        orders_internal.append({**rec_json, "cents": item["cents"]})

    # Constructive truth: filter and sort by (-cents, order_id)
    matched = [
        o for o in orders_internal
        if o["created_at"].startswith(target_month + "-")
        and o["status"] == "completed"
        and o["cents"] >= 20000
    ]
    matched.sort(key=lambda o: (-o["cents"], o["order_id"]))
    expected_rows = [
        [o["order_id"], o["customer"], o["created_at"], _cents_to_str(o["cents"]), o["city"]]
        for o in matched
    ]

    orders_bytes = (json.dumps(orders_json, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    note_text = (
        "高额订单导出说明\n\n"
        f"目标月份：{target_month}\n"
        "筛选条件：下单时间在目标月份内，状态为 completed，且金额 >= 200 元\n"
        "排序方式：按金额降序，金额相同时按 order_id 升序\n"
    )
    note_bytes = note_text.encode("utf-8")

    return {
        "target_month": target_month,
        "orders_bytes": orders_bytes,
        "note_bytes": note_bytes,
        "orig_hashes": {
            "data/orders.json": hashlib.sha256(orders_bytes).hexdigest(),
            "导出说明.txt": hashlib.sha256(note_bytes).hexdigest(),
        },
        "expected_rows": expected_rows,
    }


def render(workdir: Path, seed: int) -> None:
    ds = _build_dataset(seed)
    write(workdir / "data" / "orders.json", ds["orders_bytes"])
    write(workdir / "导出说明.txt", ds["note_bytes"])


def truth(seed: int) -> dict:
    ds = _build_dataset(seed)
    return {
        "target_month": ds["target_month"],
        "orig_hashes": ds["orig_hashes"],
        "expected_rows": ds["expected_rows"],
    }
