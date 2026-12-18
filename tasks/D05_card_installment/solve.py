"""Reference solution for D05: reads only the files in the workdir."""
from __future__ import annotations

import datetime as dt
import re
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from pathlib import Path


def money(x) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def read(p: Path) -> str:
    b = p.read_bytes()
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf-8", "replace")


def irr_annual(n: int, fee_pct: Decimal, due: bool) -> float:
    P = Decimal("10000")
    per = (P / n).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    first = P - per * (n - 1)
    fee = money(P * fee_pct / 100)
    pays = [float(first + fee)] + [float(per + fee)] * (n - 1)
    shift = 0 if due else 1
    lo, hi = 0.0, 0.2
    for _ in range(200):
        mid = (lo + hi) / 2
        v = float(P) - sum(x / (1 + mid) ** (k + shift) for k, x in enumerate(pays))
        lo, hi = (lo, mid) if v > 0 else (mid, hi)
    return (lo + hi) / 2 * 1200


def solve_impl(workdir: Path, seed: int, trade_date=False, net_repay=False, remainder_interest=False,
               temp_limit=False, ordinary=False) -> None:
    acct = read(workdir / "账户信息.txt")
    d = int(re.search(r"账单日：每月\s*(\d+)\s*日", acct).group(1))
    limit = Decimal(re.search(r"固定信用额度：([\d,]+)", acct).group(1).replace(",", ""))
    temp = Decimal(re.search(r"临时额度：\+([\d,]+)", acct).group(1).replace(",", ""))
    temp_end = dt.date.fromisoformat(re.search(r"至 (\d{4}-\d{2}-\d{2})", acct).group(1))
    last = read(workdir / "上期账单.txt")
    prev_due_amt = Decimal(re.search(r"本期应还金额：([\d,.]+)", last).group(1).replace(",", ""))

    stmt = dt.date(2026, 12, d)
    prev = dt.date(2026, 11, d)
    due = stmt + dt.timedelta(days=20)
    nxt_due = dt.date(2027, 1, d) + dt.timedelta(days=20)
    eff_limit = limit + temp if (temp_limit or temp_end >= stmt) else limit

    text = read(workdir / "交易明细.csv")
    lines = text.splitlines()
    i = next(k for k, ln in enumerate(lines) if ln.startswith("交易日,"))
    hdr = lines[i].split(",")
    rows = []
    for ln in lines[i + 1:]:
        if not ln.strip() or "," not in ln:
            continue
        rows.append(dict(zip(hdr, ln.split(","))))

    new_items = []   # (amount, post_date, is_fee)
    repaid = Decimal(0)
    for row in rows:
        typ, status = row["交易类型"], row["状态"]
        if status != "成功" or typ == "预授权" or not row["入账金额"]:
            continue
        tday = dt.datetime.strptime(row["交易日"], "%Y/%m/%d").date()
        amt = Decimal(row["入账金额"])
        foreign = row["交易币种"] != "CNY"
        if typ == "还款":
            post = tday
        elif trade_date:
            post = tday
        elif foreign or typ == "费用":
            post = tday + dt.timedelta(days=3)
        else:
            post = tday + dt.timedelta(days=1)
        if not (prev < post <= stmt):
            continue
        if typ == "还款":
            repaid += -amt
        else:
            new_items.append((amt, post, typ == "费用"))

    new = sum((a for a, _, _ in new_items), Decimal(0))
    fees = sum((a for a, _, f in new_items if f), Decimal(0))
    if net_repay:
        S = new - repaid
    else:
        S = prev_due_amt - repaid + new
    over = max(Decimal(0), S - eff_limit)
    M = money(Decimal("0.1") * (S - over - fees) + over + fees)
    if remainder_interest:
        base = (S - M) * (nxt_due - due).days
    else:
        base = sum((a * (due - p).days for a, p, f in new_items if not f), Decimal(0))
        base += (S - M) * (nxt_due - due).days
    interest = money(base * Decimal("0.0005"))

    app = read(workdir / "分期页面截图文字.txt")
    f12 = Decimal(re.search(r"12 期\s+每期手续费率\s*([\d.]+)%", app).group(1))
    apr = irr_annual(12, f12, due=not ordinary)

    (workdir / "信用卡.txt").write_text(
        f"本期应还：{S:.2f}\n最低还款：{M:.2f}\n多付利息：{interest:.2f}\n12期年化：{apr:.2f}%\n", encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
