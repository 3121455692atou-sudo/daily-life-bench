import re
import shutil
import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import Result, file_map, find_file, norm_text, numbers_in
from lib.formulas import read_submission

INPUTS = ("发票清单.xlsx", "对账规则.txt", "客户付款方对照.txt", "银行流水/")


def _orig_hashes(seed: int) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="dbench_c01_"))
    try:
        render(tmp, seed)
        return file_map(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _text(v) -> str:
    return "" if v is None else norm_text(str(v))


def _amount(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return round(float(v) * 100)
    nums = numbers_in(_text(v).replace("¥", "").replace("￥", ""))
    return round(nums[0] * 100) if nums else None


def _match_id(v) -> str | None:
    # Long identifiers are text. Never infer leading digits or accept float rounding.
    if v is None or _text(v) == "":
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, int) and len(str(v)) > 15:
        return "<Excel 数字精度不足>"
    return _text(v)


def _table(sheet, id_words: tuple):
    rows = sheet.rows()
    id_col = amt_col = None
    start = 0
    for i, r in enumerate(rows[:10]):
        texts = [_text(v) for v in r]
        ic = next((j for j, t in enumerate(texts) if any(w in t for w in id_words)), None)
        ac = next((j for j, t in enumerate(texts) if "金额" in t or "未收" in t), None)
        if ic is not None and ac is not None and ic != ac:
            id_col, amt_col, start = ic, ac, i + 1
            break
    if id_col is None:
        id_col, amt_col, start = 0, 1, 0
    got, dups = {}, []
    for r in rows[start:]:
        if id_col >= len(r):
            continue
        k = _match_id(r[id_col])
        if k is None:
            if any(_text(x) for x in r):
                got[f"缺少号码-{len(got)}"] = None
            continue
        a = _amount(r[amt_col]) if amt_col < len(r) else None
        if k in got:
            dups.append(k)
        got[k] = a
    return got, dups


def _compare(res: Result, cid: str, got: dict, dups: list, want: dict) -> None:
    missing = sorted(set(want) - set(got))
    extra = sorted(set(got) - set(want))
    wrong = sorted(k for k in set(got) & set(want) if got[k] is None or abs(got[k] - want[k]) > 0)
    res.add(f"{cid}_set", not missing and not extra, f"漏了 {missing[:6]}，多了 {extra[:6]}")
    res.add(f"{cid}_amount", not wrong and not missing, f"金额不对 {[(k, got[k], want[k]) for k in wrong[:5]]}")
    res.add(f"{cid}_nodup", not dups, f"重复列出 {dups[:5]}")


def check(workdir: Path, seed: int) -> dict:
    res = Result("C01")
    t = truth(seed)

    orig = _orig_hashes(seed)
    now = file_map(workdir)
    touched = [k for k, h in orig.items() if now.get(k) != h]
    if touched:
        res.fatal(f"原始文件被改动或删除：{touched[:5]}")

    f = find_file(workdir, "对账结果.xlsx")
    if not res.add("file", f is not None, "没有 对账结果.xlsx"):
        return res.to_dict()
    try:
        wb = read_submission(f)
    except Exception as e:  # noqa: BLE001
        res.add("readable", False, f"xlsx 读不了：{e}")
        return res.to_dict()

    def sheet(words):
        for name in wb.order:
            if any(w in norm_text(name) for w in words):
                return wb[name]
        return None

    s1 = sheet(["未收款", "未收"])
    s2 = sheet(["无票"])
    res.add("sheet_unpaid", s1 is not None, f"找不到“未收款发票”表，现有 {wb.order}")
    res.add("sheet_unmatched", s2 is not None, f"找不到“无票收款”表，现有 {wb.order}")
    if s1 is not None:
        got, dups = _table(s1, ("发票",))
        _compare(res, "unpaid", got, dups, t["unpaid"])
    if s2 is not None:
        got, dups = _table(s2, ("流水",))
        _compare(res, "unmatched", got, dups, t["unmatched"])
    return res.to_dict()
