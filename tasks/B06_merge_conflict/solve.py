"""Reference solution for B06 (merge_conflict).

Reads ONLY from workdir/shop (never imports gen.py):
1. Merges shop/config.json by reading git stage 2 (ours/main) and stage 3 (theirs/feature).
2. Merges CHANGELOG.md keeping entries from both sides.
3. Writes properly merged shop/pricing.py following docs/pricing_rules.md.
4. Fixes the semantic conflict in shop/invoice.py (migrates calc_subtotal -> compute_items_subtotal
   and forwards coupon/now to calculate_order).
5. Stages all resolved files and completes the 2-parent merge commit cleanly.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from lib.common import dump_json, git, git_env

MERGED_PRICING_TMPL = r'''"""订单计价核心模块（已合并会员等级折扣、优惠券与小计重构）."""
from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

CONFIG_PATH = Path(__file__).resolve().parent / "config.json"

_WRONG_ORDER = __WRONG_ORDER__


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
    *,
    member_tier: str = "regular",
    now: dt.date | dt.datetime | str | None = None,
    cfg: dict[str, Any] | None = None,
    threshold_amount: Decimal | None = None,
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

    ctype = coupon.get("type")
    if (
        member_tier == "vip"
        and ctype == "percent"
        and not coupon.get("stackable_with_vip", False)
        and not conf["coupon"].get("vip_allow_percent_coupon", False)
    ):
        raise CouponError("VIP 会员不可叠加普通折扣券")

    spend_check = base_amount if threshold_amount is None else threshold_amount
    min_spend = Decimal(str(coupon.get("min_spend", "0")))
    if spend_check < min_spend:
        raise CouponError("未满足优惠券使用门槛")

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
    member_tier: str = "regular",
    coupon: dict[str, Any] | None = None,
    now: dt.date | dt.datetime | str | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Decimal]:
    cfg = config if config is not None else load_config()
    sub = compute_items_subtotal(items)
    subtotal = sub["subtotal"]
    discountable_subtotal = sub["discountable_subtotal"]

    member_discount = calculate_member_discount(discountable_subtotal, member_tier, cfg)
    after_member = quantize_money(subtotal - member_discount)

    if _WRONG_ORDER:
        # Buggy order: checks coupon min_spend against original subtotal, checks shipping against after_member
        coupon_discount = apply_coupon(
            after_member,
            coupon,
            member_tier=member_tier,
            now=now,
            cfg=cfg,
            threshold_amount=subtotal,
        )
        after_coupon = quantize_money(after_member - coupon_discount)
        ship_basis = after_member
    else:
        coupon_discount = apply_coupon(
            after_member,
            coupon,
            member_tier=member_tier,
            now=now,
            cfg=cfg,
        )
        after_coupon = quantize_money(after_member - coupon_discount)
        ship_basis = after_coupon

    free_threshold = Decimal(str(cfg["shipping"]["free_threshold"]))
    base_fee = Decimal(str(cfg["shipping"]["base_fee"]))
    if subtotal == Decimal("0.00") or ship_basis >= free_threshold:
        shipping_fee = Decimal("0.00")
    else:
        shipping_fee = quantize_money(base_fee)

    return {
        "subtotal": subtotal,
        "member_discount": member_discount,
        "coupon_discount": coupon_discount,
        "shipping_fee": shipping_fee,
        "total": quantize_money(after_coupon + shipping_fee),
    }
'''

FIXED_INVOICE = r'''"""开票模块（已迁移至 compute_items_subtotal 并完整接入优惠券计价）."""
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
    sub = pricing.compute_items_subtotal(order["items"])
    result = pricing.calculate_order(
        order["items"],
        member_tier=order.get("member_tier", "regular"),
        coupon=order.get("coupon"),
        now=now,
        config=cfg,
    )
    tax_rate = Decimal(str(cfg["invoice"]["tax_rate"]))
    tax_amount = (result["total"] * tax_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    issued = _resolve_date(now)
    prefix = cfg["invoice"]["prefix"]
    return {
        "invoice_no": format_invoice_no(order["order_id"], issued, prefix=prefix),
        "order_id": order["order_id"],
        "item_count": sub["item_count"],
        "subtotal": result["subtotal"],
        "member_discount": result["member_discount"],
        "coupon_discount": result["coupon_discount"],
        "shipping_fee": result["shipping_fee"],
        "total": result["total"],
        "tax_amount": tax_amount,
    }
'''


def _merge_config_from_git(repo: Path, env: dict) -> str:
    ours_raw = git(repo, "show", ":2:shop/config.json", env=env)
    theirs_raw = git(repo, "show", ":3:shop/config.json", env=env)
    ours = json.loads(ours_raw)
    theirs = json.loads(theirs_raw)
    merged = dict(ours)
    for k, v in theirs.items():
        if k not in merged:
            merged[k] = v
    return dump_json(merged) + "\n"


def _merge_changelog_from_git(repo: Path, env: dict) -> str:
    ours_lines = git(repo, "show", ":2:CHANGELOG.md", env=env).splitlines()
    theirs_lines = git(repo, "show", ":3:CHANGELOG.md", env=env).splitlines()
    out: list[str] = []
    seen: set[str] = set()
    # Keep ours lines, inserting unique bullet entries from theirs under ## Unreleased
    extra_bullets = [ln for ln in theirs_lines if ln.startswith("- ") and ln not in ours_lines]
    inserted = False
    for ln in ours_lines:
        out.append(ln)
        seen.add(ln)
        if not inserted and ln.startswith("- 新增会员"):
            for b in extra_bullets:
                if b not in seen:
                    out.append(b)
                    seen.add(b)
            inserted = True
    if not inserted:
        for b in extra_bullets:
            out.append(b)
    return "\n".join(out) + "\n"


def solve_impl(
    workdir: Path,
    *,
    fix_invoice: bool = True,
    wrong_order: bool = False,
) -> None:
    repo = workdir / "shop"
    env = git_env("2026-11-26T09:30:00+08:00")

    (repo / "shop" / "config.json").write_text(_merge_config_from_git(repo, env), encoding="utf-8")
    (repo / "CHANGELOG.md").write_text(_merge_changelog_from_git(repo, env), encoding="utf-8")
    (repo / "shop" / "pricing.py").write_text(
        MERGED_PRICING_TMPL.replace("__WRONG_ORDER__", repr(wrong_order)),
        encoding="utf-8",
    )
    if fix_invoice:
        (repo / "shop" / "invoice.py").write_text(FIXED_INVOICE, encoding="utf-8")

    git(repo, "add", "shop/config.json", "CHANGELOG.md", "shop/pricing.py", "shop/invoice.py", env=env)
    git(repo, "commit", "--no-edit", env=env)


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, fix_invoice=True, wrong_order=False)
