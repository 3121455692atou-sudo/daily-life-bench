import csv
import io
import re
from pathlib import Path

from gen import truth
from lib.common import Result, find_file, sha256_file

EXPECTED_HEADER = ["order_id", "customer", "created_at", "amount", "city"]
AMOUNT_RE = re.compile(r"^\d+\.\d{2}$")


def check(workdir: Path, seed: int) -> dict:
    res = Result("S04")
    t = truth(seed)

    # Fatal check: source files must stay untouched
    for rel, want_sha in t["orig_hashes"].items():
        p = workdir / rel
        if not p.is_file() or sha256_file(p) != want_sha:
            res.fatal(f"原文件 {rel} 被修改或删除")

    out_path = find_file(workdir, "高额订单.csv")
    if not res.add("file_exists", out_path is not None and out_path.is_file(), "缺少 高额订单.csv"):
        return res.to_dict()

    raw = out_path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        res.add("valid_utf8", False, "高额订单.csv 不是合法的 UTF-8 编码")
        return res.to_dict()
    res.add("valid_utf8", True, "")

    rows = [r for r in csv.reader(io.StringIO(text)) if any(cell.strip() for cell in r)]
    if not res.add("has_header", bool(rows), "CSV 为空"):
        return res.to_dict()

    header = [c.strip() for c in rows[0]]
    res.add("header_exact", header == EXPECTED_HEADER, f"表头为 {header}，期望 {EXPECTED_HEADER}")

    data_rows = [[c.strip() for c in r] for r in rows[1:]]
    expected = t["expected_rows"]
    res.add("row_count", len(data_rows) == len(expected), f"共 {len(data_rows)} 行，期望 {len(expected)} 行")

    bad_amt = [r[3] for r in data_rows if len(r) >= 4 and not AMOUNT_RE.fullmatch(r[3])]
    res.add("amount_two_decimals", not bad_amt, f"金额未按两位小数格式化：{bad_amt[:5]}")

    got_set = {tuple(r) for r in data_rows}
    want_set = {tuple(r) for r in expected}
    res.add(
        "filtered_set_exact",
        got_set == want_set,
        f"漏掉 {len(want_set - got_set)} 条，多出 {len(got_set - want_set)} 条",
    )

    res.add(
        "sort_order_exact",
        data_rows == expected,
        f"排序或记录内容与预期不一致（首条实际 {data_rows[0] if data_rows else None}，期望 {expected[0] if expected else None}）",
    )
    return res.to_dict()
