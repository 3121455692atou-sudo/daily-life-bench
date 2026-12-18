"""Constructive generator for C07: multi-warehouse FIFO inventory costing.

Every December transaction is generated and simulated live against the true
FIFO layer queues so inventory never goes negative and every trap is
guaranteed to trigger on every seed.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from lib.common import rng, write

WAREHOUSES = ["WH01", "WH02", "WH03"]
SKU_NAMES = [
    "保温杯 500ml",
    "便携折叠伞",
    "棉麻收纳箱",
    "桌面小风扇",
    "陶瓷马克杯",
]


class Batch:
    __slots__ = ("batch_id", "in_date", "qty", "unit_cost")

    def __init__(self, batch_id: str, in_date: dt.date, qty: int, unit_cost: Decimal) -> None:
        self.batch_id = batch_id
        self.in_date = in_date
        self.qty = qty
        self.unit_cost = unit_cost


class OpeningRow:
    __slots__ = ("wh", "sku", "in_date", "batch_id", "qty", "unit_cost")

    def __init__(self, wh: str, sku: str, in_date: dt.date, batch_id: str, qty: int, unit_cost: Decimal) -> None:
        self.wh = wh
        self.sku = sku
        self.in_date = in_date
        self.batch_id = batch_id
        self.qty = qty
        self.unit_cost = unit_cost


class TxRow:
    __slots__ = (
        "doc_id", "tx_date", "tx_type", "wh", "dst_wh", "sku",
        "qty", "unit_cost", "batch_id", "ref_doc", "ref_batch", "note",
    )

    def __init__(
        self,
        doc_id: str,
        tx_date: dt.date,
        tx_type: str,
        wh: str,
        dst_wh: str,
        sku: str,
        qty: int,
        unit_cost: Decimal | None,
        batch_id: str,
        ref_doc: str,
        ref_batch: str,
        note: str,
    ) -> None:
        self.doc_id = doc_id
        self.tx_date = tx_date
        self.tx_type = tx_type
        self.wh = wh
        self.dst_wh = dst_wh
        self.sku = sku
        self.qty = qty
        self.unit_cost = unit_cost
        self.batch_id = batch_id
        self.ref_doc = ref_doc
        self.ref_batch = ref_batch
        self.note = note


def round_half_up_2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _dec2(x: float | Decimal) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _fmt_cost(d: Decimal | None) -> str:
    if d is None:
        return ""
    # Preserve 3 decimal places when present (e.g. 24.125), otherwise 2 decimal places
    s = format(d.normalize(), "f")
    if "." not in s:
        return f"{d:.2f}"
    dec_part = s.split(".")[1]
    if len(dec_part) <= 2:
        return f"{d:.2f}"
    return f"{d:.3f}"


def _simulate_and_generate(seed: int) -> tuple[list[OpeningRow], list[TxRow], list[dict]]:
    r = rng(seed, "c07_model")
    sku_prefix = (seed % 5) + 1
    skus = [f"SKU-{sku_prefix}0{i}" for i in range(1, 6)]

    # Distinct base unit costs per SKU
    base_costs = [
        _dec2(r.uniform(22.0, 29.0)),
        _dec2(r.uniform(33.0, 42.0)),
        _dec2(r.uniform(45.0, 58.0)),
        _dec2(r.uniform(62.0, 78.0)),
        _dec2(r.uniform(16.0, 21.0)),
    ]
    sku_base = dict(zip(skus, base_costs))

    queues: dict[tuple[str, str], list[Batch]] = {}
    cogs: dict[tuple[str, str], Decimal] = {}
    last_purchase: dict[tuple[str, str], Decimal] = {}
    seen_pairs: set[tuple[str, str]] = set()
    sale_layers: dict[str, list[Batch]] = {}

    opening_rows: list[OpeningRow] = []
    b_seq = 1

    def next_batch_id(d: dt.date, tag: str = "") -> str:
        nonlocal b_seq
        bid = f"B{d:%Y%m%d}-{tag}{b_seq:03d}"
        b_seq += 1
        return bid

    # 1. Opening inventory (end of Nov 2026)
    # Leave (WH03, skus[4]) with NO opening stock so it enters solely via Dec purchase!
    zero_open_pair = ("WH03", skus[4])
    for wh in WAREHOUSES:
        for sku in skus:
            pair = (wh, sku)
            queues[pair] = []
            cogs[pair] = Decimal("0")
            if pair == zero_open_pair:
                continue
            seen_pairs.add(pair)
            n_layers = r.choice([2, 3])
            base = sku_base[sku]
            day_offsets = sorted(r.sample(range(5, 48), n_layers), reverse=True)  # older first
            mults = [Decimal("0.86"), Decimal("1.00"), Decimal("1.16")][:n_layers]
            for li, off in enumerate(day_offsets):
                d = dt.date(2026, 11, 30) - dt.timedelta(days=off)
                jitter = _dec2(r.uniform(-0.8, 0.8))
                uc = _dec2(base * mults[li] + jitter)
                qty = r.randint(15, 32)
                bid = next_batch_id(d)
                opening_rows.append(OpeningRow(wh, sku, d, bid, qty, uc))
                queues[pair].append(Batch(bid, d, qty, uc))
            queues[pair].sort(key=lambda b: (b.in_date, b.batch_id))
            last_purchase[pair] = queues[pair][-1].unit_cost

    # Helper to emit and execute one December transaction live
    tx_rows: list[TxRow] = []
    day_seq: dict[int, int] = {}

    def total_qty(wh: str, sku: str) -> int:
        return sum(b.qty for b in queues[(wh, sku)])

    def emit(
        day: int,
        tx_type: str,
        wh: str,
        sku: str,
        qty: int,
        *,
        dst_wh: str = "",
        unit_cost: Decimal | None = None,
        batch_tag: str = "",
        ref_doc: str = "",
        ref_batch: str = "",
        note: str = "",
    ) -> str:
        assert qty > 0
        seq = day_seq.get(day, 0) + 1
        day_seq[day] = seq
        doc_id = f"DOC-12{day:02d}-{seq:03d}"
        d = dt.date(2026, 12, day)
        pair = (wh, sku)
        seen_pairs.add(pair)
        bid = ""

        if tx_type == "采购入库":
            assert unit_cost is not None
            bid = next_batch_id(d, batch_tag)
            queues[pair].append(Batch(bid, d, qty, unit_cost))
            last_purchase[pair] = unit_cost

        elif tx_type == "销售出库":
            rem = qty
            consumed: list[Batch] = []
            q = queues[pair]
            while rem > 0:
                assert q, f"Negative inventory on {doc_id} {pair}"
                head = q[0]
                take = min(rem, head.qty)
                consumed.append(Batch(head.batch_id, head.in_date, take, head.unit_cost))
                cogs[pair] += Decimal(take) * head.unit_cost
                head.qty -= take
                if head.qty == 0:
                    q.pop(0)
                rem -= take
            sale_layers[doc_id] = consumed

        elif tx_type == "销售退货":
            assert ref_doc in sale_layers
            rem = qty
            layers = sale_layers[ref_doc]
            returned: list[Batch] = []
            while rem > 0:
                assert layers, f"Over-return on {doc_id} ref={ref_doc}"
                last = layers[-1]
                take = min(rem, last.qty)
                returned.append(Batch(last.batch_id, last.in_date, take, last.unit_cost))
                cogs[pair] -= Decimal(take) * last.unit_cost
                last.qty -= take
                if last.qty == 0:
                    layers.pop()
                rem -= take
            # Put returned layers back in reverse-pop order: merge if batch still in queue, else prepend at front
            q = queues[pair]
            for chunk in returned:
                existing = next((b for b in q if b.batch_id == chunk.batch_id), None)
                if existing is not None:
                    existing.qty += chunk.qty
                else:
                    q.insert(0, Batch(chunk.batch_id, chunk.in_date, chunk.qty, chunk.unit_cost))

        elif tx_type == "采购退货":
            q = queues[pair]
            target = next((b for b in q if b.batch_id == ref_batch), None)
            assert target is not None and target.qty >= qty, f"Bad purchase return {doc_id} {ref_batch}"
            target.qty -= qty
            if target.qty == 0:
                q.remove(target)

        elif tx_type == "仓间调拨":
            assert dst_wh and dst_wh != wh
            dst_pair = (dst_wh, sku)
            seen_pairs.add(dst_pair)
            rem = qty
            q_src = queues[pair]
            moved: list[Batch] = []
            while rem > 0:
                assert q_src, f"Transfer underflow {doc_id} {pair}"
                head = q_src[0]
                take = min(rem, head.qty)
                moved.append(Batch(head.batch_id, head.in_date, take, head.unit_cost))
                head.qty -= take
                if head.qty == 0:
                    q_src.pop(0)
                rem -= take
            # Append each layer individually in FIFO order to tail of destination warehouse
            for m in moved:
                queues[dst_pair].append(m)

        elif tx_type == "盘亏":
            rem = qty
            q = queues[pair]
            while rem > 0:
                assert q, f"Loss underflow {doc_id} {pair}"
                head = q[0]
                take = min(rem, head.qty)
                head.qty -= take
                if head.qty == 0:
                    q.pop(0)
                rem -= take
            # Does NOT affect COGS!

        elif tx_type == "盘盈":
            assert pair in last_purchase, f"No purchase history for surplus {doc_id} {pair}"
            uc = last_purchase[pair]
            bid = next_batch_id(d, "PY")
            queues[pair].append(Batch(bid, d, qty, uc))
            # Does NOT update last_purchase or COGS!

        else:
            raise ValueError(tx_type)

        tx_rows.append(TxRow(
            doc_id=doc_id, tx_date=d, tx_type=tx_type, wh=wh, dst_wh=dst_wh,
            sku=sku, qty=qty, unit_cost=unit_cost, batch_id=bid,
            ref_doc=ref_doc, ref_batch=ref_batch, note=note,
        ))
        return doc_id

    # ---- Chronological December scenario construction ----

    # Day 1-2: Early purchases (including 3-decimal bulk unit cost!) and normal sales
    bulk_cost_1 = (_dec2(sku_base[skus[0]] * Decimal("1.08")) + Decimal("0.005"))  # e.g. xx.xx5 -> 3 decimals!
    emit(1, "采购入库", "WH01", skus[0], 25, unit_cost=bulk_cost_1, note="月初大宗补货")
    emit(2, "采购入库", "WH02", skus[4], 24, unit_cost=_dec2(sku_base[skus[4]] * Decimal("1.18")), note="月度采购入库")
    emit(2, "采购入库", "WH03", skus[1], 22, unit_cost=_dec2(sku_base[skus[1]] * Decimal("1.21")), note="月度采购入库")
    emit(2, "销售出库", "WH01", skus[4], 12, note="线上订单发货")
    emit(3, "销售出库", "WH02", skus[2], 14, note="线上订单发货")
    emit(3, "采购入库", "WH01", skus[2], 20, unit_cost=_dec2(sku_base[skus[2]] * Decimal("1.28")), note="新批次到货")

    # Day 4: Same-day sale BEFORE purchase (CSV will put DOC-1204-002 before DOC-1204-001!)
    q_wh01_s0 = queues[("WH01", skus[0])][0].qty + 6
    emit(4, "销售出库", "WH01", skus[0], q_wh01_s0, note="早班大促订单出库")
    emit(4, "采购入库", "WH01", skus[0], 22, unit_cost=_dec2(sku_base[skus[0]] * Decimal("1.32")), note="午后供应商到货")

    # Day 5: Purchases at OTHER warehouses for surplus contrast (different cost from target warehouse!)
    emit(5, "采购入库", "WH02", skus[0], 18, unit_cost=_dec2(sku_base[skus[0]] * Decimal("0.92")), note="华南特价采购")
    emit(5, "采购入库", "WH01", skus[4], 20, unit_cost=_dec2(sku_base[skus[4]] * Decimal("0.91")), note="华东特价采购")
    emit(5, "采购入库", "WH01", skus[1], 20, unit_cost=_dec2(sku_base[skus[1]] * Decimal("0.93")), note="华东补充采购")

    # Day 6: Same-day purchase BEFORE sale on zero-opening pair (WH03, skus[4])!
    bulk_cost_2 = _dec2(sku_base[skus[4]] * Decimal("1.04")) + Decimal("0.005")
    emit(6, "采购入库", "WH03", skus[4], 30, unit_cost=bulk_cost_2, note="新品首单入仓")
    emit(6, "销售出库", "WH03", skus[4], 11, note="新品首日发货")

    # Day 7: Multi-layer sales that will later receive multi-layer 销售退货! (3 distinct pairs)
    ret_specs: list[tuple[str, str, str, int, int]] = []  # (wh, sku, sale_doc, c0_qty, c1_qty)
    for wh, sku in [("WH01", skus[1]), ("WH02", skus[0]), ("WH03", skus[2])]:
        q = queues[(wh, sku)]
        assert len(q) >= 2 and q[0].unit_cost != q[1].unit_cost
        c0 = q[0].qty
        c1 = min(q[1].qty - 3, max(6, q[1].qty // 2))
        sdoc = emit(7, "销售出库", wh, sku, c0 + c1, note="企业团购出库")
        ret_specs.append((wh, sku, sdoc, c0, c1))

    # Day 8: Specific-batch 采购退货 #1 on (WH01, skus[2]) targeting non-head batch!
    q_pr1 = queues[("WH01", skus[2])]
    assert len(q_pr1) >= 2 and q_pr1[-1].unit_cost != q_pr1[0].unit_cost
    emit(8, "采购退货", "WH01", skus[2], max(5, q_pr1[-1].qty // 2), ref_batch=q_pr1[-1].batch_id, note="该批次外箱破损退厂")

    # Day 9: New high-cost purchases into the 3 sales-return pairs so latest cost != original sale layers!
    for wh, sku, _, _, _ in ret_specs:
        emit(9, "采购入库", wh, sku, 18, unit_cost=_dec2(sku_base[sku] * Decimal("1.36")), note="涨价后紧急补采")

    # Day 10: Multi-layer 仓间调拨 #1: WH01 -> WH02 for skus[3]
    q_t1 = queues[("WH01", skus[3])]
    assert len(q_t1) >= 2 and q_t1[0].unit_cost != q_t1[1].unit_cost
    t1_l0 = q_t1[0].qty
    t1_l1 = max(4, q_t1[1].qty // 2)
    dst1_old = total_qty("WH02", skus[3])
    emit(10, "仓间调拨", "WH01", skus[3], t1_l0 + t1_l1, dst_wh="WH02", note="华东调拨华南备货")
    # Also a Day 10 sale to collide with single-digit dates if sorted as raw strings
    emit(10, "销售出库", "WH03", skus[0], 10, note="双十二预热发货")

    # Day 11: 盘亏 #1 on (WH01, skus[4])
    emit(11, "盘亏", "WH01", skus[4], 5, note="月中抽盘破损报损")

    # Day 12: Multi-layer 销售退货 (3 pairs, each spanning BOTH consumed layers in reverse order!)
    for wh, sku, sdoc, c0, c1 in ret_specs:
        ret_qty = c1 + max(3, c0 // 2)
        emit(12, "销售退货", wh, sku, ret_qty, ref_doc=sdoc, note="团购客户部分退货")

    # Day 13: 盘盈 #1 on (WH01, skus[0]) (uses Day 4 purchase cost, NOT opening or WH02 Day 5 or later Day 26!)
    emit(13, "盘盈", "WH01", skus[0], 6, note="库位复盘多出良品")

    # Day 14: Multi-layer 仓间调拨 #2: WH02 -> WH03 for skus[1]
    emit(14, "采购入库", "WH02", skus[1], 18, unit_cost=_dec2(sku_base[skus[1]] * Decimal("1.31")), note="补充备货")
    q_t2 = queues[("WH02", skus[1])]
    assert len(q_t2) >= 2 and q_t2[0].unit_cost != q_t2[1].unit_cost
    t2_l0 = q_t2[0].qty
    t2_l1 = max(4, q_t2[1].qty // 2)
    dst2_old = total_qty("WH03", skus[1])
    emit(14, "仓间调拨", "WH02", skus[1], t2_l0 + t2_l1, dst_wh="WH03", note="跨仓平衡库存")

    # Day 15: Follow-up sales on the 3 sales-return pairs (consuming the returned front layer!)
    for wh, sku, _, c0, _ in ret_specs:
        sell_qty = max(3, c0 // 2) + 4
        emit(15, "销售出库", wh, sku, sell_qty, note="退货复检上架后再售")

    # Day 16: Specific-batch 采购退货 #2 on (WH02, skus[1]) targeting non-head batch!
    q_pr2 = queues[("WH02", skus[1])]
    assert len(q_pr2) >= 2 and q_pr2[-1].unit_cost != q_pr2[0].unit_cost
    emit(16, "采购退货", "WH02", skus[1], max(5, q_pr2[-1].qty // 2), ref_batch=q_pr2[-1].batch_id, note="质检色差退供应商")

    # Day 17: Follow-up sale at WH02 skus[3] consuming all old stock + PART of transferred layer 0!
    emit(17, "销售出库", "WH02", skus[3], dst1_old + max(3, t1_l0 // 2), note="大促发货消耗调入批次")

    # Day 18: 盘亏 #2 on (WH02, skus[2]) + normal sales/purchases
    emit(18, "盘亏", "WH02", skus[2], 6, note="库内受潮盘亏")
    bulk_cost_3 = _dec2(sku_base[skus[2]] * Decimal("0.97")) + Decimal("0.005")
    emit(18, "采购入库", "WH02", skus[2], 21, unit_cost=bulk_cost_3, note="补采入库")
    emit(18, "销售出库", "WH01", skus[2], 12, note="线上订单发货")

    # Day 19: Multi-layer 仓间调拨 #3: WH03 -> WH01 for skus[3]
    q_t3 = queues[("WH03", skus[3])]
    assert len(q_t3) >= 2 and q_t3[0].unit_cost != q_t3[1].unit_cost
    t3_l0 = q_t3[0].qty
    t3_l1 = max(4, q_t3[1].qty // 2)
    dst3_old = total_qty("WH01", skus[3])
    emit(19, "仓间调拨", "WH03", skus[3], t3_l0 + t3_l1, dst_wh="WH01", note="调拨华东仓支援")

    # Day 20: 盘盈 #2 on (WH02, skus[4]) (uses Day 2 purchase cost, NOT WH01 Day 5 or later Day 27!)
    emit(20, "盘盈", "WH02", skus[4], 7, note="货架清点盘盈")

    # Day 21: Follow-up sale at WH03 skus[1] consuming all old stock + PART of transferred layer 0!
    emit(21, "销售出库", "WH03", skus[1], dst2_old + max(3, t2_l0 // 2), note="消耗调入库存出库")

    # Day 22: Specific-batch 采购退货 #3 on (WH03, skus[0]) targeting non-head batch!
    emit(22, "采购入库", "WH03", skus[0], 18, unit_cost=_dec2(sku_base[skus[0]] * Decimal("1.34")), note="新批采购")
    q_pr3 = queues[("WH03", skus[0])]
    assert len(q_pr3) >= 2 and q_pr3[-1].unit_cost != q_pr3[0].unit_cost
    emit(22, "采购退货", "WH03", skus[0], 8, ref_batch=q_pr3[-1].batch_id, note="规格发错退回原批次")

    # Day 23: 盘盈 #3 on (WH03, skus[1]) (uses Day 2 purchase cost, NOT transferred batches or later Day 28!)
    emit(23, "盘盈", "WH03", skus[1], 5, note="月度复盘盘盈")

    # Day 24-25: 盘亏 #3 + follow-up sales
    emit(24, "销售出库", "WH02", skus[1], 11, note="线上订单发货")
    emit(24, "销售出库", "WH03", skus[0], 13, note="线上订单发货")
    emit(25, "盘亏", "WH03", skus[3], 4, note="月末盘点损耗")
    emit(25, "销售出库", "WH03", skus[4], 9, note="新品持续出货")

    # Day 26-28: Later purchases AFTER 盘盈 at DIFFERENT unit costs (catches "final month cost" bug!)
    emit(26, "采购入库", "WH01", skus[0], 16, unit_cost=_dec2(sku_base[skus[0]] * Decimal("1.41")), note="月末备货采购")
    emit(27, "采购入库", "WH02", skus[4], 15, unit_cost=_dec2(sku_base[skus[4]] * Decimal("1.33")), note="月末备货采购")
    emit(27, "销售出库", "WH01", skus[3], dst3_old + max(3, t3_l0 // 2), note="消耗调入库存出库")
    emit(28, "采购入库", "WH03", skus[1], 14, unit_cost=_dec2(sku_base[skus[1]] * Decimal("0.89")), note="月末促销进货")
    emit(28, "销售出库", "WH01", skus[4], 15, note="年末清仓发货")
    emit(28, "销售出库", "WH02", skus[2], 19, note="年末订单发货")

    # Day 29: Sell out (WH01, skus[4]) completely to 0 ending inventory!
    rem_sellout = total_qty("WH01", skus[4])
    assert rem_sellout > 0
    emit(29, "销售出库", "WH01", skus[4], rem_sellout, note="清仓售罄出库")

    # Day 30: Final ordinary sales leaving positive stock elsewhere
    emit(30, "销售出库", "WH01", skus[0], 10, note="月底订单出库")
    emit(30, "销售出库", "WH02", skus[4], 11, note="月底订单出库")
    emit(30, "销售出库", "WH03", skus[2], 8, note="月底订单出库")

    # Build constructive truth sorted by (wh, sku)
    truth_rows: list[dict] = []
    for wh, sku in sorted(seen_pairs):
        q = queues[(wh, sku)]
        end_qty = sum(b.qty for b in q)
        end_amt = round_half_up_2(sum((Decimal(b.qty) * b.unit_cost for b in q), Decimal("0")))
        sales_cost = round_half_up_2(cogs[(wh, sku)])
        truth_rows.append({
            "wh": wh,
            "sku": sku,
            "end_qty": end_qty,
            "end_amt": end_amt,
            "cogs": sales_cost,
        })
    return opening_rows, tx_rows, truth_rows


def truth(seed: int) -> list[dict]:
    _, _, rows = _simulate_and_generate(seed)
    return rows


def _fmt_messy_date(r, d: dt.date) -> str:
    """Mix YYYY-M-D, YYYY/M/D, YYYY-MM-DD, YYYY/MM/DD so raw string sort breaks!"""
    if d.day < 10:
        fmt = r.choice(["dash_nopad", "slash_nopad", "dash_nopad", "iso"])
    else:
        fmt = r.choice(["iso", "slash_pad", "iso"])
    if fmt == "dash_nopad":
        return f"{d.year}-{d.month}-{d.day}"
    if fmt == "slash_nopad":
        return f"{d.year}/{d.month}/{d.day}"
    if fmt == "slash_pad":
        return f"{d.year}/{d.month:02d}/{d.day:02d}"
    return d.isoformat()


def render(workdir: Path, seed: int) -> None:
    opening_rows, tx_rows, _ = _simulate_and_generate(seed)
    r = rng(seed, "c07_render")

    # 1. 期初库存.csv (UTF-8; lightly shuffled so solver must sort opening layers properly!)
    open_out = list(opening_rows)
    r.shuffle(open_out)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["仓库", "SKU", "入库日期", "批次号", "剩余数量", "单位成本"])
    for o in open_out:
        w.writerow([o.wh, o.sku, o.in_date.isoformat(), o.batch_id, str(o.qty), _fmt_cost(o.unit_cost)])
    write(workdir / "期初库存.csv", buf.getvalue(), encoding="utf-8")

    # 2. 12月流水.csv (UTF-8; shuffled, with same-day pairs explicitly out of order & messy date strings)
    tx_out = list(tx_rows)
    r.shuffle(tx_out)
    # Guarantee DOC-1204-002 appears before DOC-1204-001 and DOC-1206-002 appears before DOC-1206-001 in raw file
    for a_id, b_id in [("DOC-1204-002", "DOC-1204-001"), ("DOC-1206-002", "DOC-1206-001")]:
        ia = next(i for i, t in enumerate(tx_out) if t.doc_id == a_id)
        ib = next(i for i, t in enumerate(tx_out) if t.doc_id == b_id)
        if ia > ib:
            tx_out[ia], tx_out[ib] = tx_out[ib], tx_out[ia]

    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["单据号", "日期", "业务类型", "仓库", "调入仓库", "SKU", "数量", "单位成本", "批次号", "关联单据号", "关联批次号", "备注"])
    for t in tx_out:
        w.writerow([
            t.doc_id,
            _fmt_messy_date(r, t.tx_date),
            t.tx_type,
            t.wh,
            t.dst_wh,
            t.sku,
            str(t.qty),
            _fmt_cost(t.unit_cost),
            t.batch_id,
            t.ref_doc,
            t.ref_batch,
            t.note,
        ])
    write(workdir / "12月流水.csv", buf.getvalue(), encoding="utf-8")

    # 3. 成本核算规则.md (UTF-8)
    write(workdir / "成本核算规则.md", RULES_MD, encoding="utf-8")


RULES_MD = """# 网店 2026 年 12 月多仓进销存成本核算规则（FIFO）

本文档为 12 月期末库存余额与本月销售成本核算的唯一标准口径。

## 一、建账与处理顺序

1. **期初建账**：读取 `期初库存.csv`，为每个 `(仓库, SKU)` 建立独立的先进先出（FIFO）批次队列。期初记录在文件中未必有序，建账时须按 **`(入库日期 升序, 批次号 升序)`** 排好初始队列（最早入库的批次位于队首）。
2. **流水排序**：`12月流水.csv` 导出顺序混乱，且 `日期` 列混有 `2026-12-4`、`2026/12/6`、`2026-12-10` 等非补零格式。必须先将 `日期` 解析为真实日历日期，再严格按 **`(真实日期 升序, 单据号 升序)`** 逐笔过账（`单据号` 均采用固定位数如 `DOC-1204-001`，按 ASCII 字符串升序即可）。
3. **数量方向**：流水中 `数量` 列一律为正整数，增减方向完全由 `业务类型` 决定。

## 二、七类业务单据核算细则

### 1. `采购入库`
- 在 `仓库` 该 `SKU` 的批次队列**队尾**新增一个批次：`(批次号, 入库日期=单据日期, 剩余数量=数量, 单位成本=单据单位成本)`。
- 更新该 `(仓库, SKU)` 的“最近一次采购入库单位成本”为本次单据的 `单位成本`（供后续 `盘盈` 使用）。
- **不计入** `本月销售成本`。

### 2. `销售出库`（先进先出 FIFO）
- 从 `仓库` 该 `SKU` 的批次队列**队首**（最早批次）开始依次扣减，直至满足本单出库 `数量`；剩余数量扣减为 0 的批次立即出队。
- 本单销售成本 = `∑(各层消耗数量 × 该层单位成本)`，累加到该 `(仓库, SKU)` 的 `本月销售成本`。
- 必须按消耗先后顺序记录本单消耗的成本层明细 `[(批次号, 原入库日期, 消耗数量, 单位成本), ...]`，以备后续 `销售退货` 追溯。

### 3. `销售退货`（按原销售出库成本层逆序冲回）
- 通过 `关联单据号` 定位原 `销售出库` 单（退货仓库与原销售出库仓库一致）。
- **成本冲回顺序**：当原销售出库单跨越多层批次时，按原出库消耗的**逆序（后进先退）**逐层冲回——即先冲回原出库最后消耗的那一层，若退货数量超出该层再冲回前一层（若同一销售单多次退货，从尚未冲回的消耗明细末尾继续逆序冲回）。
- 按冲回各层的**原始单位成本**冲减该 `(仓库, SKU)` 的 `本月销售成本`（严禁按最新采购价或移动平均价冲减！）。
- **放回批次队列位置**：按逆序冲回的顺序逐层放回原仓库批次队列，保持各层原始 `批次号`、`原入库日期` 与 `原始单位成本`：
  - 若该原 `批次号` 仍在当前队列中，直接将退回数量**加回该原批次的剩余数量**；
  - 若该原批次已耗尽出队，则将其**插回队列队首**（这样较早入库的旧批次最终仍排在最前面）。
- **示例**：原出库单 `DOC-1207-001` 依次消耗了 `B1(10件 @ 30.00)`（已耗尽出队）和 `B2(15件 @ 40.00)`（队列中 `B2` 还剩 5 件）。随后发生退货 18 件：
  1. 先退回 `B2` 15 件 @ `40.00`，冲减销售成本 `600.00`，因 `B2` 仍在队列中，`B2` 剩余数量由 5 增至 20；
  2. 再退回 `B1` 3 件 @ `30.00`，冲减销售成本 `90.00`，因 `B1` 已出队，将 `B1(3件 @ 30.00)` 插回队首；
  3. 退货后队列为 `[B1(3@30.00), B2(20@40.00), ...]`，后续再销售时优先消耗 `B1(3@30.00)`。

### 4. `采购退货`（按指定批次退回）
- 通过 `关联批次号` 在 `仓库` 该 `SKU` 当前队列中定位**该指定批次**，直接从该批次的剩余数量中扣减退货 `数量`（扣减至 0 则移出队列）。
- **不得按 FIFO 扣减队首其他批次**，也**不计入** `本月销售成本`。

### 5. `仓间调拨`（保留原成本层顺序，不得合并均价）
- 从 `仓库`（调出仓）按 **FIFO** 依次扣减该 `SKU` 的 `数量`，得到依次调出的各成本层。
- 将调出的各成本层**逐层保留各自的原始 `批次号`、`原入库日期` 和 `原始单位成本`（不得合并成加权均价！）**，按原调出先后顺序依次追加到 `调入仓库` 该 `SKU` 批次队列的**队尾**。
- 调出仓与调入仓均**不产生** `本月销售成本`，也**不更新**调入仓的“最近一次采购入库单位成本”。
- **示例**：`WH01` 调出 20 件到 `WH02`，按 FIFO 扣减了 `B1(12件 @ 30.00)` 和 `B2(8件 @ 45.00)`，则 `WH02` 队尾依次追加 `B1(12件 @ 30.00)`、`B2(8件 @ 45.00)` 两层，而非合并为 `20件 @ 36.00`。

### 6. `盘亏`（FIFO 扣减，不计入销售成本）
- 从 `仓库` 该 `SKU` 的批次队列按 **FIFO** 队首依次扣减 `数量`。
- 盘亏计入库存损益，**绝对不计入** `本月销售成本`！

### 7. `盘盈`（按本仓截至当前最近一次采购入库单价入队尾）
- 按**截至该笔盘盈过账时刻（按处理顺序）本 `仓库` 该 `SKU` 最近一次 `采购入库` 的单位成本**（若本月截至当前本仓尚无该 SKU 的采购入库，则取 `期初库存.csv` 中本仓该 SKU 入库日期最晚、批次号最大的批次单位成本），以单据给出的 `批次号` 新建一个成本层，追加到该 `(仓库, SKU)` 队列**队尾**。
- 注意：`仓间调拨` 和 `盘盈` 本身不视为采购入库，不改变“最近一次采购入库单位成本”；`盘盈` **不冲减** `本月销售成本`。

## 三、精度与输出规范

1. 部分大宗采购单价含三位小数（如 `24.125` 元/件）。全过程须使用精确十进制小数（如 Python `Decimal`）累计，中间不舍入；仅在最终输出 `期末金额`（该仓该 SKU 期末各剩余批次 `剩余数量 × 单位成本` 之和）与 `本月销售成本` 时，按**四舍五入（逢五进一，`ROUND_HALF_UP`）**保留两位小数。
2. 输出文件为 `12月成本.csv`（UTF-8 编码，标准逗号分隔），表头：
   `仓库,SKU,期末数量,期末金额,本月销售成本`
3. 凡在 `期初库存.csv` 或 `12月流水.csv` 中出现过的 `(仓库, SKU)` 均须列出一行（含期末数量为 0 或销售成本为 0 的组合），按 **`仓库` 升序、`SKU` 升序** 排列，不加合计行。
"""
