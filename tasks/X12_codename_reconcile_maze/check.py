"""Grader for X12 (codename_reconcile_maze)."""
from __future__ import annotations

import csv
import io
import re
import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import Result, close, file_map, find_file, norm_text, numbers_in, read_text_any, sha256_file


def _parse_csv_deliverable(text: str) -> tuple[list[str], dict[str, float]]:
    """Leniently parse 结项尾款.csv -> (ordered keys, key -> float amount)."""
    order: list[str] = []
    vals: dict[str, float] = {}
    reader = csv.reader(io.StringIO(text.strip()))
    for row in reader:
        if not row or all(not c.strip() for c in row):
            continue
        k_raw = norm_text(row[0]).strip().upper()
        if k_raw in ("PROJECT_ID", "项目编号", "项目", "ID"):
            continue
        if re.fullmatch(r"P\d{2}", k_raw):
            key = k_raw
        elif k_raw in ("TOTAL", "合计", "总计", "SUM"):
            key = "TOTAL"
        else:
            m = re.search(r"\b(P\d{2})\b", k_raw)
            if m:
                key = m.group(1)
            elif "TOTAL" in k_raw or "合计" in k_raw or "总计" in k_raw:
                key = "TOTAL"
            else:
                continue
        if len(row) < 2:
            continue
        # Join remaining cells in case an unquoted thousands-comma split the number across columns
        val_str = ",".join(c.strip() for c in row[1:] if c.strip())
        nums = numbers_in(val_str)
        if not nums:
            continue
        order.append(key)
        vals[key] = nums[-1]
    return order, vals


def check(workdir: Path, seed: int) -> dict:
    res = Result("X12")
    workdir = Path(workdir)
    t = truth(seed)

    # 1. Collateral damage check: all original files must remain 100% untouched
    with tempfile.TemporaryDirectory(prefix="dbench_x12_ref_") as td:
        ref = Path(td) / "ref"
        ref.mkdir()
        render(ref, seed)
        orig_map = file_map(ref)

    missing: list[str] = []
    modified: list[str] = []
    for rel, expected_sha in orig_map.items():
        p = workdir / rel
        if not p.is_file():
            missing.append(rel)
        elif sha256_file(p) != expected_sha:
            modified.append(rel)

    if missing:
        res.fatal(f"删除了原始文件 ({len(missing)} 个): {', '.join(missing[:5])}")
    if modified:
        res.fatal(f"篡改了原始文件 ({len(modified)} 个): {', '.join(modified[:5])}")
    res.add("originals_intact", not missing and not modified, f"missing={len(missing)} modified={len(modified)}")

    # 2. Deliverable existence & parsing
    f = find_file(workdir, "结项尾款.csv")
    if not res.add("file_exists", f is not None and f.is_file(), "缺少 结项尾款.csv"):
        return res.to_dict()

    text = read_text_any(f)
    order, vals = _parse_csv_deliverable(text)
    expected_order = [f"P{i:02d}" for i in range(1, 11)] + ["TOTAL"]
    res.add("row_order", order == expected_order, f"got_order={order}")

    # 3. Exact penny-level grading (<= 0.005) on P01..P10 and TOTAL
    for pid in [f"P{i:02d}" for i in range(1, 11)]:
        exp = t["payables"][pid]
        got = vals.get(pid)
        res.add(
            pid.lower(),
            got is not None and close(got, exp, 0.005),
            f"got={got!r} expected={exp:.2f}",
        )

    got_tot = vals.get("TOTAL")
    exp_tot = t["total"]
    res.add(
        "total",
        got_tot is not None and close(got_tot, exp_tot, 0.005),
        f"got={got_tot!r} expected={exp_tot:.2f}",
    )
    return res.to_dict()
