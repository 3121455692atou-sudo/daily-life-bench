"""Reference solution for D06: solves independently from workdir files only (never imports gen)."""
from __future__ import annotations

import csv
import io
import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

CENT = Decimal("0.01")


def _round_cent(val: Decimal) -> Decimal:
    return val.quantize(CENT, rounding=ROUND_HALF_UP)


def _split_cents(total_cents: int, participants: list[str], weights: dict[str, int],
                 order_index: dict[str, int]) -> dict[str, int]:
    if total_cents == 0:
        return {p: 0 for p in participants}
    sign = 1 if total_cents > 0 else -1
    amt = abs(total_cents)
    total_w = sum(weights[p] for p in participants)
    floors: dict[str, int] = {}
    rems: dict[str, int] = {}
    for p in participants:
        num = amt * weights[p]
        floors[p] = num // total_w
        rems[p] = num % total_w
    leftover = amt - sum(floors.values())
    ranked = sorted(participants, key=lambda p: (-rems[p], order_index[p]))
    for i in range(leftover):
        floors[ranked[i]] += 1
    return {p: sign * floors[p] for p in participants}


def _parse_members(workdir: Path) -> list[str]:
    text = (workdir / "规则.txt").read_text(encoding="utf-8")
    sec1 = text.split("二、")[0]
    members = []
    for ln in sec1.splitlines():
        m = re.match(r"^\s*\d+\.\s*([^\s（(]+)\s*$", ln)
        if m:
            members.append(m.group(1).strip())
    assert len(members) == 6, f"expected 6 members, got {members}"
    return members


def _parse_fx_rates(workdir: Path, simple_avg: bool = False) -> dict[str, Decimal]:
    text = (workdir / "换汇记录.txt").read_text(encoding="utf-8")
    totals: dict[str, list[tuple[Decimal, Decimal, Decimal]]] = {}
    for ln in text.splitlines():
        if "|" not in ln:
            continue
        parts = [p.strip() for p in ln.split("|")]
        if len(parts) < 6 or parts[0] in ("姓名", "") or parts[0].startswith("-"):
            continue
        name = parts[0]
        jpy = Decimal(parts[3].replace(",", ""))
        cny = Decimal(parts[4].replace(",", ""))
        rate = Decimal(parts[5])
        totals.setdefault(name, []).append((jpy, cny, rate))
    rates: dict[str, Decimal] = {}
    for name, recs in totals.items():
        if simple_avg and len(recs) > 1:
            rates[name] = sum(x[2] for x in recs) / Decimal(len(recs))
        else:
            sum_jpy = sum(x[0] for x in recs)
            sum_cny = sum(x[1] for x in recs)
            rates[name] = sum_cny / sum_jpy
    return rates


def _parse_hotel_nights(workdir: Path, members: list[str]) -> dict[str, int]:
    text = (workdir / "出行群摘录.txt").read_text(encoding="utf-8")
    nights: dict[str, int] = {}
    # Find the final confirmation block containing "最终确认的入住晚数"
    idx = text.find("最终确认的入住晚数")
    block = text[idx:] if idx != -1 else text
    for ln in block.splitlines():
        s = ln.strip()
        if not s.startswith("-"):
            continue
        m = re.search(r"住\s*(\d+)\s*晚", s)
        if not m:
            continue
        n_val = int(m.group(1))
        lhs = s.lstrip("- ").split("：")[0].split(":")[0]
        for name in members:
            if name in lhs:
                nights[name] = n_val
    assert len(nights) == len(members), f"parsed hotel nights incomplete: {nights}"
    return nights


def _parse_card_bills(workdir: Path) -> dict[str, list[dict]]:
    bills: dict[str, list[dict]] = {}
    bill_dir = workdir / "信用卡账单"
    for p in sorted(bill_dir.glob("*.csv")):
        holder = p.stem.replace("_账单", "").strip()
        rows = []
        with p.open("r", encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                rows.append({
                    "tx_date": r["交易日"].strip(),
                    "post_date": r["入账日"].strip(),
                    "merchant": r["商户名称"].strip(),
                    "orig_amt": int(r["原币金额"].strip()),
                    "cny_amt": Decimal(r["入账人民币"].strip()),
                    "status": r["交易状态"].strip(),
                    "remark": r["备注"].strip(),
                })
        bills[holder] = rows
    return bills


def _greedy_transfers(members: list[str], net_cents: dict[str, int]) -> list[tuple[str, str, int]]:
    debtors = [[m, -net_cents[m]] for m in members if net_cents[m] < 0]
    creditors = [[m, net_cents[m]] for m in members if net_cents[m] > 0]
    debtors.sort(key=lambda x: (-x[1], x[0]))
    creditors.sort(key=lambda x: (-x[1], x[0]))
    transfers: list[tuple[str, str, int]] = []
    i = j = 0
    while i < len(debtors) and j < len(creditors):
        d_name, d_amt = debtors[i]
        c_name, c_amt = creditors[j]
        pay = min(d_amt, c_amt)
        if pay > 0:
            transfers.append((d_name, c_name, pay))
        debtors[i][1] -= pay
        creditors[j][1] -= pay
        if debtors[i][1] == 0:
            i += 1
        if creditors[j][1] == 0:
            j += 1
    return transfers


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    card_uses_cash_fx: bool = False,
    equal_split_all: bool = False,
    ignore_refund: bool = False,
    include_personal_purchase: bool = False,
    include_preauth: bool = False,
    simple_avg_fx: bool = False,
    too_many_transfers: bool = False,
    tamper_original: bool = False,
) -> None:
    members = _parse_members(workdir)
    order_index = {m: i for i, m in enumerate(members)}
    cash_rates = _parse_fx_rates(workdir, simple_avg=simple_avg_fx)
    hotel_nights = _parse_hotel_nights(workdir, members)
    card_bills = _parse_card_bills(workdir)

    with (workdir / "记账.csv").open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))

    if tamper_original:
        # Realistic collateral damage: deleting the personal purchase row directly in 记账.csv
        kept = [r for r in rows if "个人代购" not in r["分摊说明"] and "不参与AA" not in r["分摊说明"]]
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(kept)
        (workdir / "记账.csv").write_text(buf.getvalue(), encoding="utf-8")

    # Map expense ID -> participants for refund lookup ("同E09")
    id_to_parts: dict[str, list[str]] = {}
    paid_cents = {m: 0 for m in members}
    owed_cents = {m: 0 for m in members}

    for r in rows:
        eid = r["编号"].strip()
        date = r["日期"].strip()
        cat = r["分类"].strip()
        note = r["分摊说明"].strip()
        part_raw = r["参与人"].strip()

        is_personal = ("不参与AA" in note) or ("个人自费" in cat) or ("自费" in part_raw)
        if is_personal and not include_personal_purchase:
            continue

        is_refund = ("退税" in cat) or ("退款" in cat) or Decimal(r["金额"].strip()) < 0
        if is_refund and ignore_refund:
            continue

        # Parse participants
        if equal_split_all:
            parts = list(members)
        elif part_raw == "全员":
            parts = list(members)
        elif part_raw.startswith("同"):
            ref_id = part_raw[1:].strip()
            parts = list(id_to_parts[ref_id])
        else:
            parts = [m for m in members if m in part_raw]
            if not parts:
                parts = list(members)
        id_to_parts[eid] = parts

        # Parse weights
        if (not equal_split_all) and ("人晚数" in note or "入住晚数" in note):
            weights = {p: hotel_nights[p] for p in parts}
        else:
            weights = {p: 1 for p in parts}

        currency = r["币种"].strip()
        method = r["支付方式"].strip()
        payer_raw = r["付款人"].strip()
        amt_raw = Decimal(r["金额"].strip())

        if currency == "CNY":
            c = int((_round_cent(amt_raw) * 100).to_integral_value())
            paid_cents[payer_raw] += c
            total_c = c
        elif method == "信用卡":
            holder = payer_raw
            if card_uses_cash_fx:
                cny_val = _round_cent(amt_raw * cash_rates[holder])
                c = int((cny_val * 100).to_integral_value())
            else:
                jpy_int = int(amt_raw)
                matches = [
                    b for b in card_bills[holder]
                    if b["tx_date"] == date
                    and b["orig_amt"] == jpy_int
                    and "撤销" not in b["status"]
                    and "冲正" not in b["status"]
                ]
                assert len(matches) == 1, f"expected unique card match for {eid}, got {matches}"
                c = int((matches[0]["cny_amt"] * 100).to_integral_value())
            paid_cents[holder] += c
            total_c = c
        else:
            # JPY cash (single or split co-pay)
            if "+" in payer_raw:
                total_c = 0
                for seg in payer_raw.split("+"):
                    p_name, p_jpy_s = seg.split(":")
                    p_name = p_name.strip()
                    p_jpy = Decimal(p_jpy_s.strip())
                    cny_part = _round_cent(p_jpy * cash_rates[p_name])
                    c = int((cny_part * 100).to_integral_value())
                    paid_cents[p_name] += c
                    total_c += c
            else:
                cny_val = _round_cent(amt_raw * cash_rates[payer_raw])
                c = int((cny_val * 100).to_integral_value())
                paid_cents[payer_raw] += c
                total_c = c

        shares = _split_cents(total_c, parts, weights, order_index)
        for p, s in shares.items():
            owed_cents[p] += s

    if include_preauth:
        # Mistake: also counting the reversed hotel deposit pre-auth from 信用卡账单/ as a shared expense
        for holder, entries in card_bills.items():
            for b in entries:
                if "撤销" in b["status"] or "DEPOSIT" in b["merchant"]:
                    c = int((b["cny_amt"] * 100).to_integral_value())
                    paid_cents[holder] += c
                    shares = _split_cents(c, members, {m: 1 for m in members}, order_index)
                    for p, s in shares.items():
                        owed_cents[p] += s

    net_cents = {m: paid_cents[m] - owed_cents[m] for m in members}

    # Write 结算.csv
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["姓名", "实付金额", "应付金额", "净额"])
    for m in members:
        p_val = Decimal(paid_cents[m]) / Decimal(100)
        o_val = Decimal(owed_cents[m]) / Decimal(100)
        n_val = Decimal(net_cents[m]) / Decimal(100)
        w.writerow([m, f"{p_val:.2f}", f"{o_val:.2f}", f"{n_val:.2f}"])
    (workdir / "结算.csv").write_text(buf.getvalue(), encoding="utf-8")

    # Write 转账方案.txt
    transfers = _greedy_transfers(members, net_cents)
    if too_many_transfers:
        # Split transfers so count exceeds 5 while still balancing to zero
        while len(transfers) <= 5:
            a, b, amt = transfers.pop(0)
            half = amt // 2
            transfers.append((a, b, half))
            transfers.append((a, b, amt - half))

    lines = [f"{a} -> {b}: {Decimal(amt) / Decimal(100):.2f}" for a, b, amt in transfers]
    (workdir / "转账方案.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
