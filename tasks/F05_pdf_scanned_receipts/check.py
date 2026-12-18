"""Checker for F05_pdf_scanned_receipts."""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from gen import truth
from lib.common import (
    Result,
    close,
    find_file,
    labeled_value,
    norm_text,
    numbers_in,
    read_text_any,
    sha256_file,
)


def _norm_no(s: str) -> str | None:
    s = re.sub(r"\s+", "", norm_text(s)).upper()
    m = re.search(r"(?:NO\.?)?(\d{6})", s)
    if not m:
        return None
    return f"NO.{m.group(1)}"


def _norm_date(s: str) -> str | None:
    s = norm_text(s)
    m = re.search(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", s)
    if not m:
        return None
    return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def _norm_cat(s: str) -> str:
    s = re.sub(r"\s+", "", norm_text(s))
    mapping = {
        "交通": "交通费",
        "交通费": "交通费",
        "差旅交通": "交通费",
        "住宿": "住宿费",
        "住宿费": "住宿费",
        "酒店住宿": "住宿费",
        "餐饮": "餐饮费",
        "餐饮费": "餐饮费",
        "餐费": "餐饮费",
        "办公": "办公费",
        "办公费": "办公费",
        "办公用品": "办公费",
        "礼品卡": "礼品卡",
    }
    return mapping.get(s, s)


def _col_index(headers: list[str], candidates: list[str], fallback: int) -> int:
    normed = [re.sub(r"\s+", "", norm_text(h)) for h in headers]
    for cand in candidates:
        for i, h in enumerate(normed):
            if cand == h:
                return i
    for cand in candidates:
        for i, h in enumerate(normed):
            if cand in h:
                return i
    return fallback


def _parse_csv(text: str) -> list[dict]:
    reader = csv.reader(io.StringIO(text.strip()))
    rows = [r for r in reader if any(c.strip() for c in r)]
    if not rows:
        return []
    first = [norm_text(c) for c in rows[0]]
    has_header = any(k in "".join(first) for k in ("单据号", "票号", "日期", "类别", "金额"))
    if has_header:
        headers = first
        data_rows = rows[1:]
        i_no = _col_index(headers, ["单据号", "票号", "编号"], 0)
        i_date = _col_index(headers, ["日期", "开票日期"], 1)
        i_cat = _col_index(headers, ["类别", "费用类别", "类型"], 2)
        i_amt = _col_index(headers, ["有效金额", "报销金额", "金额", "实付金额"], 3)
    else:
        data_rows = rows
        i_no, i_date, i_cat, i_amt = 0, 1, 2, 3

    out = []
    for r in data_rows:
        def get(idx: int) -> str:
            return norm_text(r[idx]) if idx < len(r) else ""

        joined = "".join(r)
        if any(k in joined for k in ("合计", "总计")) and _norm_no(get(i_no)) is None:
            continue
        nums = numbers_in(get(i_amt))
        out.append({
            "no": _norm_no(get(i_no)),
            "raw_no": get(i_no),
            "date": _norm_date(get(i_date)),
            "category": _norm_cat(get(i_cat)),
            "amount": nums[0] if nums else None,
        })
    return out


def check(workdir: Path, seed: int) -> dict:
    res = Result("F05")
    t = truth(seed)

    # 1) Integrity of original source files (fatal if modified or deleted)
    src_ok = True
    for rel, exp_sha in t["src_hashes"].items():
        p = workdir / rel
        if not p.is_file() or sha256_file(p) != exp_sha:
            src_ok = False
            res.fatal(f"modified or deleted original source file: {rel}")
            break
    res.add("source_intact", src_ok, "原始扫描 PDF 与说明文件保持不变")

    # 2) Check 报销审核.csv
    csv_path = find_file(workdir, "报销审核.csv")
    if res.add("csv_exists", csv_path is not None, "缺少 报销审核.csv"):
        rows = _parse_csv(read_text_any(csv_path))
        got_nos = [r["no"] for r in rows]
        exp_list = t["valid_receipts"]
        exp_by_no = {x["no"]: x for x in exp_list}
        exp_nos = [x["no"] for x in exp_list]

        valid_ids = [x for x in got_nos if x is not None]
        res.add(
            "csv_no_duplicates",
            len(valid_ids) == len(rows) and len(valid_ids) == len(set(valid_ids)),
            f"rows={len(rows)}, unique_valid_nos={len(set(valid_ids))}",
        )
        res.add(
            "csv_sorted_asc",
            len(valid_ids) == len(rows) and valid_ids == sorted(valid_ids),
            f"order={valid_ids}",
        )
        got_set = set(valid_ids)
        exp_set = set(exp_nos)
        res.add(
            "csv_receipt_set",
            got_set == exp_set and len(rows) == len(exp_list),
            f"expected={exp_nos}, got={valid_ids}",
        )

        field_errs: list[str] = []
        for r in rows:
            exp = exp_by_no.get(r["no"] or "")
            if not exp:
                continue
            if r["date"] != exp["date"]:
                field_errs.append(f"{r['no']}: date {r['date']} != {exp['date']}")
            if r["category"] != exp["category"]:
                field_errs.append(f"{r['no']}: cat {r['category']} != {exp['category']}")
            exp_yuan = exp["cents"] / 100.0
            if r["amount"] is None or not close(r["amount"], exp_yuan, 0.005):
                field_errs.append(f"{r['no']}: amt {r['amount']} != {exp_yuan:.2f}")
        res.add(
            "csv_fields_exact",
            got_set == exp_set and not field_errs,
            "; ".join(field_errs[:4]) if field_errs else "全部有效单据明细精确匹配",
        )

    # 3) Check 审核结论.txt
    txt_path = find_file(workdir, "审核结论.txt")
    if not res.add("summary_exists", txt_path is not None, "缺少 审核结论.txt"):
        return res.to_dict()
    text = read_text_any(txt_path)

    v = labeled_value(text, ["有效单据数", "有效张数", "有效笔数"]) or ""
    nums = numbers_in(v)
    got_cnt = nums[0] if nums else None
    res.add(
        "valid_count",
        got_cnt is not None and int(got_cnt) == got_cnt and int(got_cnt) == t["valid_count"],
        f"got {got_cnt!r}, expected {t['valid_count']}",
    )

    v = labeled_value(text, ["报销总额", "有效总额", "总金额"]) or ""
    nums = numbers_in(v)
    got_tot = nums[0] if nums else None
    exp_tot = t["total_cents"] / 100.0
    res.add(
        "total_amount",
        got_tot is not None and close(got_tot, exp_tot, 0.005),
        f"got {got_tot!r}, expected {exp_tot:.2f}",
    )

    v = labeled_value(text, ["作废单据号", "作废票号", "已作废单据号"]) or ""
    got_void = _norm_no(v)
    res.add("void_no", got_void == t["void_no"], f"got {got_void!r}, expected {t['void_no']!r}")

    v = labeled_value(text, ["重复单据号", "重复扫描单据号", "重复票号"]) or ""
    got_dup = _norm_no(v)
    res.add("dup_no", got_dup == t["dup_no"], f"got {got_dup!r}, expected {t['dup_no']!r}")

    v = labeled_value(text, ["核减批注单据号", "批注单据号", "核减单据号", "红笔批注单据号"]) or ""
    got_red = _norm_no(v)
    res.add("red_no", got_red == t["red_no"], f"got {got_red!r}, expected {t['red_no']!r}")

    return res.to_dict()
