import datetime as dt
import re
import shutil
import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import Result, file_map, find_file, norm_text, numbers_in
from lib.xlsx import Cell
from lib.formulas import read_submission

CANON_ID_RE = re.compile(r"^HT-\d{4}-\d{3}$")


def _orig_hashes(seed: int) -> dict[str, str]:
    tmp = Path(tempfile.mkdtemp(prefix="dbench_c03_"))
    try:
        render(tmp, seed)
        return file_map(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _cell_text(cell: Cell | None) -> str:
    if cell is None or cell.value is None:
        return ""
    return norm_text(str(cell.value))


def _parse_amount_cents(cell: Cell | None) -> int | None:
    if cell is None or cell.value is None or isinstance(cell.value, bool):
        return None
    if isinstance(cell.value, (int, float)):
        return round(float(cell.value) * 100)
    txt = _cell_text(cell).replace("¥", "").replace("￥", "").replace("元", "")
    nums = numbers_in(txt)
    return round(nums[0] * 100) if nums else None


def _parse_expiry_iso(cell: Cell | None) -> str | None:
    if cell is None or cell.value is None or isinstance(cell.value, bool):
        return None
    if cell.is_date or cell.type == "d":
        d = cell.as_datetime()
        if d is not None:
            return d.date().isoformat()
    s = _cell_text(cell)
    # Accept YYYY-MM-DD (and optional time suffix 00:00:00)
    m = re.fullmatch(r"(\d{4})[-/年.](\d{1,2})[-/月.](\d{1,2})日?(?:\s+00:00(?::00)?)?", s)
    if m:
        try:
            d = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            return d.isoformat()
        except ValueError:
            return None
    return None


def check(workdir: Path, seed: int) -> dict:
    res = Result("C03")
    t = truth(seed)

    # 0. Protect original files (fatal if modified or deleted)
    orig = _orig_hashes(seed)
    now = file_map(workdir)
    touched = [k for k, h in orig.items() if now.get(k) != h]
    if touched:
        res.fatal(f"原始文件被改动或删除：{touched[:5]}")

    f = find_file(workdir, "合同台账.xlsx")
    if not res.add("file", f is not None, "没有 合同台账.xlsx"):
        return res.to_dict()

    try:
        wb = read_submission(f)
    except Exception as e:  # noqa: BLE001
        res.add("readable", False, f"xlsx 无法读取：{e}")
        return res.to_dict()

    visible = [wb[n] for n in wb.order if wb[n].state == "visible"]
    sheet = visible[0] if visible else wb.first
    rows = sheet.rows(values_only=False)

    # Locate header row & column indices
    header_idx = None
    id_col = cp_col = amt_col = exp_col = None
    for i, row in enumerate(rows[:10]):
        texts = [_cell_text(c) for c in row]
        ic = next((j for j, x in enumerate(texts) if "合同编号" in x or "编号" in x), None)
        cc = next((j for j, x in enumerate(texts) if "对方" in x or "相对方" in x), None)
        ac = next((j for j, x in enumerate(texts) if "金额" in x), None)
        ec = next((j for j, x in enumerate(texts) if "到期" in x or "截止" in x), None)
        if None not in (ic, cc, ac, ec) and len({ic, cc, ac, ec}) == 4:
            header_idx = i
            id_col, cp_col, amt_col, exp_col = ic, cc, ac, ec
            break

    if not res.add("headers", header_idx is not None, "未找到包含 合同编号/对方单位/金额/到期日 的表头行"):
        return res.to_dict()

    got_order: list[str] = []
    got_by_id: dict[str, dict] = {}
    dups: list[str] = []
    bad_ids: list[str] = []

    for row in rows[header_idx + 1 :]:
        if all(c is None or _cell_text(c) == "" for c in row):
            continue
        raw_id = _cell_text(row[id_col] if id_col < len(row) else None)
        if not raw_id:
            continue
        if raw_id in ("合计", "总计", "小计"):
            continue
        if not CANON_ID_RE.fullmatch(raw_id):
            bad_ids.append(raw_id)
        cp = _cell_text(row[cp_col] if cp_col < len(row) else None)
        amt = _parse_amount_cents(row[amt_col] if amt_col < len(row) else None)
        exp = _parse_expiry_iso(row[exp_col] if exp_col < len(row) else None)
        got_order.append(raw_id)
        if raw_id in got_by_id:
            dups.append(raw_id)
        got_by_id[raw_id] = {"counterparty": cp, "cents": amt, "expiry": exp}

    # The guide excludes terminations, while “currently active” can also
    # exclude natural expiry. Freeze the evaluation date for reproducibility.
    # Accept one consistent scope for the entire sheet, never a mix per row.
    current = [r for r in t["rows"] if r["expiry"] >= "2026-12-15"]
    if set(got_by_id) == {r["id"] for r in current}:
        accepted = current
    else:
        accepted = t["rows"]
    want_order = [r["id"] for r in accepted]
    want_by_id = {r["id"]: r for r in accepted}

    res.add("id_format", not bad_ids, f"合同编号未规范为 HT-YYYY-NNN：{bad_ids[:5]}")
    res.add("no_duplicates", not dups, f"合同编号重复：{dups[:5]}")

    missing = sorted(set(want_by_id) - set(got_by_id))
    extra = sorted(set(got_by_id) - set(want_by_id))
    res.add(
        "contract_set",
        not missing and not extra,
        f"漏列 {missing[:5]}，多列 {extra[:5]}",
    )
    res.add(
        "sorted_order",
        got_order == want_order,
        f"未按合同编号升序排列或集合不匹配（got {len(got_order)} 行，want {len(want_order)} 行）",
    )

    cp_errs = []
    amt_errs = []
    exp_errs = []
    for cid, want in want_by_id.items():
        got = got_by_id.get(cid)
        if got is None:
            continue
        if norm_text(got["counterparty"]) != norm_text(want["counterparty"]):
            cp_errs.append((cid, got["counterparty"], want["counterparty"]))
        if got["cents"] is None or got["cents"] != want["cents"]:
            amt_errs.append((cid, got["cents"], want["cents"]))
        if got["expiry"] != want["expiry"]:
            exp_errs.append((cid, got["expiry"], want["expiry"]))

    has_all = not missing
    res.add("counterparty", has_all and not cp_errs, f"对方单位不对：{cp_errs[:4]}")
    res.add("amount", has_all and not amt_errs, f"金额不对（单位分）：{amt_errs[:4]}")
    res.add("expiry", has_all and not exp_errs, f"到期日不对：{exp_errs[:4]}")

    return res.to_dict()
