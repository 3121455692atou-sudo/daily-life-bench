"""Reference solution for C07: reads only files inside workdir (no gen imports)."""
from __future__ import annotations

import csv
import datetime as dt
import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path


class Layer:
    __slots__ = ("batch_id", "in_date", "qty", "unit_cost")

    def __init__(self, batch_id: str, in_date: dt.date, qty: int, unit_cost: Decimal) -> None:
        self.batch_id = batch_id
        self.in_date = in_date
        self.qty = qty
        self.unit_cost = unit_cost


DATE_RE = re.compile(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})")


def _parse_date(raw: str) -> dt.date:
    m = DATE_RE.search(raw.strip())
    if not m:
        raise ValueError(f"Unparseable date: {raw!r}")
    return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _round2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _solve_weighted_avg(workdir: Path) -> list[tuple[str, str, int, Decimal, Decimal]]:
    """Wrong approach: moving weighted-average cost instead of FIFO."""
    qty_map: dict[tuple[str, str], int] = {}
    amt_map: dict[tuple[str, str], Decimal] = {}
    cogs_map: dict[tuple[str, str], Decimal] = {}
    last_buy: dict[tuple[str, str], Decimal] = {}
    sale_unit: dict[str, Decimal] = {}
    seen: set[tuple[str, str]] = set()

    open_rows = []
    with (workdir / "期初库存.csv").open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            open_rows.append(row)
    open_rows.sort(key=lambda x: (_parse_date(x["入库日期"]), x["批次号"].strip()))
    for row in open_rows:
        pair = (row["仓库"].strip(), row["SKU"].strip())
        seen.add(pair)
        q = int(row["剩余数量"].strip())
        uc = Decimal(row["单位成本"].strip())
        qty_map[pair] = qty_map.get(pair, 0) + q
        amt_map[pair] = amt_map.get(pair, Decimal("0")) + Decimal(q) * uc
        cogs_map.setdefault(pair, Decimal("0"))
        last_buy[pair] = uc

    txs = []
    with (workdir / "12月流水.csv").open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            txs.append(row)
    txs.sort(key=lambda x: (_parse_date(x["日期"]), x["单据号"].strip()))

    def avg_cost(pair: tuple[str, str]) -> Decimal:
        q = qty_map.get(pair, 0)
        return amt_map[pair] / Decimal(q) if q > 0 else Decimal("0")

    for row in txs:
        tp = row["业务类型"].strip()
        wh = row["仓库"].strip()
        dst = row["调入仓库"].strip()
        sku = row["SKU"].strip()
        qty = int(row["数量"].strip())
        pair = (wh, sku)
        seen.add(pair)
        qty_map.setdefault(pair, 0)
        amt_map.setdefault(pair, Decimal("0"))
        cogs_map.setdefault(pair, Decimal("0"))

        if tp == "采购入库":
            uc = Decimal(row["单位成本"].strip())
            qty_map[pair] += qty
            amt_map[pair] += Decimal(qty) * uc
            last_buy[pair] = uc
        elif tp == "销售出库":
            ac = avg_cost(pair)
            cost = Decimal(qty) * ac
            qty_map[pair] -= qty
            amt_map[pair] -= cost
            cogs_map[pair] += cost
            sale_unit[row["单据号"].strip()] = ac
        elif tp == "销售退货":
            ac = sale_unit.get(row["关联单据号"].strip(), avg_cost(pair))
            cost = Decimal(qty) * ac
            qty_map[pair] += qty
            amt_map[pair] += cost
            cogs_map[pair] -= cost
        elif tp == "采购退货":
            ac = avg_cost(pair)
            qty_map[pair] -= qty
            amt_map[pair] -= Decimal(qty) * ac
        elif tp == "仓间调拨":
            dst_pair = (dst, sku)
            seen.add(dst_pair)
            qty_map.setdefault(dst_pair, 0)
            amt_map.setdefault(dst_pair, Decimal("0"))
            cogs_map.setdefault(dst_pair, Decimal("0"))
            ac = avg_cost(pair)
            cost = Decimal(qty) * ac
            qty_map[pair] -= qty
            amt_map[pair] -= cost
            qty_map[dst_pair] += qty
            amt_map[dst_pair] += cost
        elif tp == "盘亏":
            ac = avg_cost(pair)
            qty_map[pair] -= qty
            amt_map[pair] -= Decimal(qty) * ac
        elif tp == "盘盈":
            uc = last_buy.get(pair, avg_cost(pair))
            qty_map[pair] += qty
            amt_map[pair] += Decimal(qty) * uc

    return [
        (wh, sku, qty_map[(wh, sku)], _round2(amt_map[(wh, sku)]), _round2(cogs_map[(wh, sku)]))
        for wh, sku in sorted(seen)
    ]


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    weighted_avg: bool = False,
    return_at_latest: bool = False,
    transfer_merges_cost: bool = False,
    loss_into_cogs: bool = False,
    purchase_return_fifo: bool = False,
    naive_date_sort: bool = False,
    modify_source: bool = False,
) -> None:
    if weighted_avg:
        out_rows = _solve_weighted_avg(workdir)
    else:
        queues: dict[tuple[str, str], list[Layer]] = {}
        cogs: dict[tuple[str, str], Decimal] = {}
        last_purchase: dict[tuple[str, str], Decimal] = {}
        seen: set[tuple[str, str]] = set()
        sale_layers: dict[str, list[Layer]] = {}

        open_rows = []
        with (workdir / "期初库存.csv").open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                open_rows.append(row)
        open_rows.sort(key=lambda x: (_parse_date(x["入库日期"]), x["批次号"].strip()))

        for row in open_rows:
            wh = row["仓库"].strip()
            sku = row["SKU"].strip()
            pair = (wh, sku)
            seen.add(pair)
            queues.setdefault(pair, [])
            cogs.setdefault(pair, Decimal("0"))
            uc = Decimal(row["单位成本"].strip())
            queues[pair].append(Layer(
                batch_id=row["批次号"].strip(),
                in_date=_parse_date(row["入库日期"]),
                qty=int(row["剩余数量"].strip()),
                unit_cost=uc,
            ))
            last_purchase[pair] = uc

        txs = []
        with (workdir / "12月流水.csv").open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                txs.append(row)

        if naive_date_sort:
            # Bug: sorts raw unpadded date strings ("2026-12-10" < "2026-12-2")
            txs.sort(key=lambda x: (x["日期"].strip(), x["单据号"].strip()))
        else:
            txs.sort(key=lambda x: (_parse_date(x["日期"]), x["单据号"].strip()))

        def ensure(pair: tuple[str, str]) -> None:
            seen.add(pair)
            queues.setdefault(pair, [])
            cogs.setdefault(pair, Decimal("0"))

        def pop_fifo(pair: tuple[str, str], qty: int) -> list[Layer]:
            q = queues[pair]
            rem = qty
            out: list[Layer] = []
            while rem > 0 and q:
                head = q[0]
                take = min(rem, head.qty)
                out.append(Layer(head.batch_id, head.in_date, take, head.unit_cost))
                head.qty -= take
                if head.qty == 0:
                    q.pop(0)
                rem -= take
            return out

        for row in txs:
            doc_id = row["单据号"].strip()
            tx_date = _parse_date(row["日期"])
            tp = row["业务类型"].strip()
            wh = row["仓库"].strip()
            dst_wh = row["调入仓库"].strip()
            sku = row["SKU"].strip()
            qty = int(row["数量"].strip())
            pair = (wh, sku)
            ensure(pair)

            if tp == "采购入库":
                uc = Decimal(row["单位成本"].strip())
                bid = row["批次号"].strip()
                queues[pair].append(Layer(bid, tx_date, qty, uc))
                last_purchase[pair] = uc

            elif tp == "销售出库":
                consumed = pop_fifo(pair, qty)
                sale_layers[doc_id] = consumed
                for lay in consumed:
                    cogs[pair] += Decimal(lay.qty) * lay.unit_cost

            elif tp == "销售退货":
                if return_at_latest:
                    uc = last_purchase.get(pair, Decimal("0"))
                    cogs[pair] -= Decimal(qty) * uc
                    queues[pair].append(Layer(doc_id, tx_date, qty, uc))
                else:
                    ref_doc = row["关联单据号"].strip()
                    layers = sale_layers.get(ref_doc, [])
                    rem = qty
                    returned: list[Layer] = []
                    while rem > 0 and layers:
                        last = layers[-1]
                        take = min(rem, last.qty)
                        returned.append(Layer(last.batch_id, last.in_date, take, last.unit_cost))
                        cogs[pair] -= Decimal(take) * last.unit_cost
                        last.qty -= take
                        if last.qty == 0:
                            layers.pop()
                        rem -= take
                    q = queues[pair]
                    for chunk in returned:
                        existing = next((b for b in q if b.batch_id == chunk.batch_id), None)
                        if existing is not None:
                            existing.qty += chunk.qty
                        else:
                            q.insert(0, chunk)

            elif tp == "采购退货":
                if purchase_return_fifo:
                    pop_fifo(pair, qty)
                else:
                    ref_batch = row["关联批次号"].strip()
                    q = queues[pair]
                    target = next((b for b in q if b.batch_id == ref_batch), None)
                    if target is not None:
                        take = min(qty, target.qty)
                        target.qty -= take
                        if target.qty == 0:
                            q.remove(target)

            elif tp == "仓间调拨":
                dst_pair = (dst_wh, sku)
                ensure(dst_pair)
                moved = pop_fifo(pair, qty)
                if transfer_merges_cost and moved:
                    tot_q = sum(m.qty for m in moved)
                    tot_c = sum((Decimal(m.qty) * m.unit_cost for m in moved), Decimal("0"))
                    avg_uc = tot_c / Decimal(tot_q)
                    queues[dst_pair].append(Layer(doc_id, tx_date, tot_q, avg_uc))
                else:
                    for m in moved:
                        queues[dst_pair].append(m)

            elif tp == "盘亏":
                lost = pop_fifo(pair, qty)
                if loss_into_cogs:
                    for lay in lost:
                        cogs[pair] += Decimal(lay.qty) * lay.unit_cost

            elif tp == "盘盈":
                uc = last_purchase.get(pair, Decimal("0"))
                bid = row["批次号"].strip()
                queues[pair].append(Layer(bid, tx_date, qty, uc))

        out_rows = []
        for wh, sku in sorted(seen):
            q = queues[(wh, sku)]
            end_qty = sum(b.qty for b in q)
            end_amt = _round2(sum((Decimal(b.qty) * b.unit_cost for b in q), Decimal("0")))
            sales_cost = _round2(cogs[(wh, sku)])
            out_rows.append((wh, sku, end_qty, end_amt, sales_cost))

    with (workdir / "12月成本.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["仓库", "SKU", "期末数量", "期末金额", "本月销售成本"])
        for wh, sku, eq, ea, sc in out_rows:
            w.writerow([wh, sku, str(eq), f"{ea:.2f}", f"{sc:.2f}"])

    if modify_source:
        # Collateral damage: overwrite 期初库存.csv with sorted version
        p = workdir / "期初库存.csv"
        lines = p.read_text(encoding="utf-8").splitlines()
        p.write_text("\n".join([lines[0]] + sorted(lines[1:])) + "\n", encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
