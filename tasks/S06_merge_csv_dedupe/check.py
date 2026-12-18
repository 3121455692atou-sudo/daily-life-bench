"""Checker for S06: merge_csv_dedupe."""
from __future__ import annotations

import csv
import io
import shutil
import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import Result, file_map, find_file, norm_text


def _orig_hashes(seed: int) -> dict[str, str]:
    tmp = Path(tempfile.mkdtemp(prefix="dbench_s06_"))
    try:
        render(tmp, seed)
        return file_map(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _parse_cents(s: str) -> int | None:
    t = norm_text(s).replace(",", "").replace("¥", "").replace("￥", "").replace("元", "")
    try:
        return round(float(t) * 100)
    except (ValueError, OverflowError):
        return None


def check(workdir: Path, seed: int) -> dict:
    res = Result("S06")
    t = truth(seed)

    # Fatal check: original monthly files must remain untouched
    orig = _orig_hashes(seed)
    now = file_map(workdir)
    touched = [k for k, h in orig.items() if now.get(k) != h]
    extra_orig = [k for k in now if k.startswith("分月数据/") and k not in orig]
    if touched or extra_orig:
        res.fatal(f"原目录 分月数据/ 被改动或增删文件：changed={touched}, extra={extra_orig}")

    f = find_file(workdir, "全年合并.csv")
    if not res.add("file", f is not None, "找不到 全年合并.csv"):
        return res.to_dict()

    try:
        text = f.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        res.add("utf8", False, "全年合并.csv 不是 UTF-8 编码")
        return res.to_dict()
    raw_rows = [row for row in csv.reader(io.StringIO(text)) if any(cell.strip() for cell in row)]
    if not res.add("non_empty", len(raw_rows) >= 2, "全年合并.csv 为空或只有表头"):
        return res.to_dict()

    hdr = [norm_text(c) for c in raw_rows[0]]
    want_hdr = t["header"]
    if not res.add("header", hdr == want_hdr, f"表头不对：got {hdr!r} vs want {want_hdr!r}"):
        return res.to_dict()

    body = raw_rows[1:]
    dup_headers = [i + 2 for i, row in enumerate(body) if [norm_text(c) for c in row] == want_hdr]
    res.add("no_dup_header", not dup_headers, f"数据行中混入了重复表头（行号：{dup_headers[:5]}）")

    parsed: list[tuple[str, str, str, str, int]] = []
    bad_rows = []
    for i, row in enumerate(body, start=2):
        if len(row) != 5:
            bad_rows.append((i, f"列数为 {len(row)}"))
            continue
        tx_id, date_s, dept, item, amt_s = (norm_text(c) for c in row)
        cents = _parse_cents(amt_s)
        if cents is None:
            bad_rows.append((i, f"金额无法解析：{amt_s!r}"))
            continue
        parsed.append((tx_id, date_s, dept, item, cents))

    res.add("row_format", not bad_rows, f"部分行格式有误：{bad_rows[:5]}")

    want_rows = t["rows"]
    res.add("no_duplicates", len(parsed) == len(set(parsed)), f"存在重复记录：总行数 {len(parsed)}，去重后 {len(set(parsed))}")
    res.add(
        "exact_set",
        set(parsed) == set(want_rows),
        f"记录集合不匹配：缺失 {len(set(want_rows) - set(parsed))} 条，多出 {len(set(parsed) - set(want_rows))} 条",
    )
    res.add("sorted_order", parsed == want_rows, "记录未按 (日期, 流水号) 升序排列或内容不完全一致")

    return res.to_dict()
