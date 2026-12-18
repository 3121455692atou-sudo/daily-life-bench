"""C01 generator: three months of bank statements vs. the invoice list.

Everything is built from "stories" whose outcome is known when they are created
(constructive truth). `_verify` then re-runs the written rules on the structured
data and rejects the attempt if any match is ambiguous or differs from the story.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import itertools
import re
from dataclasses import dataclass, field
from pathlib import Path

from lib.common import rng, write
from lib.xlsx import C, Sheet, write_xlsx

OUR = "杭州栖木数据科技有限公司"
OUR_ACCT = "3301 0402 1188 0057 6"
OUR_ACCT2 = "3301 0402 1188 0091 2"
D0 = dt.date(2026, 9, 1)
D1 = dt.date(2026, 11, 30)
NOV_SPLIT = (dt.date(2026, 11, 20), dt.date(2026, 11, 16))   # file 1 ends 11-20, file 2 starts 11-16

# name, affiliates/branches that pay for it, legal-rep personal payer, a look-alike company that is NOT related
POOL = [
    ("苏州恒澜精密机械有限公司", ["恒澜精密机械（苏州）有限公司昆山分公司"], None, "苏州恒澜机电设备有限公司"),
    ("宁波汇舸物流有限公司", ["宁波汇舸供应链管理有限公司"], None, "宁波汇航物流有限公司"),
    ("上海澄屿信息技术有限公司", ["上海澄屿信息技术有限公司北京分公司"], None, "上海澄宇信息科技有限公司"),
    ("合肥稷禾农业科技有限公司", [], "钱稷安", "合肥稷禾生物科技有限公司"),
    ("南京启钧建设工程有限公司", ["启钧控股集团有限公司"], None, "南京启钧装饰工程有限公司"),
    ("温州朗程电子商务有限公司", [], "周立恒", "温州朗程网络科技有限公司"),
    ("嘉兴拓森纺织有限公司", [], None, "嘉兴拓森服饰有限公司"),
    ("无锡沐川环保科技有限公司", ["沐川环境集团有限公司"], None, "无锡沐川水处理设备有限公司"),
    ("绍兴禾谷食品有限公司", [], "沈禾生", "绍兴禾谷餐饮管理有限公司"),
    ("厦门蓝屿贸易有限公司", [], None, "厦门蓝屿进出口有限公司"),
    ("成都云栈网络科技有限公司", ["成都云栈网络科技有限公司重庆分公司"], None, "成都云栈数据服务有限公司"),
    ("武汉千帆教育咨询有限公司", [], None, "武汉千帆文化传播有限公司"),
    ("青岛海珀机电有限公司", [], None, "青岛海珀电气有限公司"),
    ("长沙麓谷智能装备有限公司", ["麓谷智能装备集团有限公司"], None, "长沙麓谷自动化有限公司"),
]
FOREIGN = [
    ("Bluecrest Trading Pte. Ltd.", "BLUECREST TRADING PTE LTD"),
    ("Northgate Components GmbH", "NORTHGATE COMPONENTS GMBH"),
]
STRANGERS = ["李建国", "王秀英", "赵德明", "孙丽娟", "陈志强"]
ITEMS = [("软件技术服务费", 6), ("数据标注服务费", 6), ("系统集成服务费", 6), ("运维服务费", 6),
         ("云资源代理服务", 6), ("工业数据采集终端", 13), ("边缘计算网关", 13)]
SUPPLIERS = ["深圳市瀚拓电子有限公司", "杭州云杉物业管理有限公司", "上海极栈云计算有限公司", "杭州青禾人力资源有限公司"]
BANKS = ["华岳银行苏州分行", "江南商业银行宁波分行", "华岳银行上海浦东支行", "东海农商银行", "中兴实业银行南京分行",
         "华岳银行温州分行", "江南商业银行嘉兴支行", "中兴实业银行无锡分行"]


@dataclass(eq=False)
class Cust:
    name: str
    taxid: str
    affs: list
    person: str | None
    decoy: str
    foreign: bool = False
    bank_name: str | None = None
    bank: str = ""
    acct: str = ""


@dataclass(eq=False)
class Inv:
    no: str
    date: dt.date
    cust: Cust
    cents: int
    item: str
    rate: int
    status: str = "正常"
    red_of: "Inv | None" = None
    note: str = ""
    dup: bool = False


@dataclass(eq=False)
class Row:
    when: dt.datetime
    summary: str
    party: str
    acct: str = ""
    bank: str = ""
    debit: int = 0
    credit: int = 0
    note: str = ""
    kind: str = "noise"          # receipt / refund / noise / interest / internal
    fee: int = 0
    cust: Cust | None = None     # intended customer of a receipt (None = not recognised)
    ref: "Row | None" = None     # refund -> original receipt
    serial: str = ""
    balance: int = 0


@dataclass
class Scenario:
    invs: list
    rows: list
    custs: list
    unpaid: dict                 # invoice no -> cents
    unmatched: dict              # serial -> cents
    red_paid: bool


def money(c: int) -> str:
    s = "-" if c < 0 else ""
    c = abs(c)
    return f"{s}{c // 100:,}.{c % 100:02d}"


# ---------------------------------------------------------------- scenario

def _scenario(seed: int, attempt: int) -> Scenario:
    r = rng(seed, f"c01-{attempt}")
    custs = []
    for name, affs, person, decoy in POOL:
        tid = f"91{r.randint(31, 44)}{r.randint(1000, 9999)}MA{''.join(r.choice('0123456789ABCDEFGHJKLMNPQRTUWXY') for _ in range(8))}"
        custs.append(Cust(name, tid, list(affs), person, decoy, bank=r.choice(BANKS),
                          acct=f"{r.randint(3200, 6299)} {r.randint(1000, 9999)} {r.randint(1000, 9999)} {r.randint(100, 999)}"))
    fcs = [Cust(n, "", [], None, "", True, b, "OVERSEAS REMITTANCE", "") for n, b in FOREIGN]
    r.shuffle(custs)

    invs: list[Inv] = []
    rows: list[Row] = []
    unpaid: list[Inv] = []
    unmatched: list[Row] = []
    tails: set[str] = set()

    def new_no() -> str:
        while True:
            tail = f"{r.randint(0, 99999999):08d}"
            if tail not in tails and not tail.startswith("2026"):
                tails.add(tail)
                return f"2633{r.choice('12')}000000{r.randint(0, 9)}{tail}"

    def rdate(a: dt.date, b: dt.date) -> dt.date:
        while True:
            d = a + dt.timedelta(days=r.randint(0, (b - a).days))
            if d.weekday() < 5:
                return d

    def amount(lo: int, hi: int, whole: float = 0.35) -> int:
        c = r.randint(lo * 100, hi * 100)
        if r.random() < whole:
            c = c // 10000 * 10000 or 10000
        return c

    def mk_inv(c: Cust, d: dt.date, cents: int, **kw) -> Inv:
        item, rate = ("出口技术服务", 0) if c.foreign else r.choice(ITEMS)
        iv = Inv(new_no(), d, c, cents, item, rate, **kw)
        invs.append(iv)
        return iv

    def at(d: dt.date) -> dt.datetime:
        return dt.datetime.combine(d, dt.time(r.randint(8, 17), r.randint(0, 59), r.randint(0, 59)))

    def receipt(d: dt.date, c: Cust | None, cents: int, party: str | None = None, note: str | None = None,
                summary: str | None = None, fee: int = 0) -> Row:
        pc = c
        if party is None:
            party = c.name
        bank, acct = (pc.bank, pc.acct) if pc and party == pc.name else (r.choice(BANKS), f"{r.randint(3200, 6299)} {r.randint(1000, 9999)} {r.randint(1000, 9999)} {r.randint(100, 999)}")
        if note is None:
            note = r.choice(["货款", "服务费", "付款", "技术服务费", "", "合同款", "支付服务费"])
            if r.random() < 0.15:
                note += f" 订单{r.choice(['2026', 'PO'])}{r.randint(1000, 9999)}"
        row = Row(at(d), summary or r.choice(["转账收入", "跨行汇入", "网银转入", "汇入汇款"]), party, acct, bank,
                  credit=cents, note=note, kind="receipt", fee=fee, cust=c)
        rows.append(row)
        return row

    def pay_date(d: dt.date, lo: int = 4, hi: int = 40) -> dt.date:
        e = d + dt.timedelta(days=r.randint(lo, hi))
        e = min(e, dt.date(2026, 11, 27))
        while e.weekday() >= 5:
            e -= dt.timedelta(days=1)
        return max(e, d)

    early = (D0, dt.date(2026, 10, 31))
    pool = custs[:]

    def take(pred=lambda c: True) -> Cust:
        for i, c in enumerate(pool):
            if pred(c):
                return pool.pop(i)
        raise RuntimeError("pool exhausted")

    with_aff = [c for c in custs if c.affs]
    r.shuffle(with_aff)
    c_aff_multi = with_aff[0]
    c_aff_ref = with_aff[1]
    c_aff_simple = with_aff[2]
    for c in (c_aff_multi, c_aff_ref, c_aff_simple):
        pool.remove(c)
    c_person = take(lambda c: c.person is not None)
    c_split = take()
    c_partial = take()
    c_duppay = take()
    c_overpay = take()
    c_same_a = take()
    c_same_b = take()
    c_prepay = take()
    c_decoy = take()
    c_void = take()
    c_red_full = take()
    others = pool[:] + [c_aff_ref, c_red_full, c_same_b, c_aff_simple, c_void, c_person, c_duppay]

    # S1: plain 1:1 payments, every customer gets one or two
    simple = []
    for c in custs:
        for _ in range(r.choice([1, 1, 2])):
            d = rdate(*early)
            iv = mk_inv(c, d, amount(3000, 98000))
            receipt(pay_date(d), c, iv.cents)
            simple.append(iv)
    # one plain invoice is exported twice; the money did come in
    dup_paid = r.choice(simple)
    # one simple payment lands in the overlap of the two November exports
    c = r.choice(custs)
    d = rdate(dt.date(2026, 10, 26), dt.date(2026, 11, 6))
    iv = mk_inv(c, d, amount(5000, 60000))
    receipt(rdate(NOV_SPLIT[1], NOV_SPLIT[0]), c, iv.cents)
    # affiliate pays a single invoice
    d = rdate(*early)
    iv = mk_inv(c_aff_simple, d, amount(8000, 90000))
    receipt(pay_date(d), c_aff_simple, iv.cents, party=c_aff_simple.affs[0])
    # legal representative pays from his own account
    d = rdate(*early)
    iv = mk_inv(c_person, d, amount(2000, 20000))
    receipt(pay_date(d), c_person, iv.cents, party=c_person.person, summary="个人网银转入", note=r.choice(["代公司付款", "货款", ""]))

    # S2: payments that name the invoices in the remark (full number or last 8 digits)
    for c, party, k in ((c_aff_ref, c_aff_ref.affs[0], 2), (r.choice(others), None, r.choice([1, 3])),
                        (r.choice(others), None, 2)):
        d = rdate(*early)
        ivs = [mk_inv(c, d + dt.timedelta(days=i * r.randint(0, 6)), amount(3000, 50000)) for i in range(k)]
        style = r.choice(["tail", "full", "mixed"])
        names = [iv.no[-8:] if style == "tail" or (style == "mixed" and i % 2) else iv.no for i, iv in enumerate(ivs)]
        note = r.choice(["付发票", "发票号", "支付票号", "No."]) + r.choice(["、", ",", " "]).join(names)
        receipt(pay_date(max(iv.date for iv in ivs)), c, sum(iv.cents for iv in ivs), party=party, note=note)

    # S3: one payment settles several invoices, no numbers given
    for c, party, k in ((c_aff_multi, c_aff_multi.affs[0], 3), (r.choice(others), None, 2)):
        d = rdate(D0, dt.date(2026, 10, 15))
        ivs = [mk_inv(c, d + dt.timedelta(days=i * r.randint(1, 9)), amount(4000, 45000)) for i in range(k)]
        receipt(pay_date(max(iv.date for iv in ivs), 5, 30), c, sum(iv.cents for iv in ivs), party=party,
                note=r.choice(["货款", "9-10月服务费", "合并付款", ""]))

    # S4: one invoice paid in two instalments
    d = rdate(D0, dt.date(2026, 10, 10))
    iv = mk_inv(c_split, d, amount(60000, 180000, whole=0.6))
    first = (iv.cents * r.randint(30, 60) // 100) // 10000 * 10000
    d1 = pay_date(d, 3, 15)
    receipt(d1, c_split, first, note="首付款")
    receipt(pay_date(d1, 10, 30), c_split, iv.cents - first, note=r.choice(["尾款", "余款", "第二笔"]))

    # S5: only the first instalment arrived -> both sides stay open
    d = rdate(dt.date(2026, 9, 20), dt.date(2026, 10, 30))
    iv = mk_inv(c_partial, d, amount(50000, 150000, whole=0.6))
    part = (iv.cents * r.randint(30, 50) // 100) // 10000 * 10000
    unmatched.append(receipt(pay_date(d, 3, 12), c_partial, part, note="首付款"))
    unpaid.append(iv)

    # S6: overseas customers, intermediary bank fee deducted (noted in the summary)
    for fc, tmpl in zip(fcs, ["境外汇入 中间行扣费CNY{fee}", "国际汇款入账（已扣手续费{fee}元）"]):
        d = rdate(*early)
        iv = mk_inv(fc, d, amount(30000, 160000, whole=0.2))
        fee = r.randint(6000, 32000)
        receipt(pay_date(d, 10, 35), fc, iv.cents - fee, party=fc.bank_name,
                summary=tmpl.format(fee=money(fee)), note=r.choice([f"INV {iv.no[-8:]}", "PAYMENT", "SERVICE FEE"]),
                fee=fee)
    # one more overseas invoice still open
    unpaid.append(mk_inv(fcs[1], rdate(dt.date(2026, 11, 2), dt.date(2026, 11, 25)), amount(20000, 90000, whole=0.2)))

    # S7: paid twice, the second one refunded
    d = rdate(D0, dt.date(2026, 10, 15))
    iv = mk_inv(c_duppay, d, amount(8000, 60000))
    d1 = pay_date(d, 5, 20)
    receipt(d1, c_duppay, iv.cents)
    again = receipt(pay_date(d1, 1, 6), c_duppay, iv.cents)
    rows.append(Row(at(pay_date(again.when.date(), 3, 12)), "退款", c_duppay.name, c_duppay.acct, c_duppay.bank,
                    debit=iv.cents, kind="refund", ref=again, note="退回重复付款 原流水号{ref}"))

    # S8: paid too much, the difference refunded
    d = rdate(D0, dt.date(2026, 10, 15))
    iv = mk_inv(c_overpay, d, amount(20000, 80000))
    extra = r.choice([100000, 200000, 50000, 340000, 128000])
    over = receipt(pay_date(d, 5, 25), c_overpay, iv.cents + extra)
    rows.append(Row(at(pay_date(over.when.date(), 2, 10)), "退款", c_overpay.name, c_overpay.acct, c_overpay.bank,
                    debit=extra, kind="refund", ref=over, note="退多付款 原流水号{ref}"))

    # S10: voided invoice, re-issued with a new number and paid
    d = rdate(*early)
    cents = amount(6000, 70000)
    mk_inv(c_void, d, cents, status="作废", note="开错税率，作废重开")
    iv = mk_inv(c_void, d + dt.timedelta(days=r.randint(0, 2)), cents)
    receipt(pay_date(iv.date, 6, 30), c_void, cents)
    # another voided invoice that was simply cancelled
    mk_inv(r.choice(others), rdate(*early), amount(3000, 40000), status="作废")

    # S11: fully reversed by a red invoice, a corrected one issued and paid
    d = rdate(D0, dt.date(2026, 10, 20))
    blue = mk_inv(c_red_full, d, amount(10000, 80000), status="已红冲")
    d2 = d + dt.timedelta(days=r.randint(3, 15))
    red = mk_inv(c_red_full, d2, -blue.cents, red_of=blue, note=f"开票有误 对应蓝字发票号码：{blue.no}")
    red.item, red.rate = blue.item, blue.rate
    iv = mk_inv(c_red_full, d2, blue.cents + r.choice([-1, 1]) * r.randint(50000, 300000))
    receipt(pay_date(d2, 5, 25), c_red_full, iv.cents)

    # S12: partially reversed (sales allowance); paid or still open depending on seed
    c_red_part = r.choice(others)
    d = rdate(D0, dt.date(2026, 10, 20))
    blue = mk_inv(c_red_part, d, amount(40000, 150000, whole=0.5), status="部分红冲")
    cut = (blue.cents * r.randint(5, 15) // 100) // 100 * 100
    red = mk_inv(c_red_part, d + dt.timedelta(days=r.randint(2, 12)), -cut, red_of=blue,
                 note=f"销售折让 对应蓝字发票号码：{blue.no}")
    red.item, red.rate = blue.item, blue.rate
    red_paid = r.random() < 0.5
    if red_paid:
        receipt(pay_date(red.date, 5, 25), c_red_part, blue.cents - cut)
    else:
        unpaid.append(blue)

    # S13: same amount, different customers; the earlier invoice is NOT the one that got paid
    cents = amount(10000, 60000, whole=1.0)
    d = rdate(D0, dt.date(2026, 10, 10))
    iv_b = mk_inv(c_same_b, d, cents)
    iv_a = mk_inv(c_same_a, d + dt.timedelta(days=r.randint(2, 12)), cents)
    receipt(pay_date(iv_a.date, 5, 25), c_same_a, cents)
    unpaid.append(iv_b)

    # S14: look-alike company pays exactly the amount of an open invoice
    d = rdate(dt.date(2026, 9, 15), dt.date(2026, 10, 31))
    iv = mk_inv(c_decoy, d, amount(8000, 70000))
    unpaid.append(iv)
    unmatched.append(receipt(pay_date(d, 5, 30), None, iv.cents, party=c_decoy.decoy))

    # S16: prepayment from a known customer
    unmatched.append(receipt(rdate(dt.date(2026, 10, 10), dt.date(2026, 11, 25)), c_prepay,
                             r.choice([2000000, 3000000, 5000000, 1500000]) + r.choice([0, 0, 80000]),
                             note=r.choice(["预付款", "预付2027年服务费", "合同预付款"])))

    # S17: invoices still open (late in the period mostly)
    late = []
    for c in r.sample(others + [c_prepay, c_overpay], 4):
        late.append(mk_inv(c, rdate(dt.date(2026, 10, 20), dt.date(2026, 11, 28)), amount(3000, 90000)))
    unpaid.extend(late)
    # S15: a private person sends exactly the amount of someone else's open invoice
    target = late[0]
    unmatched.append(receipt(pay_date(target.date, 1, 8), None, target.cents, party=r.choice(STRANGERS),
                             summary="个人网银转入", note=r.choice(["货款", "转账", ""])))
    # S9: an open invoice and a paid one are each exported twice
    late[1].dup = True
    dup_paid.dup = True

    # noise: payroll, tax, rent, suppliers, bank fees, interest, internal transfers
    for m in (9, 10, 11):
        rows.append(Row(at(dt.date(2026, m, 10)), "代发工资", "", debit=r.randint(32000000, 38000000)))
        rows.append(Row(at(dt.date(2026, m, 15)), "社保代扣", "杭州市社会保险费征收专户", debit=r.randint(9000000, 11000000)))
        rows.append(Row(at(dt.date(2026, m, 15 + (m == 11))), "税费扣缴", "电子缴税", debit=r.randint(4000000, 9000000)))
        rows.append(Row(at(dt.date(2026, m, 5)), "转账支出", SUPPLIERS[1], "5701 2233 8899 002", "华岳银行杭州分行",
                        debit=4860000, note="房租物业费"))
        for _ in range(r.randint(2, 4)):
            s = r.choice([SUPPLIERS[0], SUPPLIERS[2], SUPPLIERS[3]])
            rows.append(Row(at(rdate(dt.date(2026, m, 1), dt.date(2026, m, 28))), "转账支出", s,
                            f"{r.randint(4400, 6299)} {r.randint(1000, 9999)} {r.randint(1000, 9999)}", r.choice(BANKS),
                            debit=amount(2000, 120000), note=r.choice(["采购款", "服务费", "货款"])))
        for _ in range(r.randint(2, 3)):
            rows.append(Row(at(rdate(dt.date(2026, m, 1), dt.date(2026, m, 28))), r.choice(["跨行转账手续费", "网银服务费"]),
                            "", debit=r.choice([500, 1000, 1500, 2000, 5000])))
        rows.append(Row(at(dt.date(2026, m, 9)), "资金调拨", OUR, OUR_ACCT2, "华岳银行杭州滨江支行",
                        credit=r.choice([20000000, 25000000, 30000000]), kind="internal", note="发工资备付"))
    rows.append(Row(dt.datetime(2026, 9, 21, 3, 15, 2), "结息", "", credit=r.randint(80000, 260000), kind="interest",
                    note="第三季度存款利息"))

    # order, serials, balances
    rows.sort(key=lambda x: (x.when, x.party, x.debit, x.credit))
    seq = {}
    for x in rows:
        d = x.when.date()
        seq[d] = seq.get(d, r.randint(100, 900)) + r.randint(3, 60)
        x.serial = f"{d:%Y%m%d}{seq[d]:06d}"
    bal = r.randint(80000000, 160000000)
    for x in rows:
        bal += x.credit - x.debit
        x.balance = bal
    for x in rows:
        if x.kind == "refund":
            x.note = x.note.format(ref=x.ref.serial)

    exp_unpaid = {}
    for iv in unpaid:
        red = sum(x.cents for x in invs if x.red_of is iv)
        exp_unpaid[iv.no] = iv.cents + red
    exp_unmatched = {x.serial: x.credit for x in unmatched}
    return Scenario(invs, rows, custs + fcs, exp_unpaid, exp_unmatched, red_paid)


# ---------------------------------------------------------------- verification (the written rules)

def payer_map(custs: list[Cust]) -> dict[str, Cust]:
    m = {}
    for c in custs:
        m[c.name] = c
        for a in c.affs:
            m[a] = c
        if c.person:
            m[c.person] = c
        if c.bank_name:
            m[c.bank_name] = c
    return m


def _verify(sc: Scenario) -> bool:
    pm = payer_map(sc.custs)
    due = {}
    for iv in sc.invs:
        if iv.status == "作废" or iv.cents < 0:
            continue
        due[iv.no] = iv.cents + sum(x.cents for x in sc.invs if x.red_of is iv)
    due = {k: v for k, v in due.items() if v != 0}
    cust_of = {iv.no: iv.cust for iv in sc.invs}
    tails = {}
    for no in [iv.no for iv in sc.invs]:
        if no[-8:] in tails:
            return False
        tails[no[-8:]] = no
    recs = {x.serial: x for x in sc.rows if x.kind == "receipt"}
    net = {s: x.credit for s, x in recs.items()}
    for x in sc.rows:
        if x.kind == "refund":
            net[x.ref.serial] -= x.debit
    net = {s: v for s, v in net.items() if v > 0}
    gross = {s: v + recs[s].fee for s, v in net.items()}
    open_inv = dict(due)
    left = []
    for s in sorted(net, key=lambda s: (recs[s].when, s)):
        x = recs[s]
        c = pm.get(x.party)
        if (c is None) != (x.cust is None) or (c is not None and c is not x.cust):
            return False
        refs = [t if len(t) == 20 else tails.get(t[-8:]) for t in re.findall(r"\d{8,20}", x.note)]
        refs = [t for t in refs if t]
        if refs:
            if any(t not in open_inv or cust_of[t] is not c for t in refs) or sum(open_inv[t] for t in refs) != gross[s]:
                return False
            for t in refs:
                del open_inv[t]
            continue
        left.append(s)
    left2 = []
    for s in left:
        c = pm.get(recs[s].party)
        if c is None:
            left2.append(s)
            continue
        mine = sorted(k for k in open_inv if cust_of[k] is c)
        hits = [combo for n in range(1, len(mine) + 1) for combo in itertools.combinations(mine, n)
                if sum(open_inv[k] for k in combo) == gross[s]]
        if len(hits) > 1:
            return False
        if hits:
            for k in hits[0]:
                del open_inv[k]
        else:
            left2.append(s)
    final = []
    by_c = {}
    for s in left2:
        c = pm.get(recs[s].party)
        if c is None:
            final.append(s)
        else:
            by_c.setdefault(id(c), (c, []))[1].append(s)
    for c, ss in by_c.values():
        mine = sorted(k for k in open_inv if cust_of[k] is c)
        hits = []
        for n in range(2, len(ss) + 1):
            for combo in itertools.combinations(ss, n):
                tot = sum(gross[s] for s in combo)
                hits += [(combo, k) for k in mine if open_inv[k] == tot]
        if len(hits) > 1:
            return False
        if hits:
            combo, k = hits[0]
            del open_inv[k]
            ss = [s for s in ss if s not in combo]
        final += ss
    got_unmatched = {s: net[s] for s in final}
    if got_unmatched != sc.unmatched or open_inv != sc.unpaid:
        return False
    # the overlap of the two November exports must contain a matched receipt
    lo, hi = NOV_SPLIT[1], NOV_SPLIT[0]
    if not any(x.kind == "receipt" and lo <= x.when.date() <= hi and x.serial not in sc.unmatched for x in sc.rows):
        return False
    return True


def scenario(seed: int) -> Scenario:
    for attempt in range(200):
        sc = _scenario(seed, attempt)
        if _verify(sc):
            return sc
    raise RuntimeError("no consistent scenario")


def truth(seed: int) -> dict:
    sc = scenario(seed)
    return {"unpaid": dict(sc.unpaid), "unmatched": dict(sc.unmatched)}


# ---------------------------------------------------------------- render

def _bank_csv(rows: list[Row], title_range: str) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    buf.write("华岳银行企业网上银行\r\n账户明细查询\r\n")
    buf.write(f"账号：,\t{OUR_ACCT}\r\n户名：,{OUR}\r\n币种：,人民币\r\n查询起止日期：,{title_range}\r\n\r\n")
    w.writerow(["交易日期", "交易时间", "交易流水号", "摘要", "对方户名", "对方账号", "对方开户行",
                "借方发生额", "贷方发生额", "账户余额", "附言"])
    nd = nc = 0
    sd = sc_ = 0
    for x in rows:
        w.writerow([f"{x.when:%Y%m%d}", f"{x.when:%H:%M:%S}", "\t" + x.serial, x.summary, x.party,
                    ("\t" + x.acct) if x.acct else "", x.bank,
                    money(x.debit) if x.debit else "", money(x.credit) if x.credit else "", money(x.balance), x.note])
        nd += bool(x.debit)
        nc += bool(x.credit)
        sd += x.debit
        sc_ += x.credit
    buf.write("\r\n")
    w.writerow(["合计", "", f"借方笔数：{nd}", f"贷方笔数：{nc}", "", "", "", money(sd), money(sc_), "", ""])
    buf.write("温馨提示：本明细仅供参考，以银行账务记录为准。\r\n")
    return buf.getvalue().encode("gbk")


def render(workdir: Path, seed: int) -> None:
    sc = scenario(seed)
    # ---- bank statements
    out = workdir / "银行流水"
    for m in (9, 10):
        rs = [x for x in sc.rows if x.when.month == m]
        last = 30 if m == 9 else 31
        write(out / f"华岳银行_对公账户明细_2026{m:02d}.csv", _bank_csv(rs, f"2026{m:02d}01-2026{m:02d}{last}"))
    end1, start2 = NOV_SPLIT
    rs = [x for x in sc.rows if x.when.month == 11 and x.when.date() <= end1]
    write(out / "华岳银行_对公账户明细_20261101-20261120.csv", _bank_csv(rs, f"20261101-{end1:%Y%m%d}"))
    rs = [x for x in sc.rows if x.when.month == 11 and x.when.date() >= start2]
    write(out / "华岳银行_对公账户明细_20261116-20261130.csv", _bank_csv(rs, f"{start2:%Y%m%d}-20261130"))

    # ---- invoice list
    invs = sorted(sc.invs, key=lambda iv: (iv.date, iv.no))
    rows = [[C("发票清单", bold=True)], ["开票日期：2026-09-01 至 2026-11-30    销售方：" + OUR],
            [C(h, bold=True) for h in ["序号", "发票号码", "开票日期", "购买方名称", "购买方纳税人识别号", "项目名称",
                                       "金额", "税率", "税额", "价税合计", "发票状态", "备注"]]]
    n = 0
    for iv in invs:
        for _ in range(2 if iv.dup else 1):
            n += 1
            net = round(iv.cents / (1 + iv.rate / 100))
            tax = iv.cents - net
            rows.append([n, C(iv.no, text=True), C(iv.date, fmt="yyyy-mm-dd"), iv.cust.name, iv.cust.taxid, iv.item,
                         C(net / 100, fmt="#,##0.00"), f"{iv.rate}%", C(tax / 100, fmt="#,##0.00"),
                         C(iv.cents / 100, fmt="#,##0.00"), iv.status, iv.note])
    write_xlsx(workdir / "发票清单.xlsx", [Sheet("发票清单", rows, merged=["A1:L1", "A2:L2"],
                                                  col_widths={"B": 24, "D": 34, "E": 22, "J": 14, "L": 36})])

    # ---- mapping and rules
    lines = ["客户付款方对照表", "（销售部维护，最后更新 2026-11-20）", "",
             "客户经常让分公司、集团财务公司或者老板个人账户替他们付款，下面这些付款户名都算对应客户的回款。", "",
             "付款户名\t对应客户（发票抬头）\t说明"]
    for c in sorted(sc.custs, key=lambda c: c.name):
        for a in c.affs:
            lines.append(f"{a}\t{c.name}\t{'分公司' if a.endswith('分公司') else '集团/关联公司'}")
        if c.person:
            lines.append(f"{c.person}\t{c.name}\t法人个人账户")
        if c.bank_name:
            lines.append(f"{c.bank_name}\t{c.name}\t境外汇款，银行显示的户名")
    lines += ["", "注意：只认上面这些。名字看着像的（同一个字号的别的公司）不一定是一家，没在表上的一律先挂“无票收款”，",
              "等业务员跟客户确认了再说。"]
    write(workdir / "客户付款方对照.txt", "\n".join(lines) + "\n")
    write(workdir / "对账规则.txt", RULES)


RULES = """9–11月回款对账的规矩（王姐 2026-12-01）

一、范围
1. 发票看开票系统导出的 发票清单.xlsx（9月1日到11月30日开的票）。导出的时候分页有重叠，同一个发票号码出现两次的只算一张。
2. 流水看 银行流水/ 下面的 csv。11月是分两次导的，中间几天重叠，同一个流水号只算一笔。
3. 只对货款。银行结息、我们自己几个账户之间调拨的钱不是客户付的，不参与对账，也不用列出来。
   借方（付出去的钱）除了退给客户的，其他都不用管。

二、发票
1. 用“价税合计”对，不是“金额”。
2. 作废的发票不算。
3. 红字发票（价税合计是负数）冲的是备注里写的那张蓝字发票：蓝字发票的应收 = 蓝字价税合计 + 红字价税合计（红字是负的）。
   全额冲掉的就不用收了。红字发票本身不单独列。

三、收款
1. 付款户名和发票抬头不一样的，查 客户付款方对照.txt，表里有的算那个客户付的；表里没有的不认，直接列无票收款。
2. 境外客户汇款，中间行会扣一笔手续费，银行摘要里会写扣了多少。核销时按“到账金额 + 被扣的手续费”去对发票，
   手续费我们自己承担，不算客户欠款。
3. 退给客户的钱（借方，摘要是退款，附言里有原来那笔收款的流水号），先从原来那笔收款里扣掉再去对。扣完是 0 的就当没收过。

四、核销顺序（同一个客户的收款只能对这个客户自己的发票）
1. 附言里写了发票号的，按写的号核销。客户经常只写发票号码后 8 位。
2. 没写发票号的：一笔收款正好等于这个客户某一张或某几张还没收款的发票的合计，就核销这几张。按到账先后一笔一笔来。
3. 还剩下的：同一个客户的几笔收款加起来正好等于他某一张发票的，算分次付款，核销那张发票。
4. 都凑不上的，不要拆开冲一部分：收款整笔列“无票收款”，发票按应收全额列“未收款发票”，回头让业务员去问。

五、结果
- 未收款发票：发票号码、未收金额（元）
- 无票收款：银行流水号、金额（元，银行实际到账的钱；有退款的写扣掉退款以后的）
"""
