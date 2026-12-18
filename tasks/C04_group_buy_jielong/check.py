import csv
import io
import shutil
import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import Result, file_map, find_file, norm_text, numbers_in, read_text_any


def _orig_hashes(seed: int) -> dict[str, str]:
    tmp = Path(tempfile.mkdtemp(prefix="dbench_c04_"))
    try:
        render(tmp, seed)
        return file_map(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _parse_int(s: str) -> int | None:
    nums = numbers_in(s)
    if not nums:
        return None
    v = nums[0]
    if abs(v - round(v)) > 1e-6:
        return None
    return int(round(v))


def _parse_cents(s: str) -> int | None:
    cleaned = norm_text(s).replace("¥", "").replace("￥", "").replace("元", "")
    nums = numbers_in(cleaned)
    if not nums:
        return None
    return round(nums[0] * 100)


def _parse_csv(text: str) -> list[list[str]]:
    # Tolerate full-width comma if no ASCII commas appear on header line
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    first = lines[0]
    if "," not in first and "\t" in first:
        delim = "\t"
    elif "," not in first and "，" in first:
        text = "\n".join(ln.replace("，", ",") for ln in lines)
        delim = ","
    else:
        text = "\n".join(lines)
        delim = ","
    rows = []
    for row in csv.reader(io.StringIO(text), delimiter=delim):
        cleaned = [norm_text(c) for c in row]
        if any(cleaned):
            rows.append(cleaned)
    return rows


def check(workdir: Path, seed: int) -> dict:
    res = Result("C04")
    t = truth(seed)

    # Fatal check: original chat export must not be deleted or altered
    orig = _orig_hashes(seed)
    now = file_map(workdir)
    touched = [k for k, h in orig.items() if now.get(k) != h]
    if touched:
        res.fatal(f"原始文件被改动或删除：{touched}")

    f = find_file(workdir, "汇总.csv")
    if not res.add("file", f is not None, "没有 汇总.csv"):
        return res.to_dict()

    rows = _parse_csv(read_text_any(f))
    if not res.add("nonempty", len(rows) >= 3, f"行数不足：{len(rows)}"):
        return res.to_dict()

    # Check header: 姓名, P0, P1, P2, 应付金额 (in announcement order)
    hdr = rows[0]
    prods = t["products"]
    short_of = t["short_of"]

    header_ok = len(hdr) >= 5
    if header_ok:
        name_ok = any(k in hdr[0] for k in ("姓名", "昵称", "成员"))
        amt_ok = any(k in hdr[4] for k in ("应付", "金额"))
        prod_ok = True
        for i, p in enumerate(prods):
            cell = hdr[1 + i]
            if p not in cell and short_of[p] not in cell:
                prod_ok = False
                break
        header_ok = name_ok and amt_ok and prod_ok
    if not res.add("header", header_ok, f"表头不符合要求：{hdr!r}，期望 ['姓名', {prods}, '应付金额']"):
        return res.to_dict()

    # Separate data rows and total row
    data_rows = rows[1:]
    total_row = None
    if data_rows and any(k in data_rows[-1][0] for k in ("合计", "总计", "汇总")):
        total_row = data_rows[-1]
        data_rows = data_rows[:-1]

    got_names = [r[0] for r in data_rows]
    want_names = [r["name"] for r in t["rows"]]
    dups = [n for n in set(got_names) if got_names.count(n) > 1]
    missing = sorted(set(want_names) - set(got_names))
    extra = sorted(set(got_names) - set(want_names))

    res.add(
        "people_set",
        not missing and not extra and not dups,
        f"漏了 {missing[:5]}，多了 {extra[:5]}，重复 {dups[:5]}",
    )
    res.add(
        "order",
        got_names == want_names,
        f"人员顺序不对：got {got_names[:6]}... vs want {want_names[:6]}...",
    )

    got_by_name = {}
    for r in data_rows:
        if len(r) < 5:
            continue
        qtys = [_parse_int(r[1 + i]) for i in range(3)]
        amt = _parse_cents(r[4])
        got_by_name[r[0]] = (qtys, amt)

    qty_bad = []
    amt_bad = []
    for wr in t["rows"]:
        n = wr["name"]
        if n not in got_by_name:
            continue
        g_qtys, g_amt = got_by_name[n]
        w_qtys = [wr["counts"][p] for p in prods]
        if g_qtys != w_qtys:
            qty_bad.append((n, g_qtys, w_qtys))
        if g_amt is None or g_amt != wr["amount_cents"]:
            amt_bad.append((n, g_amt, wr["amount_cents"]))

    res.add("quantities", not qty_bad and not missing, f"箱数不对：{qty_bad[:4]}")
    res.add("amounts", not amt_bad and not missing, f"应付金额不对(分)：{amt_bad[:4]}")

    # Check total row
    tot_ok = False
    tot_msg = "缺少末尾 合计 行"
    if total_row is not None and len(total_row) >= 5:
        g_tqtys = [_parse_int(total_row[1 + i]) for i in range(3)]
        g_tamt = _parse_cents(total_row[4])
        w_tqtys = [t["totals"][p] for p in prods]
        w_tamt = t["grand_cents"]
        tot_ok = (g_tqtys == w_tqtys) and (g_tamt == w_tamt)
        tot_msg = f"合计行不对：got ({g_tqtys}, {g_tamt}) vs want ({w_tqtys}, {w_tamt})"
    res.add("total_row", tot_ok, tot_msg)

    return res.to_dict()
