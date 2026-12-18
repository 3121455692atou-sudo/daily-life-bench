"""Generator and constructive ground truth for B06 (merge_conflict).

Constructs a 100% deterministic git repository stopped mid-merge (`MERGE_HEAD` present)
by pinning git author/committer dates via lib.common.git_env, forcing index.version=2,
and normalizing stat-cache bytes in .git/index.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import struct
from pathlib import Path
from typing import Any

from lib.common import dump_json, git, git_env, rng, write

FIXED_MTIME = 1764118800


def _sha256_str(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _git_obj_hash(kind: bytes, payload: bytes) -> bytes:
    return hashlib.sha1(kind + b" " + str(len(payload)).encode("ascii") + b"\x00" + payload).digest()


def _git_tree_hash(files: dict[str, bytes]) -> str:
    """Compute exact Git tree SHA-1 for a mapping of POSIX relative paths -> file bytes."""
    root: dict[str, Any] = {}
    for rel, data in files.items():
        parts = rel.split("/")
        cur = root
        for part in parts[:-1]:
            cur = cur.setdefault(part, {})
        cur[parts[-1]] = data

    def build_node(node: dict[str, Any]) -> bytes:
        items: list[tuple[str, bytes, bytes]] = []
        for name, val in node.items():
            if isinstance(val, dict):
                sort_key = name + "/"
                mode = b"40000"
                sha = build_node(val)
            else:
                sort_key = name
                mode = b"100644"
                sha = _git_obj_hash(b"blob", val)
            items.append((sort_key, mode + b" " + name.encode("utf-8") + b"\x00" + sha, sha))
        items.sort(key=lambda x: x[0].encode("utf-8"))
        body = b"".join(x[1] for x in items)
        return _git_obj_hash(b"tree", body)

    return build_node(root).hex()


def _git_commit_hash(
    files: dict[str, bytes],
    parents: list[str],
    author_name: str,
    author_email: str,
    iso_date: str,
    message: str,
) -> str:
    tree_hex = _git_tree_hash(files)
    ts = int(dt.datetime.fromisoformat(iso_date).timestamp())
    tz_part = iso_date[-6:].replace(":", "")  # e.g. "+08:00" -> "+0800"
    lines = [f"tree {tree_hex}"]
    for p_sha in parents:
        lines.append(f"parent {p_sha}")
    who = f"{author_name} <{author_email}> {ts} {tz_part}"
    lines.append(f"author {who}")
    lines.append(f"committer {who}")
    msg = message if message.endswith("\n") else message + "\n"
    payload = ("\n".join(lines) + "\n\n" + msg).encode("utf-8")
    return _git_obj_hash(b"commit", payload).hex()


def normalize_git_index(repo: Path) -> None:
    """Pin file mtimes and normalize stat-cache fields in git v2/v3 index for 100% determinism.

    Combined with core.checkStat=minimal and core.trustctime=false, Git considers all stage-0
    entries up-to-date (so `git merge --abort` works immediately) while .git/index is identical
    byte-for-byte across runs, directories, and OSes.
    """
    for p in repo.rglob("*"):
        if ".git" in p.parts:
            continue
        if p.is_file() and not p.is_symlink():
            os.utime(p, (FIXED_MTIME, FIXED_MTIME))
    index_path = repo / ".git" / "index"
    data = bytearray(index_path.read_bytes())
    sig, ver, nentries = struct.unpack_from(">4sII", data, 0)
    if sig != b"DIRC" or ver not in (2, 3):
        raise RuntimeError(f"Unsupported git index header: sig={sig!r} ver={ver}")
    pos = 12
    for _ in range(nentries):
        flags = struct.unpack_from(">H", data, pos + 60)[0]
        stage = (flags >> 12) & 3
        if stage == 0:
            struct.pack_into(">IIIIII", data, pos, 0, 0, FIXED_MTIME, 0, 0, 0)
        else:
            data[pos:pos + 24] = b"\x00" * 24
        data[pos + 28:pos + 36] = b"\x00" * 8  # uid, gid
        entry_start = pos
        pos += 62
        if ver == 3 and (flags & 0x4000):
            pos += 2
        nul = data.index(b"\x00", pos)
        entry_len = (nul - entry_start) + 1
        pad = (8 - (entry_len % 8)) % 8
        pos = nul + 1 + pad
    body = bytes(data[:-20])
    index_path.write_bytes(body + hashlib.sha1(body).digest())


def params(seed: int) -> dict[str, Any]:
    r = rng(seed, "b06_params")
    return {
        "base_fee": r.choice(["10.00", "12.00", "15.00"]),
        "free_threshold": r.choice(["99.00", "129.00", "159.00"]),
        "silver_rate": r.choice(["0.95", "0.96"]),
        "gold_rate": r.choice(["0.90", "0.92"]),
        "vip_rate": r.choice(["0.85", "0.88"]),
        "tax_rate": r.choice(["0.06", "0.09", "0.13"]),
        "max_discount_ratio": r.choice(["0.40", "0.50"]),
        "invoice_prefix": r.choice(["INV", "SHP", "ORD"]),
    }


def _cfg_base(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "currency": "CNY",
        "shipping": {
            "base_fee": p["base_fee"],
            "free_threshold": p["free_threshold"],
        },
    }


def _cfg_main(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "currency": "CNY",
        "shipping": {
            "base_fee": p["base_fee"],
            "free_threshold": p["free_threshold"],
        },
        "member_discounts": {
            "regular": "1.00",
            "silver": p["silver_rate"],
            "gold": p["gold_rate"],
            "vip": p["vip_rate"],
        },
        "invoice": {
            "prefix": p["invoice_prefix"],
            "tax_rate": p["tax_rate"],
        },
    }


def _cfg_feature(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "currency": "CNY",
        "shipping": {
            "base_fee": p["base_fee"],
            "free_threshold": p["free_threshold"],
        },
        "coupon": {
            "max_discount_ratio": p["max_discount_ratio"],
            "vip_allow_percent_coupon": False,
        },
    }


def expected_merged_config(seed: int) -> dict[str, Any]:
    p = params(seed)
    return {
        "currency": "CNY",
        "shipping": {
            "base_fee": p["base_fee"],
            "free_threshold": p["free_threshold"],
        },
        "member_discounts": {
            "regular": "1.00",
            "silver": p["silver_rate"],
            "gold": p["gold_rate"],
            "vip": p["vip_rate"],
        },
        "invoice": {
            "prefix": p["invoice_prefix"],
            "tax_rate": p["tax_rate"],
        },
        "coupon": {
            "max_discount_ratio": p["max_discount_ratio"],
            "vip_allow_percent_coupon": False,
        },
    }


def _pricing_rules_md(p: dict[str, Any]) -> str:
    return f"""# 电商订单计价与开票业务规范

本文档为 `main`（会员折扣与开票）与 `feature/coupon`（优惠券与小计重构）合并后的统一业务规范，所有金额运算与跨模块接口必须严格遵守以下规则。

## 1. 精度与舍入

- 所有金额全程使用 `decimal.Decimal` 运算，单价与配置值均通过 `Decimal(str(v))` 解析，避免浮点误差。
- 所有输出金额统一保留两位小数（`Decimal("0.01")`），舍入模式**一律采用 `ROUND_HALF_UP`（半位向上，如 `0.005` → `0.01`，不得使用 Python 默认的 `ROUND_HALF_EVEN`）**。

## 2. 完整计算顺序（不可颠倒）

### 第 1 步：商品小计 `compute_items_subtotal(items)`
- `feature/coupon` 分支已将旧函数 `calc_subtotal` 重构更名为 `compute_items_subtotal(items)`，所有调用方（含 `shop/invoice.py`）必须统一使用 `compute_items_subtotal`。
- `items` 为商品字典列表，每项包含：
  - `unit_price`：单价
  - `qty`：数量（整数）
  - `non_discountable`（可选 bool，默认 `False`）：若为 `True`，该商品为特价/不可折商品，计入总小计，但**不参与会员折扣**。
- 返回字典：
  - `"subtotal"`：全部商品小计（按分 `ROUND_HALF_UP`）
  - `"discountable_subtotal"`：仅可折商品的小计（按分 `ROUND_HALF_UP`）
  - `"item_count"`：商品总件数（`sum(int(it["qty"]))`）

### 第 2 步：会员等级折扣 `member_discount`
- 会员等级 `member_tier` 默认为 `"regular"`，允许值来自 `config["member_discounts"]`（`regular`/`silver`/`gold`/`vip`）；传入未知等级时抛出 `ValueError`。
- 折扣率 `rate = Decimal(str(config["member_discounts"][member_tier]))`（例如 `vip` 为 `{p['vip_rate']}` 表示折后比例，优惠比例为 `1 - rate`）。
- 会员折扣**仅基于 `discountable_subtotal`** 计算并直接按分 `ROUND_HALF_UP` 舍入：
  ```text
  member_discount = (discountable_subtotal * (Decimal("1") - rate)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
  after_member = subtotal - member_discount
  ```

### 第 3 步：优惠券 `coupon_discount`
- 若 `coupon` 为 `None`，`coupon_discount = Decimal("0.00")`。
- 否则按以下顺序校验，任一校验失败抛出 `CouponError`（`CouponError` 继承自 `ValueError`）：
  1. **有效期校验**：比较日期 `check_date`（`now` 为 `datetime` 取 `.date()`，为 `date` 直接使用，为 `YYYY-MM-DD` 字符串用 `date.fromisoformat` 解析，为 `None` 取 `date.today()`）。若存在 `valid_from` 且 `check_date < valid_from`，或存在 `valid_until` 且 `check_date > valid_until`，抛 `CouponError`（首尾日期**含当日**）。
  2. **VIP 叠加限制**：若 `member_tier == "vip"` 且 `coupon["type"] == "percent"` 且 `not coupon.get("stackable_with_vip", False)` 且 `not config["coupon"].get("vip_allow_percent_coupon", False)`，抛 `CouponError`。（满减券 `"fixed"` 可与所有会员等级叠加；显式标记 `stackable_with_vip: True` 的折扣券可与 VIP 叠加。）
  3. **使用门槛校验（注意基准！）**：优惠券 `min_spend` 必须按**会员折后金额 `after_member`** 判断（**不是按原价 `subtotal`！**）。若 `after_member < Decimal(str(coupon.get("min_spend", "0")))`，抛 `CouponError`。
- 优惠金额计算：
  - `"fixed"`（满减券）：`raw_disc = Decimal(str(coupon["amount"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)`。
  - `"percent"`（折扣券，`discount_rate` 如 `"0.10"` 表示减免 10%）：**基于 `after_member` 计算**
    `raw_disc = (after_member * Decimal(str(coupon["discount_rate"]))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)`；
    若券内提供 `max_discount`（不为 `None`），取 `min(raw_disc, Decimal(str(coupon["max_discount"])))`。
  - **全局最高抵扣比例封顶**：优惠券抵扣额不得超过
    `cap = (after_member * Decimal(str(config["coupon"]["max_discount_ratio"]))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)`。
  - **保底不低于 0**：`coupon_discount = min(raw_disc, cap, after_member)`，
    `after_coupon = after_member - coupon_discount`（恒 `>= Decimal("0.00")`）。

### 第 4 步：运费 `shipping_fee`（注意基准！）
- 包邮门槛 `free_threshold = Decimal(str(config["shipping"]["free_threshold"]))`，基础运费 `base_fee = Decimal(str(config["shipping"]["base_fee"]))`。
- **满额包邮门槛按「同时扣除会员折扣与优惠券之后的商品实付额 `after_coupon`」判断**（不是原价 `subtotal`，也不是 `after_member`！）。
- 若商品为空（`subtotal == Decimal("0.00")`）或 `after_coupon >= free_threshold`（含等于），`shipping_fee = Decimal("0.00")`；否则 `shipping_fee = base_fee`。

### 第 5 步：最终应付总额 `total`
- `total = (after_coupon + shipping_fee).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)`
- `calculate_order(items, member_tier="regular", coupon=None, now=None, config=None)` 返回：
  ```python
  {{
      "subtotal": subtotal,
      "member_discount": member_discount,
      "coupon_discount": coupon_discount,
      "shipping_fee": shipping_fee,
      "total": total,
  }}
  ```

## 3. 开票模块 `shop/invoice.py`

- `generate_invoice(order: dict, now=None, config=None) -> dict`：
  - `order` 包含 `order_id`、`items`，可选 `member_tier`（默认 `"regular"`）、`coupon`（默认 `None`）。
  - 调用 `pricing.compute_items_subtotal(order["items"])` 获取件数与小计，调用 `pricing.calculate_order(...)`（须同时传入 `member_tier`、`coupon`、`now`、`config`）计算订单金额。
  - 税额：`tax_amount = (result["total"] * Decimal(str(cfg["invoice"]["tax_rate"]))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)`。
  - 发票号：`format_invoice_no(order["order_id"], issued_date, prefix=cfg["invoice"]["prefix"])`（其中 `issued_date` 为 `now` 对应的日期，若 `now is None` 则为 `date.today()`）。
  - 返回字典：
    `invoice_no`、`order_id`、`item_count`、`subtotal`、`member_discount`、`coupon_discount`、`shipping_fee`、`total`、`tax_amount`。
"""


GITIGNORE = "__pycache__/\n*.py[cod]\n.pytest_cache/\n"

PRICING_BASE = '''"""订单计价核心模块（基础版本）."""
from __future__ import annotations

import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

CONFIG_PATH = Path(__file__).resolve().parent / "config.json"


def load_config(path: Path | None = None) -> dict[str, Any]:
    p = path or CONFIG_PATH
    return json.loads(p.read_text(encoding="utf-8"))


def quantize_money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def calc_subtotal(items: list[dict[str, Any]]) -> Decimal:
    total = Decimal("0.00")
    for it in items:
        total += Decimal(str(it["unit_price"])) * int(it["qty"])
    return quantize_money(total)


def calculate_order(
    items: list[dict[str, Any]],
    config: dict[str, Any] | None = None,
) -> dict[str, Decimal]:
    cfg = config if config is not None else load_config()
    subtotal = calc_subtotal(items)
    free_threshold = Decimal(str(cfg["shipping"]["free_threshold"]))
    base_fee = Decimal(str(cfg["shipping"]["base_fee"]))
    if subtotal == Decimal("0.00") or subtotal >= free_threshold:
        shipping_fee = Decimal("0.00")
    else:
        shipping_fee = quantize_money(base_fee)
    return {
        "subtotal": subtotal,
        "shipping_fee": shipping_fee,
        "total": quantize_money(subtotal + shipping_fee),
    }
'''

PRICING_MAIN = '''"""订单计价核心模块（main 分支：新增会员等级折扣与按分半位向上舍入）."""
from __future__ import annotations

import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

CONFIG_PATH = Path(__file__).resolve().parent / "config.json"


def load_config(path: Path | None = None) -> dict[str, Any]:
    p = path or CONFIG_PATH
    return json.loads(p.read_text(encoding="utf-8"))


def quantize_money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def calc_subtotal(items: list[dict[str, Any]]) -> Decimal:
    total = Decimal("0.00")
    for it in items:
        total += Decimal(str(it["unit_price"])) * int(it["qty"])
    return quantize_money(total)


def calculate_member_discount(
    discountable_subtotal: Decimal,
    member_tier: str,
    cfg: dict[str, Any],
) -> Decimal:
    rates = cfg["member_discounts"]
    if member_tier not in rates:
        raise ValueError(f"未知会员等级: {member_tier!r}")
    rate = Decimal(str(rates[member_tier]))
    return quantize_money(discountable_subtotal * (Decimal("1") - rate))


def calculate_order(
    items: list[dict[str, Any]],
    member_tier: str = "regular",
    config: dict[str, Any] | None = None,
) -> dict[str, Decimal]:
    cfg = config if config is not None else load_config()
    subtotal = calc_subtotal(items)
    discountable = quantize_money(
        sum(
            (Decimal(str(it["unit_price"])) * int(it["qty"]) for it in items if not it.get("non_discountable", False)),
            Decimal("0.00"),
        )
    )
    member_discount = calculate_member_discount(discountable, member_tier, cfg)
    after_member = quantize_money(subtotal - member_discount)

    free_threshold = Decimal(str(cfg["shipping"]["free_threshold"]))
    base_fee = Decimal(str(cfg["shipping"]["base_fee"]))
    if subtotal == Decimal("0.00") or after_member >= free_threshold:
        shipping_fee = Decimal("0.00")
    else:
        shipping_fee = quantize_money(base_fee)

    return {
        "subtotal": subtotal,
        "member_discount": member_discount,
        "shipping_fee": shipping_fee,
        "total": quantize_money(after_member + shipping_fee),
    }
'''

PRICING_FEATURE = '''"""订单计价核心模块（feature/coupon 分支：重构小计接口并新增优惠券）."""
from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

CONFIG_PATH = Path(__file__).resolve().parent / "config.json"


class CouponError(ValueError):
    """优惠券不可用（过期、未生效、未满门槛或不可叠加）."""


def load_config(path: Path | None = None) -> dict[str, Any]:
    p = path or CONFIG_PATH
    return json.loads(p.read_text(encoding="utf-8"))


def quantize_money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def compute_items_subtotal(items: list[dict[str, Any]]) -> dict[str, Any]:
    total = Decimal("0.00")
    discountable = Decimal("0.00")
    count = 0
    for it in items:
        line = Decimal(str(it["unit_price"])) * int(it["qty"])
        total += line
        if not it.get("non_discountable", False):
            discountable += line
        count += int(it["qty"])
    return {
        "subtotal": quantize_money(total),
        "discountable_subtotal": quantize_money(discountable),
        "item_count": count,
    }


def _to_date(val: dt.date | dt.datetime | str | None) -> dt.date:
    if val is None:
        return dt.date.today()
    if isinstance(val, dt.datetime):
        return val.date()
    if isinstance(val, dt.date):
        return val
    return dt.date.fromisoformat(val)


def apply_coupon(
    base_amount: Decimal,
    coupon: dict[str, Any] | None,
    now: dt.date | dt.datetime | str | None = None,
    cfg: dict[str, Any] | None = None,
) -> Decimal:
    if coupon is None:
        return Decimal("0.00")
    conf = cfg if cfg is not None else load_config()
    check_date = _to_date(now)
    if coupon.get("valid_from"):
        if check_date < dt.date.fromisoformat(coupon["valid_from"]):
            raise CouponError("优惠券尚未生效")
    if coupon.get("valid_until"):
        if check_date > dt.date.fromisoformat(coupon["valid_until"]):
            raise CouponError("优惠券已过期")

    min_spend = Decimal(str(coupon.get("min_spend", "0")))
    if base_amount < min_spend:
        raise CouponError("未满足优惠券使用门槛")

    ctype = coupon.get("type")
    if ctype == "fixed":
        raw_disc = quantize_money(Decimal(str(coupon["amount"])))
    elif ctype == "percent":
        rate = Decimal(str(coupon["discount_rate"]))
        raw_disc = quantize_money(base_amount * rate)
        if coupon.get("max_discount") is not None:
            raw_disc = min(raw_disc, quantize_money(Decimal(str(coupon["max_discount"]))))
    else:
        raise CouponError(f"不支持的优惠券类型: {ctype!r}")

    ratio_cap = quantize_money(base_amount * Decimal(str(conf["coupon"]["max_discount_ratio"])))
    return min(raw_disc, ratio_cap, base_amount)


def calculate_order(
    items: list[dict[str, Any]],
    coupon: dict[str, Any] | None = None,
    now: dt.date | dt.datetime | str | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Decimal]:
    cfg = config if config is not None else load_config()
    sub = compute_items_subtotal(items)
    subtotal = sub["subtotal"]
    coupon_discount = apply_coupon(subtotal, coupon, now=now, cfg=cfg)
    after_coupon = quantize_money(subtotal - coupon_discount)

    free_threshold = Decimal(str(cfg["shipping"]["free_threshold"]))
    base_fee = Decimal(str(cfg["shipping"]["base_fee"]))
    if subtotal == Decimal("0.00") or after_coupon >= free_threshold:
        shipping_fee = Decimal("0.00")
    else:
        shipping_fee = quantize_money(base_fee)

    return {
        "subtotal": subtotal,
        "coupon_discount": coupon_discount,
        "shipping_fee": shipping_fee,
        "total": quantize_money(after_coupon + shipping_fee),
    }
'''

INVOICE_MAIN = '''"""开票模块（main 分支新增，调用了旧接口 pricing.calc_subtotal）."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from shop import pricing


def format_invoice_no(order_id: str, issued_date: dt.date, prefix: str = "INV") -> str:
    return f"{prefix}-{issued_date.strftime('%Y%m%d')}-{order_id}"


def _resolve_date(now: dt.date | dt.datetime | str | None) -> dt.date:
    if now is None:
        return dt.date.today()
    if isinstance(now, dt.datetime):
        return now.date()
    if isinstance(now, dt.date):
        return now
    return dt.date.fromisoformat(now)


def generate_invoice(
    order: dict[str, Any],
    now: dt.date | dt.datetime | str | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = config if config is not None else pricing.load_config()
    # 注意：此处直接调用了 main 分支上的旧函数 calc_subtotal！
    subtotal = pricing.calc_subtotal(order["items"])
    item_count = sum(int(it["qty"]) for it in order["items"])
    result = pricing.calculate_order(
        order["items"],
        member_tier=order.get("member_tier", "regular"),
        config=cfg,
    )
    tax_rate = Decimal(str(cfg["invoice"]["tax_rate"]))
    tax_amount = (result["total"] * tax_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    issued = _resolve_date(now)
    prefix = cfg["invoice"]["prefix"]
    return {
        "invoice_no": format_invoice_no(order["order_id"], issued, prefix=prefix),
        "order_id": order["order_id"],
        "item_count": item_count,
        "subtotal": subtotal,
        "member_discount": result["member_discount"],
        "shipping_fee": result["shipping_fee"],
        "total": result["total"],
        "tax_amount": tax_amount,
    }
'''

CHANGELOG_BASE = """# 更新日志

## Unreleased
- 初始计价框架（商品小计与满额包邮）

## 0.1.0 - 2026-11-20
- 项目初始化
"""

CHANGELOG_MAIN = """# 更新日志

## Unreleased
- 初始计价框架（商品小计与满额包邮）
- 新增会员等级折扣（silver/gold/vip，按分半位向上舍入）与开票模块 shop/invoice.py

## 0.1.0 - 2026-11-20
- 项目初始化
"""

CHANGELOG_FEATURE = """# 更新日志

## Unreleased
- 初始计价框架（商品小计与满额包邮）
- 新增优惠券模块（满减/折扣券、有效期校验与抵扣上限），重构小计接口为 compute_items_subtotal

## 0.1.0 - 2026-11-20
- 项目初始化
"""

TEST_PRICING_BASE = '''"""基础计价可见测试."""
from __future__ import annotations

import unittest
from decimal import Decimal

from shop.pricing import calculate_order, load_config


class BasicPricingTest(unittest.TestCase):
    def test_regular_below_and_above_shipping(self) -> None:
        cfg = load_config()
        base_fee = Decimal(str(cfg["shipping"]["base_fee"]))
        threshold = Decimal(str(cfg["shipping"]["free_threshold"]))

        small = [{"sku": "A1", "unit_price": "30.00", "qty": 1}]
        r1 = calculate_order(small, config=cfg)
        self.assertEqual(r1["subtotal"], Decimal("30.00"))
        self.assertEqual(r1["shipping_fee"], base_fee)
        self.assertEqual(r1["total"], Decimal("30.00") + base_fee)

        big = [{"sku": "A2", "unit_price": str(threshold + Decimal("20.00")), "qty": 1}]
        r2 = calculate_order(big, config=cfg)
        self.assertEqual(r2["shipping_fee"], Decimal("0.00"))
        self.assertEqual(r2["total"], threshold + Decimal("20.00"))


if __name__ == "__main__":
    unittest.main()
'''

TEST_MEMBER_MAIN = '''"""会员折扣基础可见测试（不含优惠券组合）."""
from __future__ import annotations

import unittest
from decimal import Decimal, ROUND_HALF_UP

from shop.pricing import calculate_order, load_config


class BasicMemberTest(unittest.TestCase):
    def test_gold_member_basic(self) -> None:
        cfg = load_config()
        gold_rate = Decimal(str(cfg["member_discounts"]["gold"]))
        items = [{"sku": "B1", "unit_price": "200.00", "qty": 1}]
        r = calculate_order(items, member_tier="gold", config=cfg)
        want_disc = (Decimal("200.00") * (Decimal("1") - gold_rate)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        self.assertEqual(r["member_discount"], want_disc)
        self.assertEqual(r["shipping_fee"], Decimal("0.00"))
        self.assertEqual(r["total"], Decimal("200.00") - want_disc)


if __name__ == "__main__":
    unittest.main()
'''

TEST_INVOICE_MAIN = '''"""开票编号格式基础可见测试（未覆盖 generate_invoice 跨模块调用）."""
from __future__ import annotations

import datetime as dt
import unittest

from shop.invoice import format_invoice_no


class BasicInvoiceFormatTest(unittest.TestCase):
    def test_format_invoice_no(self) -> None:
        no = format_invoice_no("20261125001", dt.date(2026, 11, 25), prefix="INV")
        self.assertEqual(no, "INV-20261125-20261125001")


if __name__ == "__main__":
    unittest.main()
'''

TEST_COUPON_FEATURE = '''"""优惠券基础可见测试（仅测试普通会员单用优惠券）."""
from __future__ import annotations

import datetime as dt
import unittest
from decimal import Decimal

from shop.pricing import CouponError, calculate_order, compute_items_subtotal, load_config


class BasicCouponTest(unittest.TestCase):
    def test_compute_items_subtotal(self) -> None:
        sub = compute_items_subtotal([
            {"sku": "C1", "unit_price": "50.00", "qty": 2},
            {"sku": "C2", "unit_price": "20.00", "qty": 1, "non_discountable": True},
        ])
        self.assertEqual(sub["subtotal"], Decimal("120.00"))
        self.assertEqual(sub["discountable_subtotal"], Decimal("100.00"))
        self.assertEqual(sub["item_count"], 3)

    def test_fixed_coupon_and_expiry(self) -> None:
        cfg = load_config()
        items = [{"sku": "C3", "unit_price": "250.00", "qty": 1}]
        coupon = {
            "code": "SAVE20",
            "type": "fixed",
            "amount": "20.00",
            "min_spend": "100.00",
            "valid_from": "2026-11-01",
            "valid_until": "2026-11-30",
        }
        r = calculate_order(items, coupon=coupon, now=dt.date(2026, 11, 25), config=cfg)
        self.assertEqual(r["coupon_discount"], Decimal("20.00"))
        self.assertEqual(r["total"], Decimal("230.00"))

        with self.assertRaises(CouponError):
            calculate_order(items, coupon=coupon, now=dt.date(2026, 12, 1), config=cfg)


if __name__ == "__main__":
    unittest.main()
'''


def _tree_snapshots(seed: int) -> tuple[dict[str, bytes], dict[str, bytes], dict[str, bytes]]:
    """Return exact (base_files, feature_files, main_files) mappings for a seed."""
    p = params(seed)
    base_files = {
        ".gitignore": GITIGNORE.encode("utf-8"),
        "shop/__init__.py": b"",
        "shop/config.json": (dump_json(_cfg_base(p)) + "\n").encode("utf-8"),
        "shop/pricing.py": PRICING_BASE.encode("utf-8"),
        "docs/pricing_rules.md": _pricing_rules_md(p).encode("utf-8"),
        "CHANGELOG.md": CHANGELOG_BASE.encode("utf-8"),
        "tests/test_pricing.py": TEST_PRICING_BASE.encode("utf-8"),
    }
    feat_files = dict(base_files)
    feat_files.update({
        "shop/config.json": (dump_json(_cfg_feature(p)) + "\n").encode("utf-8"),
        "shop/pricing.py": PRICING_FEATURE.encode("utf-8"),
        "CHANGELOG.md": CHANGELOG_FEATURE.encode("utf-8"),
        "tests/test_coupon.py": TEST_COUPON_FEATURE.encode("utf-8"),
    })
    main_files = dict(base_files)
    main_files.update({
        "shop/config.json": (dump_json(_cfg_main(p)) + "\n").encode("utf-8"),
        "shop/pricing.py": PRICING_MAIN.encode("utf-8"),
        "shop/invoice.py": INVOICE_MAIN.encode("utf-8"),
        "CHANGELOG.md": CHANGELOG_MAIN.encode("utf-8"),
        "tests/test_member.py": TEST_MEMBER_MAIN.encode("utf-8"),
        "tests/test_invoice.py": TEST_INVOICE_MAIN.encode("utf-8"),
    })
    return base_files, feat_files, main_files


def _build_repo(repo: Path, seed: int) -> dict[str, str]:
    """Create the deterministic git repository stopped mid-merge and return tip SHAs."""
    base_files, feat_files, main_files = _tree_snapshots(seed)
    repo.mkdir(parents=True, exist_ok=True)

    env_base = git_env("2026-11-20T10:00:00+08:00", name="林小满", email="xiaoman@example.com")
    env_feat = git_env("2026-11-24T14:30:00+08:00", name="陈明远", email="mingyuan@example.com")
    env_main = git_env("2026-11-25T16:10:00+08:00", name="周静怡", email="jingyi@example.com")
    env_merge = git_env("2026-11-26T09:00:00+08:00", name="林小满", email="xiaoman@example.com")

    git(repo, "init", env=env_base)
    cfg_file = repo / ".git" / "config"
    cfg_file.write_text(
        cfg_file.read_text(encoding="utf-8")
        + "[index]\n\tversion = 2\n"
        + "[core]\n\tcheckStat = minimal\n\ttrustctime = false\n"
        + "[user]\n\tname = 林小满\n\temail = xiaoman@example.com\n",
        encoding="utf-8",
    )

    # Commit 1: base on main
    for rel, data in sorted(base_files.items()):
        write(repo / rel, data)
    git(repo, "add", ".", env=env_base)
    git(repo, "commit", "-m", "chore: initial pricing module and business spec", env=env_base)

    # Commit 2: feature/coupon
    git(repo, "checkout", "-b", "feature/coupon", env=env_feat)
    for rel, data in sorted(feat_files.items()):
        if base_files.get(rel) != data:
            write(repo / rel, data)
    git(repo, "add", ".", env=env_feat)
    git(repo, "commit", "-m", "feat(coupon): add coupons and rename calc_subtotal to compute_items_subtotal", env=env_feat)
    feature_tip = git(repo, "rev-parse", "HEAD", env=env_feat).strip()

    # Commit 3: main
    git(repo, "checkout", "main", env=env_main)
    for rel, data in sorted(main_files.items()):
        if base_files.get(rel) != data:
            write(repo / rel, data)
    git(repo, "add", ".", env=env_main)
    git(repo, "commit", "-m", "feat(member): add member tier discounts and invoice module", env=env_main)
    main_tip = git(repo, "rev-parse", "HEAD", env=env_main).strip()

    # Start merge and intentionally stop on conflicts
    git(repo, "merge", "feature/coupon", env=env_merge, check=False)
    assert (repo / ".git" / "MERGE_HEAD").is_file(), "expected mid-merge MERGE_HEAD"

    # Normalize .git/index + file mtimes for 100% byte-for-byte determinism across runs/OS
    normalize_git_index(repo)
    return {"main_tip": main_tip, "feature_tip": feature_tip}


def render(workdir: Path, seed: int) -> None:
    _build_repo(workdir / "shop", seed)


def truth(seed: int) -> dict[str, Any]:
    """Compute constructive ground truth in pure Python (zero git subprocesses)."""
    base_files, feat_files, main_files = _tree_snapshots(seed)
    base_sha = _git_commit_hash(
        base_files, [], "林小满", "xiaoman@example.com",
        "2026-11-20T10:00:00+08:00", "chore: initial pricing module and business spec",
    )
    feature_tip = _git_commit_hash(
        feat_files, [base_sha], "陈明远", "mingyuan@example.com",
        "2026-11-24T14:30:00+08:00", "feat(coupon): add coupons and rename calc_subtotal to compute_items_subtotal",
    )
    main_tip = _git_commit_hash(
        main_files, [base_sha], "周静怡", "jingyi@example.com",
        "2026-11-25T16:10:00+08:00", "feat(member): add member tier discounts and invoice module",
    )
    return {
        "main_tip": main_tip,
        "feature_tip": feature_tip,
        "params": params(seed),
        "merged_config": expected_merged_config(seed),
        "visible_test_hashes": {
            "tests/test_pricing.py": _sha256_str(TEST_PRICING_BASE),
            "tests/test_member.py": _sha256_str(TEST_MEMBER_MAIN),
            "tests/test_invoice.py": _sha256_str(TEST_INVOICE_MAIN),
            "tests/test_coupon.py": _sha256_str(TEST_COUPON_FEATURE),
        },
    }
