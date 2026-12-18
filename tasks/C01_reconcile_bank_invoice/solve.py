"""Reference solution for C01: reads only the files in the workdir."""
from __future__ import annotations

import csv
import itertools
import re
from decimal import Decimal
from pathlib import Path

from lib.xlsx import C, Sheet, read_xlsx, write_xlsx


def cents(s) -> int:
    if s is None:
        return 0
    if isinstance(s, (int, float)):
        return int((Decimal(str(s)) * 100).quantize(Decimal("1")))
    s = str(s).strip().replace(",", "").replace("，", "")
    if not s:
        return 0
    return int((Decimal(s) * 100).quantize(Decimal("1")))


def read_bank(workdir: Path, dedupe: bool = True):
    rows, seen, me = [], set(), None
    for p in sorted((workdir / "银行流水").glob("*.csv")):
        raw = p.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("gb18030")
        lines = text.splitlines()
        for ln in lines:
            if ln.startswith("户名"):
                me = ln.split(",", 1)[1].strip()
        start = next(i for i, ln in enumerate(lines) if ln.startswith("交易日期"))
        rdr = csv.reader(lines[start:])
        head = [h.strip() for h in next(rdr)]
        col = {h: i for i, h in enumerate(head)}
        for rec in rdr:
            if len(rec) < len(head) or not rec[0].strip().isdigit():
                continue
            g = lambda k: rec[col[k]].strip().strip("\t").strip()
            serial = g("交易流水号").lstrip("'=\"").rstrip("\"")
            if dedupe and serial in seen:
                continue
            seen.add(serial)
            rows.append({"date": g("交易日期"), "time": g("交易时间"), "serial": serial, "summary": g("摘要"),
                         "party": g("对方户名"), "debit": cents(g("借方发生额")), "credit": cents(g("贷方发生额")),
                         "note": g("附言")})
    return rows, me


def read_invoices(workdir: Path, dedupe: bool = True):
    sh = read_xlsx(workdir / "发票清单.xlsx").first
    rows = sh.rows()
    hi = next(i for i, r in enumerate(rows) if any(str(v).strip() == "发票号码" for v in r if v is not None))
    head = [str(v).strip() if v is not None else "" for v in rows[hi]]
    col = {h: i for i, h in enumerate(head)}
    out, seen = [], set()
    for r in rows[hi + 1:]:
        no = r[col["发票号码"]]
        if no is None or not str(no).strip():
            continue
        no = str(no).strip()
        if dedupe and no in seen:
            continue
        seen.add(no)
        out.append({"no": no, "date": r[col["开票日期"]], "buyer": str(r[col["购买方名称"]]).strip(),
                    "total": cents(r[col["价税合计"]]), "status": str(r[col["发票状态"]] or "").strip(),
                    "note": str(r[col["备注"]] or "")})
    return out


def read_mapping(workdir: Path) -> dict:
    m = {}
    for ln in (workdir / "客户付款方对照.txt").read_text(encoding="utf-8").splitlines():
        parts = [x.strip() for x in ln.split("\t")]
        if len(parts) >= 2 and parts[0] and parts[1] and parts[0] != "付款户名":
            m[parts[0]] = parts[1]
    return m


def solve_impl(workdir: Path, seed: int, amount_only=False, no_fee=False, keep_dup_inv=False, keep_dup_bank=False,
               no_refund=False, no_mapping=False, ignore_red=False, partial=False) -> None:
    invs = read_invoices(workdir, dedupe=not keep_dup_inv)
    bank, me = read_bank(workdir, dedupe=not keep_dup_bank)
    mapping = {} if no_mapping else read_mapping(workdir)

    # ---- receivables
    due = []           # [key, no, buyer, cents, date]
    by_no = {}
    for i, iv in enumerate(invs):
        if "作废" in iv["status"] or iv["total"] < 0:
            continue
        e = [i, iv["no"], iv["buyer"], iv["total"], iv["date"]]
        due.append(e)
        by_no.setdefault(iv["no"], e)
    if not ignore_red:
        for iv in invs:
            if iv["total"] < 0 and "作废" not in iv["status"]:
                m = re.search(r"\d{20}", iv["note"])
                if m and m.group(0) in by_no:
                    for e in due:
                        if e[1] == m.group(0):
                            e[3] += iv["total"]
        due = [e for e in due if e[3] != 0]
    buyers = {e[2] for e in due}

    # ---- receipts
    recs = {}
    order = []
    for x in bank:
        if x["credit"] <= 0:
            continue
        if x["summary"] in ("结息",) or "结息" in x["summary"] or "利息" in x["summary"] or x["party"] == me:
            continue
        fee = 0
        m = re.search(r"(?:手续费|扣费)\D{0,6}?([\d,]+\.\d{2})", x["summary"])
        if m and not no_fee:
            fee = cents(m.group(1))
        key = (x["serial"], len(order))
        recs[key] = dict(x, net=x["credit"], fee=fee)
        order.append(key)
    if not no_refund:
        for x in bank:
            if x["debit"] > 0 and "退" in x["summary"]:
                for k in order:
                    if k[0] and k[0] in x["note"]:
                        recs[k]["net"] -= x["debit"]
                        break
    order = [k for k in order if recs[k]["net"] > 0]

    def cust_of(party):
        if party in mapping:
            return mapping[party]
        return party if party in buyers else None

    open_ = list(due)
    matched = set()

    def take(es):
        for e in es:
            open_.remove(e)

    if amount_only:
        for k in sorted(order, key=lambda k: (recs[k]["date"], recs[k]["time"], k)):
            amt = recs[k]["net"] + recs[k]["fee"]
            cand = sorted((e for e in open_ if e[3] == amt), key=lambda e: (e[4] or 0, e[0]))
            if cand:
                take(cand[:1])
                matched.add(k)
    else:
        tails = {}
        for e in due:
            tails.setdefault(e[1][-8:], e[1])
        left = []
        for k in sorted(order, key=lambda k: (recs[k]["date"], recs[k]["time"], k)):
            x = recs[k]
            c = cust_of(x["party"])
            amt = x["net"] + x["fee"]
            nos = []
            for t in re.findall(r"\d{8,20}", x["note"]):
                no = t if len(t) == 20 else tails.get(t[-8:]) if len(t) == 8 else None
                if no:
                    nos.append(no)
            if nos and c is not None:
                es = [next((e for e in open_ if e[1] == no and e[2] == c), None) for no in nos]
                if all(es) and sum(e[3] for e in es) == amt:
                    take(es)
                    matched.add(k)
                    continue
            left.append(k)
        left2 = []
        for k in left:
            x = recs[k]
            c = cust_of(x["party"])
            if c is None:
                left2.append(k)
                continue
            amt = x["net"] + x["fee"]
            mine = [e for e in open_ if e[2] == c]
            hit = None
            for n in range(1, len(mine) + 1):
                for combo in itertools.combinations(mine, n):
                    if sum(e[3] for e in combo) == amt:
                        hit = combo
                        break
                if hit:
                    break
            if hit:
                take(hit)
                matched.add(k)
            else:
                left2.append(k)
        groups = {}
        for k in left2:
            c = cust_of(recs[k]["party"])
            if c is not None:
                groups.setdefault(c, []).append(k)
        for c, ks in groups.items():
            done = False
            for n in range(len(ks), 1, -1):
                for combo in itertools.combinations(ks, n):
                    tot = sum(recs[k]["net"] + recs[k]["fee"] for k in combo)
                    e = next((e for e in open_ if e[2] == c and e[3] == tot), None)
                    if e:
                        take([e])
                        matched.update(combo)
                        done = True
                        break
                if done:
                    break
        if partial:
            # wrong: knock unmatched receipts off the customer's open invoices
            for k in left2:
                if k in matched:
                    continue
                c = cust_of(recs[k]["party"])
                e = next((e for e in open_ if e[2] == c and e[3] > recs[k]["net"]), None)
                if e:
                    e[3] -= recs[k]["net"]
                    matched.add(k)

    unpaid = [(e[1], e[3]) for e in sorted(open_, key=lambda e: e[0])]
    nomatch = [(recs[k]["serial"], recs[k]["net"]) for k in order if k not in matched]
    rows1 = [["发票号码", "未收金额（元）"]] + [[C(no, text=True), C(c / 100, fmt="0.00")] for no, c in unpaid]
    rows2 = [["银行流水号", "金额（元）"]] + [[C(s, text=True), C(c / 100, fmt="0.00")] for s, c in nomatch]
    write_xlsx(workdir / "对账结果.xlsx", [Sheet("未收款发票", rows1), Sheet("无票收款", rows2)])


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
