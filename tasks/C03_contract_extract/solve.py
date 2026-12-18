"""Reference solution for C03: reads ONLY from workdir files (no generator internals)."""
from __future__ import annotations

import calendar
import datetime as dt
import re
from pathlib import Path

from lib.common import norm_text, read_text_any
from lib.docx import read_docx
from lib.xlsx import C, Sheet, write_xlsx

OUR_COMPANY = "星海智联科技有限公司"

CN_DIGITS = {"零": 0, "壹": 1, "贰": 2, "叁": 3, "肆": 4, "伍": 5, "陆": 6, "柒": 7, "捌": 8, "玖": 9}
CN_UNITS = {"拾": 10, "佰": 100, "仟": 1000}

ID_PAT = re.compile(r"[Hh][Tt]\s*[-—－–\s]?\s*(\d{4})\s*[-—－–\s]?\s*(\d{1,3})")
CN_AMT_PAT = re.compile(r"人民币\s*([零壹贰叁肆伍陆柒捌玖拾佰仟万亿\s]+[元圆][零壹贰叁肆伍陆柒捌玖角分整正\s]*)")
LOWER_AMT_PAT = re.compile(r"小写[：:]\s*[¥￥]?\s*([\d,]+(?:\.\d{1,2})?)")


def _read_doc_text(path: Path) -> str:
    if path.suffix.lower() == ".docx":
        return read_docx(path).all_text()
    return read_text_any(path)


def _norm_id(raw: str, *, normalize: bool = True) -> str:
    s = norm_text(raw)
    if not normalize:
        return s.strip()
    m = ID_PAT.search(s)
    if not m:
        raise ValueError(f"Cannot parse contract id from {raw!r}")
    return f"HT-{m.group(1)}-{int(m.group(2)):03d}"


def _extract_id(text: str, *, normalize: bool = True) -> str:
    t = norm_text(text)
    # Match label like "合同编号：" or "原合同编号：" (allowing OCR spaces between chars)
    m = re.search(r"(?:原\s*)?合\s*同\s*编\s*号\s*[：:]\s*([^\n）)]+)", t)
    if m:
        chunk = m.group(1).strip()
        if normalize:
            return _norm_id(chunk, normalize=True)
        return chunk.split()[0] if chunk else ""
    m2 = ID_PAT.search(t)
    if m2:
        return _norm_id(m2.group(0), normalize=normalize)
    raise ValueError("No contract ID found")


def _cn_section(s: str) -> int:
    total = 0
    cur: int | None = None
    for ch in s:
        if ch == "零":
            cur = None
        elif ch in CN_DIGITS:
            cur = CN_DIGITS[ch]
        elif ch in CN_UNITS:
            val = 1 if cur is None else cur
            total += val * CN_UNITS[ch]
            cur = None
    if cur is not None:
        total += cur
    return total


def cn_upper_to_cents(raw: str) -> int:
    s = re.sub(r"\s+", "", raw)
    if s.startswith("人民币"):
        s = s[3:]
    s = s.replace("圆", "元").rstrip("整正")
    if "元" in s:
        int_part, dec_part = s.split("元", 1)
    else:
        int_part, dec_part = s, ""

    yuan = 0
    if "亿" in int_part:
        left, int_part = int_part.split("亿", 1)
        yuan += _cn_section(left) * 100_000_000
    if "万" in int_part:
        left, int_part = int_part.split("万", 1)
        yuan += _cn_section(left) * 10_000
    if int_part:
        yuan += _cn_section(int_part)

    jiao = fen = 0
    mj = re.search(r"([零壹贰叁肆伍陆柒捌玖])角", dec_part)
    if mj:
        jiao = CN_DIGITS[mj.group(1)]
    mf = re.search(r"([零壹贰叁肆伍陆柒捌玖])分", dec_part)
    if mf:
        fen = CN_DIGITS[mf.group(1)]
    return yuan * 100 + jiao * 10 + fen


def _extract_amount_cents(text: str, *, use_lowercase: bool = False) -> int | None:
    t = norm_text(text)
    if use_lowercase:
        ml = LOWER_AMT_PAT.search(t)
        if ml:
            return round(float(ml.group(1).replace(",", "")) * 100)
    mu = CN_AMT_PAT.search(t)
    if mu:
        return cn_upper_to_cents(mu.group(1))
    ml = LOWER_AMT_PAT.search(t)
    if ml:
        return round(float(ml.group(1).replace(",", "")) * 100)
    return None


def _parse_cn_date(y: str, m: str, d: str) -> dt.date:
    return dt.date(int(y), int(m), int(d))


def _add_term(start: dt.date, *, years: int = 0, months: int = 0, minus_one: bool = True) -> dt.date:
    total_m = (start.year + years) * 12 + (start.month - 1) + months
    ty, tm0 = divmod(total_m, 12)
    tm = tm0 + 1
    last_day = calendar.monthrange(ty, tm)[1]
    target = dt.date(ty, tm, min(start.day, last_day))
    return target - dt.timedelta(days=1) if minus_one else target


def _extract_parties(text: str, *, always_party_b: bool = False) -> str:
    t = norm_text(text)
    lines = [ln.strip() for ln in t.splitlines() if ln.strip()]
    party_a = party_b = None
    for idx, ln in enumerate(lines):
        if party_a is None:
            m = re.match(r"^甲\s*方\s*[：:]\s*(.+)$", ln)
            if m:
                party_a = m.group(1).strip()
            elif re.fullmatch(r"甲\s*方", ln) and idx + 1 < len(lines):
                party_a = lines[idx + 1].strip()
        if party_b is None:
            m = re.match(r"^乙\s*方\s*[：:]\s*(.+)$", ln)
            if m:
                party_b = m.group(1).strip()
            elif re.fullmatch(r"乙\s*方", ln) and idx + 1 < len(lines):
                party_b = lines[idx + 1].strip()

    if always_party_b:
        return party_b or ""
    if party_a == OUR_COMPANY:
        return party_b or ""
    if party_b == OUR_COMPANY:
        return party_a or ""
    return party_b or party_a or ""


def _extract_dates_and_expiry(text: str, *, minus_one: bool = True) -> tuple[dt.date | None, dt.date]:
    t = norm_text(text)
    # Case 1: explicit end date: "至 YYYY年M月D日 止"
    m_exp = re.search(r"至\s*(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*止", t)
    m_start = re.search(r"(?:自|起始日期[：:])\s*(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", t)
    start_d = _parse_cn_date(*m_start.groups()) if m_start else None
    if m_exp:
        return start_d, _parse_cn_date(*m_exp.groups())

    # Case 2: start date + N years or M months
    m_yr = re.search(r"(?:合同期限|有效期|期限)\s*(\d+)\s*年", t)
    if start_d and m_yr:
        return start_d, _add_term(start_d, years=int(m_yr.group(1)), minus_one=minus_one)
    m_mo = re.search(r"(?:合同期限|有效期|期限)\s*(\d+)\s*个?月", t)
    if start_d and m_mo:
        return start_d, _add_term(start_d, months=int(m_mo.group(1)), minus_one=minus_one)

    raise ValueError(f"Could not parse expiry from text: {t[:200]}")


def _extract_sign_date(text: str) -> dt.date:
    t = norm_text(text)
    m = re.search(r"签\s*署\s*日\s*期\s*[：:]\s*(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", t)
    if not m:
        raise ValueError("Could not find signing date")
    return _parse_cn_date(*m.groups())


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    use_lowercase: bool = False,
    ignore_supplements: bool = False,
    no_minus_one: bool = False,
    wrong_supplement_order: bool = False,
    miss_id_norm: bool = False,
    always_party_b: bool = False,
    include_terminated: bool = False,
) -> None:
    minus_one = not no_minus_one
    normalize_ids = not miss_id_norm

    contracts: dict[str, dict] = {}
    for p in sorted((workdir / "合同").iterdir()):
        if not p.is_file() or p.name.startswith("."):
            continue
        txt = _read_doc_text(p)
        cid = _extract_id(txt, normalize=normalize_ids)
        cp = _extract_parties(txt, always_party_b=always_party_b)
        cents = _extract_amount_cents(txt, use_lowercase=use_lowercase)
        start_d, expiry_d = _extract_dates_and_expiry(txt, minus_one=minus_one)
        contracts[cid] = {
            "id": cid,
            "counterparty": cp,
            "cents": cents,
            "start": start_d,
            "expiry": expiry_d,
            "terminated": False,
        }

    if not ignore_supplements:
        sup_items = []
        for p in sorted((workdir / "补充协议").iterdir()):
            if not p.is_file() or p.name.startswith("."):
                continue
            txt = _read_doc_text(p)
            sign_d = _extract_sign_date(txt)
            sup_items.append((p.name, sign_d, txt))

        if wrong_supplement_order:
            # Bug: apply in filename alphabetical order instead of chronological signing date order
            sup_items.sort(key=lambda x: x[0])
        else:
            sup_items.sort(key=lambda x: (x[1], x[0]))

        for _fname, _sign_d, txt in sup_items:
            t = norm_text(txt)
            cid = _extract_id(t, normalize=normalize_ids)
            rec = contracts.get(cid)
            if rec is None:
                continue

            # Check termination agreement
            if ("解除并终止" in t or "合同解除" in t or "正式终止" in t) and not include_terminated:
                rec["terminated"] = True
                continue

            # Counterparty rename
            m_ren = re.search(r"正式更名为[“\"]([^”\"]+)[”\"]", t)
            if m_ren:
                rec["counterparty"] = m_ren.group(1).strip()

            # Amount change
            new_cents = _extract_amount_cents(t, use_lowercase=use_lowercase)
            if new_cents is not None:
                rec["cents"] = new_cents

            # Explicit new expiry date
            m_exp = re.search(r"(?:到期日|有效期)(?:变更为|延长至|调整为至)\s*(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", t)
            if m_exp:
                rec["expiry"] = _parse_cn_date(*m_exp.groups())
            else:
                # Revised term length from original start date
                m_term_y = re.search(r"有效期变更为\s*(\d+)\s*年", t)
                m_term_m = re.search(r"有效期变更为\s*(\d+)\s*个?月", t)
                if m_term_y and rec["start"]:
                    rec["expiry"] = _add_term(rec["start"], years=int(m_term_y.group(1)), minus_one=minus_one)
                elif m_term_m and rec["start"]:
                    rec["expiry"] = _add_term(rec["start"], months=int(m_term_m.group(1)), minus_one=minus_one)

    active = sorted(
        [c for c in contracts.values() if not c["terminated"]],
        key=lambda c: c["id"],
    )

    rows = [[
        C("合同编号", bold=True),
        C("对方单位", bold=True),
        C("金额（元）", bold=True),
        C("到期日", bold=True),
    ]]
    for c in active:
        rows.append([
            C(c["id"], fmt="@", text=True),
            C(c["counterparty"], fmt="@", text=True),
            C(round(c["cents"] / 100.0, 2), fmt="0.00"),
            C(c["expiry"].isoformat(), fmt="@", text=True),
        ])

    sh = Sheet(
        name="有效合同台账",
        rows=rows,
        col_widths={"A": 16, "B": 30, "C": 16, "D": 14},
    )
    write_xlsx(workdir / "合同台账.xlsx", [sh])


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
