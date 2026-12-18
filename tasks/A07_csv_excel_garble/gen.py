"""Generator for A07: a customer CSV glued together from three exports.

seg1: UTF-8 with BOM, header, CRLF (new CRM export)
seg2: GBK, repeated header, CRLF, appended by the old system (ID / order numbers written as ="..." for Excel)
seg3: UTF-8 with its own BOM *in the middle of the file* directly before a data row, LF
Truth = the generated records (constructive).
"""
from __future__ import annotations

import datetime as dt
import hashlib
from pathlib import Path

from lib.common import rng, write

HEADER = ["客户编号", "姓名", "身份证号", "手机", "固话", "订单号", "金额", "下单日期", "备注"]

SURNAMES = list(
    "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾萧田董潘袁蔡蒋余于杜叶程魏苏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦付方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤"
)
GIVEN = list(
    "伟芳娜敏静丽强磊军洋勇艳杰娟涛明超秀霞平刚桂英华玉萍红鹏辉建国亮志宇浩然欣怡子轩梓涵雨萱思远嘉琪晨曦俊熙雅婷"
)
RARE = ["㛃", "䲜", "㐱", "㬚", "㶲", "䕫", "𠮷", "𬌗", "𫓧", "𬘬", "䶮"]   # none of these is in GBK
ETHNIC = ["阿依古丽·买买提", "迪丽娜尔·阿不都", "扎西·次仁", "古丽米拉·艾力"]
REGIONS = [
    "110105", "110108", "310104", "310115", "440305", "440106",
    "330106", "320102", "510107", "420111", "610113", "370202",
]
AREAS = [
    ("010", 8), ("021", 8), ("020", 8), ("0755", 8), ("0571", 8),
    ("025", 8), ("028", 8), ("027", 8), ("0531", 7), ("0991", 7),
]
MULTILINE_REMARKS = [
    "分两次发货：\n第一批先发样品",
    "到付\n收件人不在就放门卫",
    "要纸质合同,\n寄到公司前台",
]
QUOTE_REMARKS = [
    "客户说“别打电话，发短信”",
    '客户说"别打电话，发短信"',
    "赠品“台历”一份,已备注",
    '赠品"台历"一份,已备注',
]
PLAIN_REMARKS = [
    "", "", "", "", "", "",
    "加急，周五前发货",
    "改地址,原地址作废",
    "发票抬头写公司全称,税号另发",
    "老客户,给了9折",
    "退了一件,差价已退",
    "电话打不通，周一再联系",
    "已开专票",
]
REMARKS = PLAIN_REMARKS + QUOTE_REMARKS + MULTILINE_REMARKS


def id_check(body17: str) -> str:
    w = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    s = sum(int(a) * b for a, b in zip(body17, w))
    return "10X98765432"[s % 11]


def fmt_amount(x: float, r, seg: int, force_kind: str | None = None) -> str:
    neg = x < 0
    ax = abs(x)
    if r.random() < 0.12 and abs(ax - round(ax)) < 1e-9 and force_kind is None:
        core = f"{ax:,.0f}"
    else:
        core = f"{ax:,.2f}"

    kind = force_kind
    if kind is None:
        roll = r.random()
        if roll < 0.12:
            kind = "fw_space"
        elif roll < 0.24:
            kind = "cny_full"
        elif roll < 0.34 and seg != 2:
            kind = "cny_half"
        else:
            kind = "plain"

    sign = "-" if neg else ""
    if kind == "cny_full":
        return f"{sign}￥{core}"
    if kind == "cny_half":
        return f"{sign}¥{core}"
    if kind == "fw_space":
        prefix = "\u3000￥" if r.random() < 0.5 else "\u3000"
        return f"{sign}{prefix}{core}\u3000" if r.random() < 0.4 else f"\u3000{sign}{core}"
    return f"{sign}{core}"


def fmt_date(d: dt.date, style: str) -> str:
    if style == "slash":
        return f"{d.year}/{d.month}/{d.day}"
    if style == "dash":
        return d.isoformat()
    if style == "cn":
        return f"{d.year}年{d.month}月{d.day}日"
    return d.strftime("%Y%m%d")


def _gbk_ok(s: str) -> bool:
    try:
        s.encode("gbk")
        return True
    except UnicodeEncodeError:
        return False


def _gbk_line_not_utf8(s: str) -> bool:
    raw = s.encode("gbk")
    for ln in raw.split(b"\n"):
        if any(c > 127 for c in ln):
            try:
                ln.decode("utf-8")
                return False
            except UnicodeDecodeError:
                pass
    return True


def _q(s: str, force: bool = False) -> str:
    if force or any(c in s for c in ',"\n\r'):
        return '"' + s.replace('"', '""') + '"'
    return s


def _line_new(x: dict) -> str:
    vals = [
        x["id"], x["name"], x["idno"], x["mobile"], x["tel"],
        x["order"], x["amount_s"], x["date_s"], x["remark"],
    ]
    return ",".join(_q(v) for v in vals)


def _line_old(x: dict) -> str:
    # Old system protects long numbers for Excel with ="..." (raw, not CSV-quoted)
    vals = [
        x["id"], x["name"], f'="{x["idno"]}"', x["mobile"], x["tel"],
        f'="{x["order"]}"', _q(x["amount_s"]), x["date_s"], _q(x["remark"]),
    ]
    return ",".join(vals)


def records(seed: int) -> list[dict]:
    r = rng(seed, "records")
    n1, n2, n3 = r.randint(45, 60), r.randint(30, 42), r.randint(35, 50)
    total = n1 + n2 + n3
    used_ids: set[str] = set()
    out: list[dict] = []

    rare_rows = set(r.sample(range(n1), 3)) | {n1 + n2 + i for i in r.sample(range(n3), 3)}
    ml_rows = (
        set(r.sample(range(n1), 2))
        | {n1 + i for i in r.sample(range(n2), 2)}
        | {n1 + n2 + i for i in r.sample(range(n3), 2)}
    )
    x_rows = {n1 + i for i in r.sample(range(n2), 2)} | set(r.sample(range(n1), 2))
    cn_date_rows = {r.randrange(n1), n1 + r.randrange(n2), n1 + n2 + r.randrange(n3)}
    amt_force: dict[int, str] = {
        r.randrange(n1): "cny_half",
        n1 + r.randrange(n2): "cny_full",
        n1 + n2 + r.randrange(n3): "fw_space",
    }

    for i in range(total):
        seg = 1 if i < n1 else 2 if i < n1 + n2 else 3
        while True:
            cid = f"{r.randint(1, 99999):06d}" if r.random() < 0.85 else f"{r.randint(100000, 999999)}"
            if cid not in used_ids:
                used_ids.add(cid)
                break

        def pick_name() -> str:
            if i in rare_rows:
                return r.choice(SURNAMES) + r.choice(RARE) + (r.choice(GIVEN) if r.random() < 0.5 else "")
            if r.random() < 0.04:
                return r.choice(ETHNIC)
            return r.choice(SURNAMES) + "".join(r.choice(GIVEN) for _ in range(r.choice([1, 2, 2])))

        birth = dt.date(1958, 1, 1) + dt.timedelta(days=r.randint(0, 16000))
        body = r.choice(REGIONS) + birth.strftime("%Y%m%d") + f"{r.randint(0, 999):03d}"
        if i in x_rows or r.random() < 0.18:
            while id_check(body) != "X":
                body = body[:14] + f"{r.randint(0, 999):03d}"
        idno = body + id_check(body)

        mobile = r.choice(["13", "15", "17", "18", "19"]) + str(r.randint(0, 9)) + f"{r.randint(0, 99999999):08d}"
        if r.random() < 0.45:
            area, nd = r.choice(AREAS)
            tel = f"{area}-{r.randint(2, 8)}{r.randint(0, 10 ** (nd - 1) - 1):0{nd - 1}d}"
            if r.random() < 0.18:
                tel += f"-{r.randint(800, 8999)}"
        else:
            tel = ""

        day = dt.date(2026, 1, 1) + dt.timedelta(days=r.randint(0, 342))
        order = day.strftime("%Y%m%d") + f"{r.randint(0, 10 ** 12 - 1):012d}"
        amt = round(r.uniform(39, 68000), 2) if r.random() < 0.85 else float(r.randint(1, 60) * 100)
        if r.random() < 0.06:
            amt = -round(r.uniform(50, 3000), 2)

        if i in cn_date_rows:
            style = "cn"
        elif seg == 1:
            style = r.choice(["slash", "dash", "cn"])
        elif seg == 2:
            style = "compact" if r.random() < 0.7 else r.choice(["dash", "cn"])
        else:
            style = r.choice(["slash", "dash", "compact", "cn"])

        if i in ml_rows:
            remark = r.choice(MULTILINE_REMARKS)
        else:
            remark = r.choice(REMARKS)

        amount_s = fmt_amount(amt, r, seg, force_kind=amt_force.get(i))
        date_s = fmt_date(day, style)

        name = pick_name()
        rec = {
            "seg": seg, "id": cid, "name": name, "idno": idno, "mobile": mobile, "tel": tel,
            "order": order, "amount": amt, "amount_s": amount_s, "date": day,
            "date_s": date_s, "remark": remark,
        }
        if seg == 2:
            # Guarantee valid GBK and non-UTF8 on every physical line of seg2
            while not (_gbk_ok(rec["name"] + rec["remark"] + rec["amount_s"] + rec["date_s"])
                       and _gbk_line_not_utf8(_line_old(rec))):
                rec["name"] = r.choice(SURNAMES) + "".join(r.choice(GIVEN) for _ in range(2))
        out.append(rec)

    assert any("\n" in x["remark"] for x in out if x["seg"] == 2)
    assert any("\n" in x["remark"] for x in out if x["seg"] != 2)
    assert any(x["idno"].endswith("X") for x in out if x["seg"] == 2)
    assert any("年" in x["date_s"] for x in out)
    assert any("￥" in x["amount_s"] or "¥" in x["amount_s"] for x in out)
    assert any("\u3000" in x["amount_s"] for x in out)
    return out


def csv_bytes(seed: int) -> bytes:
    recs = records(seed)
    seg1 = [",".join(HEADER)] + [_line_new(x) for x in recs if x["seg"] == 1]
    seg2 = [",".join(HEADER)] + [_line_old(x) for x in recs if x["seg"] == 2]
    seg3 = [_line_new(x) for x in recs if x["seg"] == 3]
    b1 = b"\xef\xbb\xbf" + ("\r\n".join(seg1) + "\r\n").encode("utf-8")
    # Old system: CRLF between records; line breaks inside a quoted remark stay bare LF
    b2 = ("\r\n".join(seg2) + "\r\n").encode("gbk")
    # Third export: UTF-8 with its own BOM directly before the first data row, LF line endings
    b3 = b"\xef\xbb\xbf" + ("\n".join(seg3) + "\n").encode("utf-8")
    # Every GBK physical line with non-ASCII must NOT decode as UTF-8 (unique decoding guarantee)
    for ln in b2.split(b"\n"):
        if any(c > 127 for c in ln):
            try:
                ln.decode("utf-8")
                raise AssertionError(f"GBK line decodes as UTF-8: {ln!r}")
            except UnicodeDecodeError:
                pass
    return b1 + b2 + b3


def source_sha256(seed: int) -> str:
    return hashlib.sha256(csv_bytes(seed)).hexdigest()


def render(workdir: Path, seed: int) -> None:
    write(workdir / "导出" / "客户名单.csv", csv_bytes(seed))


def truth(seed: int) -> list[dict]:
    return records(seed)
