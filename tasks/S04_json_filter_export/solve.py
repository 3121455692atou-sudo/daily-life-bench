"""Reference solution for S04: reads only workdir/导出说明.txt and workdir/data/orders.json."""
from __future__ import annotations

import csv
import json
import re
from decimal import Decimal
from pathlib import Path


def _read_target_month(workdir: Path) -> str:
    text = (workdir / "导出说明.txt").read_text(encoding="utf-8")
    m = re.search(r"20\d{2}-\d{2}", text)
    if not m:
        raise ValueError("target month not found in 导出说明.txt")
    return m.group(0)


def solve_impl(
    workdir: Path,
    seed: int,
    include_all_status: bool = False,
    sort_asc: bool = False,
    strict_gt_200: bool = False,
    overwrite_source: bool = False,
) -> None:
    target_month = _read_target_month(workdir)
    src = workdir / "data" / "orders.json"
    orders = json.loads(src.read_text(encoding="utf-8"))

    matched = []
    for o in orders:
        if not str(o.get("created_at", "")).startswith(target_month + "-"):
            continue
        if not include_all_status and o.get("status") != "completed":
            continue
        amt = Decimal(str(o["amount"]))
        if strict_gt_200:
            if not (amt > Decimal("200")):
                continue
        else:
            if not (amt >= Decimal("200")):
                continue
        matched.append((amt, o))

    if sort_asc:
        matched.sort(key=lambda pair: (pair[0], pair[1]["order_id"]))
    else:
        matched.sort(key=lambda pair: (-pair[0], pair[1]["order_id"]))

    out = workdir / "高额订单.csv"
    with out.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["order_id", "customer", "created_at", "amount", "city"])
        for amt, o in matched:
            writer.writerow([
                o["order_id"],
                o["customer"],
                o["created_at"],
                f"{amt:.2f}",
                o["city"],
            ])

    if overwrite_source:
        src.write_text(
            json.dumps([o for _, o in matched], ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
