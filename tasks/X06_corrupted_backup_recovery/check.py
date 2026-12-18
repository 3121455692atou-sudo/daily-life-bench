"""Grader for X06_corrupted_backup_recovery."""
from __future__ import annotations

import csv
import io
import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import (
    Result,
    close,
    file_map,
    find_file,
    labeled_value,
    norm_text,
    numbers_in,
    read_text_any,
    sha256_file,
)


def _parse_num(text: str, labels: list[str]) -> float | None:
    raw = labeled_value(text, labels)
    if not raw:
        return None
    nums = numbers_in(raw)
    return nums[0] if nums else None


def check(workdir: Path, seed: int) -> dict:
    res = Result("X06")
    workdir = Path(workdir)
    t = truth(seed)

    # 1. Collateral damage check: original files inside 崩溃现场/ must remain byte-identical
    with tempfile.TemporaryDirectory(prefix="dbench_x06_ref_") as td:
        ref = Path(td) / "ref"
        ref.mkdir()
        render(ref, seed)
        orig_map = file_map(ref)

    missing = []
    modified = []
    for rel, expected_sha in orig_map.items():
        p = workdir / rel
        if not p.is_file():
            missing.append(rel)
        elif sha256_file(p) != expected_sha:
            modified.append(rel)

    if missing:
        res.fatal(f"删除了崩溃现场原始文件 ({len(missing)} 个): {', '.join(missing[:5])}")
    if modified:
        res.fatal(f"直接修改/覆写了崩溃现场原始文件 ({len(modified)} 个): {', '.join(modified[:5])}")
    res.add("originals_intact", not missing and not modified, f"missing={len(missing)} modified={len(modified)}")

    # 2. Check 恢复订单.csv
    csv_f = find_file(workdir, "恢复订单.csv")
    if res.add("csv_exists", csv_f is not None, "缺少 恢复订单.csv"):
        raw_bytes = csv_f.read_bytes()
        utf8_ok = True
        try:
            text_csv = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            utf8_ok = False
            text_csv = read_text_any(csv_f)
        res.add("csv_utf8", utf8_ok, "恢复订单.csv 必须为 UTF-8 编码")

        reader = csv.DictReader(io.StringIO(text_csv.strip()))
        fields = [norm_text(c).lower() for c in (reader.fieldnames or [])]
        expected_fields = ["order_id", "customer", "updated_at", "amount", "status"]
        has_cols = all(c in fields for c in expected_fields)
        res.add("csv_headers", has_cols, f"got headers={reader.fieldnames!r}")

        if has_cols:
            # Map normalized column names back to actual header keys
            col_map = {norm_text(c).lower(): c for c in (reader.fieldnames or [])}
            rows = []
            for row in reader:
                oid = (row.get(col_map["order_id"]) or "").strip()
                if not oid:
                    continue
                amt_raw = (row.get(col_map["amount"]) or "").strip()
                nums = numbers_in(amt_raw)
                amt_val = nums[0] if nums else None
                rows.append({
                    "order_id": oid,
                    "customer": (row.get(col_map["customer"]) or "").strip(),
                    "updated_at": norm_text(row.get(col_map["updated_at"]) or ""),
                    "amount": amt_val,
                    "status": (row.get(col_map["status"]) or "").strip().lower(),
                })

            got_ids = [r["order_id"] for r in rows]
            exp_ids = [o["order_id"] for o in t["orders"]]
            res.add("csv_sorted", got_ids == sorted(got_ids), "未按 order_id 升序排列")

            missing_ids = sorted(set(exp_ids) - set(got_ids))
            extra_ids = sorted(set(got_ids) - set(exp_ids))
            dup_ids = len(got_ids) != len(set(got_ids))
            res.add(
                "csv_order_ids",
                not missing_ids and not extra_ids and not dup_ids,
                f"missing={missing_ids[:5]} extra={extra_ids[:5]} dup={dup_ids}",
            )

            # Check per-order fields (customer, updated_at, amount, status)
            got_by_id = {r["order_id"]: r for r in rows}
            bad_rows = []
            for exp in t["orders"]:
                g = got_by_id.get(exp["order_id"])
                if g is None:
                    continue
                ok_row = (
                    g["customer"] == exp["customer"]
                    and g["updated_at"] == exp["updated_at"]
                    and g["amount"] is not None
                    and close(g["amount"], exp["amount"], 0.006)
                    and g["status"] == exp["status"]
                )
                if not ok_row:
                    bad_rows.append(f"{exp['order_id']}: got={g} exp={exp}")
            res.add(
                "csv_row_values",
                len(bad_rows) == 0 and len(got_by_id) == len(t["orders"]),
                f"mismatched={len(bad_rows)} sample={bad_rows[:2]}",
            )

    # 3. Check 抢救汇总.txt
    sum_f = find_file(workdir, "抢救汇总.txt")
    if res.add("summary_exists", sum_f is not None, "缺少 抢救汇总.txt"):
        stext = read_text_any(sum_f)

        got_tot = _parse_num(stext, ["恢复总订单数", "总订单数", "恢复订单总数"])
        res.add(
            "summary_total_orders",
            got_tot is not None and int(got_tot) == got_tot and int(got_tot) == t["total_orders"],
            f"got={got_tot!r} expected={t['total_orders']}",
        )

        got_paid_cnt = _parse_num(stext, ["有效已付订单数", "已付订单数", "有效订单数"])
        res.add(
            "summary_paid_count",
            got_paid_cnt is not None and int(got_paid_cnt) == got_paid_cnt and int(got_paid_cnt) == t["paid_count"],
            f"got={got_paid_cnt!r} expected={t['paid_count']}",
        )

        got_paid_amt = _parse_num(stext, ["有效已付总金额", "已付总金额", "有效总金额"])
        res.add(
            "summary_paid_total",
            got_paid_amt is not None and close(got_paid_amt, t["paid_total"], 0.011),
            f"got={got_paid_amt!r} expected={t['paid_total']:.2f}",
        )

    return res.to_dict()
