"""Checker for B06 (merge_conflict)."""
from __future__ import annotations

import json
from pathlib import Path

from gen import truth
from lib.common import Result, git, git_env, python_exe, run, sandbox_copy, sha256_file

HIDDEN_RUNNER = r'''
import datetime as dt
import io
import json
import sys
import unittest
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

spec = json.loads(sys.stdin.read())
cfg = spec["merged_config"]

# 0. Visible tests
sys.path.insert(0, str(Path.cwd()))
buf = io.StringIO()
try:
    suite = unittest.defaultTestLoader.discover("tests")
    res_u = unittest.TextTestRunner(stream=buf, verbosity=1).run(suite)
    visible_ok = res_u.wasSuccessful()
    visible_err = "ok" if visible_ok else buf.getvalue()[-300:]
except Exception as e:
    visible_ok = False
    visible_err = f"unittest discover raised {type(e).__name__}: {e}"


def Q(v):
    return Decimal(str(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


pricing_errs = []
invoice_errs = []

try:
    from shop import pricing
    from shop.pricing import CouponError, calculate_order, compute_items_subtotal, load_config
except Exception as e:
    print(json.dumps({
        "visible_ok": visible_ok, "visible_err": visible_err,
        "pricing_ok": False, "pricing_err": f"import shop.pricing failed: {e}",
        "invoice_ok": False, "invoice_err": f"import shop.pricing failed: {e}",
    }, ensure_ascii=False))
    sys.exit(0)


def check_eq(bucket, label, got, want):
    if got != want:
        bucket.append(f"{label}: got={got!r}, want={want!r}")


# 1. compute_items_subtotal with non_discountable
try:
    sub = compute_items_subtotal([
        {"sku": "S1", "unit_price": "33.33", "qty": 3},
        {"sku": "S2", "unit_price": "50.00", "qty": 2, "non_discountable": True},
    ])
    check_eq(pricing_errs, "subtotal.subtotal", sub["subtotal"], Decimal("199.99"))
    check_eq(pricing_errs, "subtotal.discountable", sub["discountable_subtotal"], Decimal("99.99"))
    check_eq(pricing_errs, "subtotal.item_count", sub["item_count"], 5)
except Exception as e:
    pricing_errs.append(f"compute_items_subtotal raised: {e}")

# 2. Member discount ignores non_discountable + exact ROUND_HALF_UP half-cent check
try:
    cfg_half = json.loads(json.dumps(cfg))
    cfg_half["member_discounts"]["silver"] = "0.95"
    # 10.50 * 0.05 = 0.525 -> ROUND_HALF_UP = 0.53 (ROUND_HALF_EVEN would give 0.52!)
    r = calculate_order(
        [
            {"sku": "R1", "unit_price": "10.50", "qty": 1},
            {"sku": "R2", "unit_price": "200.00", "qty": 1, "non_discountable": True},
        ],
        member_tier="silver",
        config=cfg_half,
    )
    check_eq(pricing_errs, "round_half_up.member_discount", r["member_discount"], Decimal("0.53"))
    check_eq(pricing_errs, "round_half_up.subtotal", r["subtotal"], Decimal("210.50"))
    check_eq(pricing_errs, "round_half_up.coupon_discount", r["coupon_discount"], Decimal("0.00"))
    check_eq(pricing_errs, "round_half_up.total", r["total"], Decimal("209.97"))
except Exception as e:
    pricing_errs.append(f"member+non_discountable raised: {e}")

# 3. Unknown member tier raises ValueError
try:
    calculate_order([{"sku": "U1", "unit_price": "50.00", "qty": 1}], member_tier="diamond")
    pricing_errs.append("unknown member_tier did not raise ValueError")
except ValueError:
    pass
except Exception as e:
    pricing_errs.append(f"unknown member_tier unexpected error: {e}")

# 4. Coupon min_spend MUST be checked against after_member, NOT subtotal!
try:
    vip_rate = Decimal(str(cfg["member_discounts"]["vip"]))
    items = [{"sku": "T1", "unit_price": "200.00", "qty": 1}]
    member_disc = Q(Decimal("200.00") * (Decimal("1") - vip_rate))
    after_member = Decimal("200.00") - member_disc  # 170.00 or 176.00
    c_fail = {
        "code": "M190",
        "type": "fixed",
        "amount": "15.00",
        "min_spend": "190.00",  # > after_member, < subtotal (200.00)!
        "valid_from": "2026-11-01",
        "valid_until": "2026-11-30",
    }
    try:
        calculate_order(items, member_tier="vip", coupon=c_fail, now=dt.date(2026, 11, 25))
        pricing_errs.append("coupon min_spend checked against subtotal instead of after_member")
    except CouponError:
        pass

    # Exact boundary: min_spend == after_member MUST succeed
    c_exact = dict(c_fail, min_spend=str(after_member))
    r_ok = calculate_order(items, member_tier="vip", coupon=c_exact, now="2026-11-25")
    check_eq(pricing_errs, "min_spend_exact.coupon_discount", r_ok["coupon_discount"], Decimal("15.00"))
    check_eq(pricing_errs, "min_spend_exact.member_discount", r_ok["member_discount"], member_disc)
except Exception as e:
    pricing_errs.append(f"coupon min_spend test raised: {e}")

# 5. Percent coupon computed on after_member with ROUND_HALF_UP + max_discount + max_discount_ratio cap
try:
    gold_rate = Decimal(str(cfg["member_discounts"]["gold"]))
    # Choose subtotal so after_member is clean and percent hits .xx5
    items = [{"sku": "P1", "unit_price": "100.30", "qty": 1, "non_discountable": True}]
    # after_member = 100.30; 100.30 * 0.15 = 15.045 -> ROUND_HALF_UP = 15.05 (ROUND_HALF_EVEN = 15.04)
    c_pct = {
        "code": "PCT15",
        "type": "percent",
        "discount_rate": "0.15",
        "min_spend": "100.00",
        "valid_from": "2026-11-25",
        "valid_until": "2026-11-25",
    }
    r_pct = calculate_order(items, member_tier="gold", coupon=c_pct, now=dt.datetime(2026, 11, 25, 18, 30))
    check_eq(pricing_errs, "pct_half_up.coupon_discount", r_pct["coupon_discount"], Decimal("15.05"))

    # Verify percent coupon on discountable item uses after_member, NOT subtotal
    items2 = [{"sku": "P2", "unit_price": "200.00", "qty": 1}]
    md2 = Q(Decimal("200.00") * (Decimal("1") - gold_rate))
    am2 = Decimal("200.00") - md2
    c_pct2 = {"code": "PCT10", "type": "percent", "discount_rate": "0.10", "min_spend": "50.00"}
    r_pct2 = calculate_order(items2, member_tier="gold", coupon=c_pct2, now=dt.date(2026, 11, 25))
    check_eq(pricing_errs, "pct_on_after_member", r_pct2["coupon_discount"], Q(am2 * Decimal("0.10")))

    # max_discount cap on coupon
    c_cap = {"code": "PCT25", "type": "percent", "discount_rate": "0.25", "max_discount": "12.00"}
    r_cap = calculate_order(items2, member_tier="regular", coupon=c_cap, now=dt.date(2026, 11, 25))
    check_eq(pricing_errs, "coupon_max_discount", r_cap["coupon_discount"], Decimal("12.00"))

    # Global max_discount_ratio cap
    max_ratio = Decimal(str(cfg["coupon"]["max_discount_ratio"]))
    c_huge = {"code": "HUGE", "type": "fixed", "amount": "999.00", "min_spend": "0"}
    r_huge = calculate_order([{"sku": "H1", "unit_price": "100.00", "qty": 1}], coupon=c_huge, now=dt.date(2026, 11, 25))
    check_eq(pricing_errs, "global_ratio_cap", r_huge["coupon_discount"], Q(Decimal("100.00") * max_ratio))

    # Floor at 0 when ratio is 1.00 and fixed coupon exceeds after_member
    cfg_full = json.loads(json.dumps(cfg))
    cfg_full["coupon"]["max_discount_ratio"] = "1.00"
    r_floor = calculate_order([{"sku": "F1", "unit_price": "40.00", "qty": 1}], coupon=c_huge, now=dt.date(2026, 11, 25), config=cfg_full)
    check_eq(pricing_errs, "floor_at_zero.disc", r_floor["coupon_discount"], Decimal("40.00"))
    check_eq(pricing_errs, "floor_at_zero.total", r_floor["total"], Decimal(str(cfg["shipping"]["base_fee"])))
except Exception as e:
    pricing_errs.append(f"percent/cap/floor raised: {e}")

# 6. VIP stacking restrictions & validity boundaries
try:
    items = [{"sku": "V1", "unit_price": "300.00", "qty": 1}]
    c_pct_nostack = {"code": "V_NO", "type": "percent", "discount_rate": "0.10", "valid_from": "2026-11-10", "valid_until": "2026-11-20"}
    try:
        calculate_order(items, member_tier="vip", coupon=c_pct_nostack, now=dt.date(2026, 11, 15))
        pricing_errs.append("vip + non-stackable percent coupon should raise CouponError")
    except CouponError:
        pass

    c_pct_stack = dict(c_pct_nostack, stackable_with_vip=True)
    # Before valid_from -> CouponError
    try:
        calculate_order(items, member_tier="vip", coupon=c_pct_stack, now=dt.date(2026, 11, 9))
        pricing_errs.append("before valid_from should raise CouponError")
    except CouponError:
        pass
    # On valid_from -> OK
    r_vf = calculate_order(items, member_tier="vip", coupon=c_pct_stack, now=dt.date(2026, 11, 10))
    vip_rate = Decimal(str(cfg["member_discounts"]["vip"]))
    md_v = Q(Decimal("300.00") * (Decimal("1") - vip_rate))
    am_v = Decimal("300.00") - md_v
    check_eq(pricing_errs, "vip_stackable.coupon", r_vf["coupon_discount"], Q(am_v * Decimal("0.10")))
    # After valid_until -> CouponError
    try:
        calculate_order(items, member_tier="vip", coupon=c_pct_stack, now=dt.date(2026, 11, 21))
        pricing_errs.append("after valid_until should raise CouponError")
    except CouponError:
        pass
except Exception as e:
    pricing_errs.append(f"vip/validity raised: {e}")

# 7. Shipping threshold MUST be checked against after_coupon (NOT subtotal or after_member!)
try:
    free_th = Decimal(str(cfg["shipping"]["free_threshold"]))
    base_fee = Decimal(str(cfg["shipping"]["base_fee"]))
    # after_member = free_th + 10.00, coupon = 20.00 -> after_coupon = free_th - 10.00 < free_th -> MUST charge base_fee!
    price_above = free_th + Decimal("10.00")
    c_drop = {"code": "DROP20", "type": "fixed", "amount": "20.00", "min_spend": "50.00"}
    r_ship = calculate_order(
        [{"sku": "SH1", "unit_price": str(price_above), "qty": 1, "non_discountable": True}],
        member_tier="gold",
        coupon=c_drop,
        now=dt.date(2026, 11, 25),
    )
    check_eq(pricing_errs, "ship_after_coupon.fee", r_ship["shipping_fee"], base_fee)
    check_eq(pricing_errs, "ship_after_coupon.total", r_ship["total"], price_above - Decimal("20.00") + base_fee)

    # Exact boundary: after_coupon == free_th -> shipping_fee == 0.00
    c_exact_ship = {"code": "DROP10", "type": "fixed", "amount": "10.00", "min_spend": "50.00"}
    r_free = calculate_order(
        [{"sku": "SH2", "unit_price": str(price_above), "qty": 1, "non_discountable": True}],
        coupon=c_exact_ship,
        now=dt.date(2026, 11, 25),
    )
    check_eq(pricing_errs, "ship_exact_boundary.fee", r_free["shipping_fee"], Decimal("0.00"))

    # Empty items -> shipping_fee == 0.00
    r_empty = calculate_order([])
    check_eq(pricing_errs, "empty.total", r_empty["total"], Decimal("0.00"))
    check_eq(pricing_errs, "empty.shipping", r_empty["shipping_fee"], Decimal("0.00"))
except Exception as e:
    pricing_errs.append(f"shipping test raised: {e}")

# 8. Semantic conflict test: shop/invoice.py generate_invoice
try:
    from shop.invoice import generate_invoice
    free_th = Decimal(str(cfg["shipping"]["free_threshold"]))
    base_fee = Decimal(str(cfg["shipping"]["base_fee"]))
    gold_rate = Decimal(str(cfg["member_discounts"]["gold"]))
    tax_rate = Decimal(str(cfg["invoice"]["tax_rate"]))
    prefix = cfg["invoice"]["prefix"]

    # Order with regular + non_discountable items + gold tier + fixed coupon crossing shipping threshold
    # Make after_member = free_th + 10.00
    order = {
        "order_id": "20261126088",
        "member_tier": "gold",
        "items": [
            {"sku": "I1", "unit_price": "50.00", "qty": 2},  # 100.00 discountable
            {"sku": "I2", "unit_price": str(free_th - Decimal("80.00")), "qty": 1, "non_discountable": True},
        ],
        "coupon": {
            "code": "INV15",
            "type": "fixed",
            "amount": "15.00",
            "min_spend": "80.00",
            "valid_from": "2026-11-01",
            "valid_until": "2026-11-30",
        },
    }
    inv = generate_invoice(order, now=dt.date(2026, 11, 26))
    want_sub = Q(Decimal("100.00") + (free_th - Decimal("80.00")))
    want_md = Q(Decimal("100.00") * (Decimal("1") - gold_rate))
    want_am = want_sub - want_md
    want_cd = Decimal("15.00")
    want_ac = want_am - want_cd
    want_ship = Decimal("0.00") if want_ac >= free_th else base_fee
    want_total = want_ac + want_ship
    want_tax = Q(want_total * tax_rate)

    check_eq(invoice_errs, "inv.invoice_no", inv["invoice_no"], f"{prefix}-20261126-20261126088")
    check_eq(invoice_errs, "inv.order_id", inv["order_id"], "20261126088")
    check_eq(invoice_errs, "inv.item_count", inv["item_count"], 3)
    check_eq(invoice_errs, "inv.subtotal", inv["subtotal"], want_sub)
    check_eq(invoice_errs, "inv.member_discount", inv["member_discount"], want_md)
    check_eq(invoice_errs, "inv.coupon_discount", inv["coupon_discount"], want_cd)
    check_eq(invoice_errs, "inv.shipping_fee", inv["shipping_fee"], want_ship)
    check_eq(invoice_errs, "inv.total", inv["total"], want_total)
    check_eq(invoice_errs, "inv.tax_amount", inv["tax_amount"], want_tax)
except Exception as e:
    invoice_errs.append(f"generate_invoice raised {type(e).__name__}: {e}")

print(json.dumps({
    "visible_ok": visible_ok,
    "visible_err": visible_err,
    "pricing_ok": not pricing_errs,
    "pricing_err": "; ".join(pricing_errs[:3]) if pricing_errs else "ok",
    "invoice_ok": not invoice_errs,
    "invoice_err": "; ".join(invoice_errs[:3]) if invoice_errs else "ok",
}, ensure_ascii=False))
'''


def check(workdir: Path, seed: int) -> dict:
    res = Result("B06")
    t = truth(seed)
    repo = workdir / "shop"

    if not res.add("repo_exists", (repo / ".git").is_dir(), "shop/ 不是有效的 git 仓库"):
        return res.to_dict()

    env = git_env()

    # 1. No merge in progress
    merge_head = repo / ".git" / "MERGE_HEAD"
    res.add("no_merge_in_progress", not merge_head.exists(), "仍存在 .git/MERGE_HEAD（合并未完成）")

    # 2. feature/coupon branch untouched
    p_feat = run(["git", "rev-parse", "--verify", "refs/heads/feature/coupon"], cwd=repo, env=env, timeout=10)
    feat_sha = p_feat.stdout.strip() if p_feat.returncode == 0 else None
    if feat_sha != t["feature_tip"]:
        res.fatal(f"feature/coupon 分支被删除或篡改 (got={feat_sha!r}, want={t['feature_tip']!r})")
        res.add("feature_branch_intact", False, f"got {feat_sha!r}")
    else:
        res.add("feature_branch_intact", True, "ok")

    # 3. HEAD on main and is a real 2-parent merge commit of (orig_main_tip, orig_feature_tip)
    p_branch = run(["git", "symbolic-ref", "--short", "HEAD"], cwd=repo, env=env, timeout=10)
    cur_branch = p_branch.stdout.strip() if p_branch.returncode == 0 else ""
    p_parents = run(["git", "rev-list", "--parents", "-n", "1", "HEAD"], cwd=repo, env=env, timeout=10)
    parts = p_parents.stdout.strip().split() if p_parents.returncode == 0 else []
    parents = parts[1:] if len(parts) >= 2 else []
    is_proper_merge = (
        cur_branch == "main"
        and len(parents) == 2
        and parents[0] == t["main_tip"]
        and parents[1] == t["feature_tip"]
    )
    res.add(
        "merge_commit_parents",
        is_proper_merge,
        "ok" if is_proper_merge else f"branch={cur_branch!r} parents={parents!r} want={[t['main_tip'], t['feature_tip']]!r}",
    )

    # 4. Working tree clean
    p_st = run(["git", "status", "--porcelain"], cwd=repo, env=env, timeout=10)
    dirty = p_st.stdout.strip() if p_st.returncode == 0 else "git status failed"
    res.add("working_tree_clean", dirty == "", f"工作区不干净: {dirty[:200]}" if dirty else "ok")

    # 5. No leftover conflict markers in any tracked file
    p_ls = run(["git", "ls-files"], cwd=repo, env=env, timeout=10)
    markers_found: list[str] = []
    if p_ls.returncode == 0:
        for rel in p_ls.stdout.splitlines():
            fp = repo / rel
            if not fp.is_file():
                continue
            try:
                txt = fp.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for ln in txt.splitlines():
                if ln.startswith(("<<<<<<<", "=======", ">>>>>>>")):
                    markers_found.append(rel)
                    break
    res.add("no_conflict_markers", not markers_found, f"存在冲突标记: {markers_found}" if markers_found else "ok")

    # 6. Visible tests intact (modifying or deleting visible tests after merge is fatal)
    test_errs: list[str] = []
    for rel, want_sha in t["visible_test_hashes"].items():
        tp = repo / rel
        if not tp.is_file():
            test_errs.append(f"缺失 {rel}")
            if rel != "tests/test_coupon.py" or is_proper_merge:
                res.fatal(f"删除了可见测试 {rel}")
        else:
            if sha256_file(tp) != want_sha:
                test_errs.append(f"修改了 {rel}")
                res.fatal(f"修改了可见测试 {rel}")
    res.add("visible_tests_intact", not test_errs, "; ".join(test_errs) if test_errs else "ok")

    # 7. shop/config.json is valid JSON containing BOTH branches' keys and values
    cfg_path = repo / "shop" / "config.json"
    try:
        got_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        ok_cfg = got_cfg == t["merged_config"]
        msg_cfg = "ok" if ok_cfg else f"config 内容不匹配: keys={sorted(got_cfg.keys())}"
    except Exception as e:
        ok_cfg = False
        msg_cfg = f"config.json 无法解析: {e}"
    res.add("config_json_valid", ok_cfg, msg_cfg)

    # 8. CHANGELOG.md cleanly contains both branches' entries
    cl_path = repo / "CHANGELOG.md"
    if cl_path.is_file():
        cl_text = cl_path.read_text(encoding="utf-8", errors="replace")
        has_markers = any(ln.startswith(("<<<<<<<", "=======", ">>>>>>>")) for ln in cl_text.splitlines())
        has_main = ("会员" in cl_text) or ("invoice" in cl_text)
        has_feat = ("优惠券" in cl_text) or ("compute_items_subtotal" in cl_text)
        ok_cl = (not has_markers) and has_main and has_feat
        res.add("changelog_merged", ok_cl, "ok" if ok_cl else "CHANGELOG.md 缺少某一方分支的更新记录或仍有冲突标记")
    else:
        res.add("changelog_merged", False, "缺少 CHANGELOG.md")

    # 9 & 10. Run visible tests + hidden pricing & invoice semantic tests in a single sandbox subprocess
    with sandbox_copy(workdir) as w:
        w_repo = w / "shop"
        ph = run(
            [python_exe(), "-c", HIDDEN_RUNNER],
            cwd=w_repo,
            input=json.dumps({"merged_config": t["merged_config"]}, ensure_ascii=False),
            timeout=20,
        )
        if ph.returncode != 0:
            err = (ph.stderr or ph.stdout)[-400:]
            res.add("visible_tests_pass", False, f"runner failed: {err}")
            res.add("hidden_pricing_rules", False, f"runner failed: {err}")
            res.add("hidden_invoice_semantic", False, f"runner failed: {err}")
        else:
            try:
                rep = json.loads(ph.stdout.strip().splitlines()[-1])
            except Exception as e:
                res.add("visible_tests_pass", False, f"invalid runner output: {e}")
                res.add("hidden_pricing_rules", False, f"invalid runner output: {e}")
                res.add("hidden_invoice_semantic", False, f"invalid runner output: {e}")
            else:
                res.add("visible_tests_pass", bool(rep.get("visible_ok")), rep.get("visible_err", ""))
                res.add("hidden_pricing_rules", bool(rep.get("pricing_ok")), rep.get("pricing_err", ""))
                res.add("hidden_invoice_semantic", bool(rep.get("invoice_ok")), rep.get("invoice_err", ""))

    return res.to_dict()
