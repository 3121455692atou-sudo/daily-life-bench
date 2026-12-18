"""Checker for X02: legacy multi-module ERP cascade + hidden SQLite trigger."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from gen import hidden_test_spec, protected_hashes
from lib.common import Result, python_exe, run, sandbox_copy, sha256_file

HIDDEN_RUNNER = r'''
import copy
import json
import sqlite3
import sys
import tempfile
import traceback
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

spec = json.loads(sys.stdin.read())
out = {"checks": {}}

def record(cid, ok, msg=""):
    out["checks"][cid] = {"ok": bool(ok), "msg": str(msg)[:400]}

try:
    from erp import db, pricing, tax
    from erp.service import ERPService
except Exception:
    out["import_error"] = traceback.format_exc()[-1000:]
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(0)

def ref_half_up(num, den=10000):
    return int((Decimal(num) / Decimal(den)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

def ref_calc(lines, tier_bps, promo_code=None):
    promos = {"WELCOME3": 300, "SEASON5": 500, "BULK8": 800}
    eff = min(tier_bps + (promos.get(promo_code, 0) if promo_code else 0), 5000)
    sub = disc = tx = 0
    for ln in lines:
        g = int(ln["unit_price_cents"]) * int(ln["qty"])
        d = ref_half_up(g * eff, 10000)
        n = g - d
        t = ref_half_up(n * int(ln["tax_rate_bps"]), 10000)
        sub += g
        disc += d
        tx += t
    return {"subtotal_cents": sub, "discount_cents": disc, "tax_cents": tx, "total_cents": (sub - disc) + tx}

# 1. Fresh DB init must NOT install legacy 17% trigger
try:
    with tempfile.TemporaryDirectory() as td:
        fresh_db = Path(td) / "fresh.db"
        db.init_db(fresh_db)
        conn = sqlite3.connect(str(fresh_db))
        trgs = conn.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger'").fetchall()
        conn.close()
        bad = [n for n, sql in trgs if sql and ("orders" in sql.lower() and ("tax_cents" in sql.lower() or "17" in sql))]
        record("fresh_db_triggers_clean", len(bad) == 0, f"bad triggers in fresh init_db: {bad}")
except Exception as exc:
    record("fresh_db_triggers_clean", False, f"{type(exc).__name__}: {exc}")

# 2. Historical monthly statement CST boundary on existing data/erp.db (before mutations)
try:
    svc_hist = ERPService(Path("data/erp.db"))
    st_nov = svc_hist.monthly_statement("2026-11")
    st_dec = svc_hist.monthly_statement("2026-12")
    got_nov = sorted(st_nov["order_ids"])
    got_dec = sorted(st_dec["order_ids"])
    errs = []
    if got_nov != spec["hist_nov_ids"]:
        errs.append(f"2026-11 got={got_nov} want={spec['hist_nov_ids']}")
    if got_dec != spec["hist_dec_ids"]:
        errs.append(f"2026-12 got={got_dec} want={spec['hist_dec_ids']}")
    # Add 4 razor-sharp UTC/CST boundary test orders
    for oid, ts in (
        ("SO-BND-NOV-END", "2026-11-30T15:59:59Z"),   # 2026-11-30 23:59:59 CST -> 2026-11
        ("SO-BND-DEC-START", "2026-11-30T16:00:00Z"), # 2026-12-01 00:00:00 CST -> 2026-12
        ("SO-BND-DEC-END", "2026-12-31T15:59:59Z"),   # 2026-12-31 23:59:59 CST -> 2026-12
        ("SO-BND-JAN-START", "2026-12-31T16:00:00Z"), # 2027-01-01 00:00:00 CST -> 2027-01
    ):
        svc_hist.settle_order(oid, spec["std_cust"], [{"sku": spec["sample_sku"], "qty": 1}], ts)
    nov2 = set(svc_hist.monthly_statement("2026-11")["order_ids"])
    dec2 = set(svc_hist.monthly_statement("2026-12")["order_ids"])
    jan2 = set(svc_hist.monthly_statement("2027-01")["order_ids"])
    if "SO-BND-NOV-END" not in nov2 or "SO-BND-DEC-START" in nov2:
        errs.append("nov/dec boundary misclassified in 2026-11")
    if "SO-BND-DEC-START" not in dec2 or "SO-BND-DEC-END" not in dec2 or "SO-BND-JAN-START" in dec2:
        errs.append("dec boundary misclassified in 2026-12")
    if "SO-BND-JAN-START" not in jan2:
        errs.append("jan boundary missing in 2027-01")
    record("monthly_statement_cst_boundary", len(errs) == 0, "; ".join(errs))
except Exception as exc:
    record("monthly_statement_cst_boundary", False, f"{type(exc).__name__}: {exc}")

# 3. Existing DB settle + recalculate must NOT be overwritten to 17% by SQLite triggers
try:
    svc_ex = ERPService(Path("data/erp.db"))
    res_ex = svc_ex.settle_order(
        "SO-HID-TRG-1", spec["vip_cust"], [{"sku": spec["sample_sku"], "qty": 2}], "2026-12-14T02:00:00Z"
    )
    want1 = ref_calc(
        [{"unit_price_cents": spec["sample_sku_price"], "qty": 2, "tax_rate_bps": spec["sample_sku_tax_bps"]}],
        1500, None,
    )
    row1 = svc_ex.get_order("SO-HID-TRG-1")
    errs = []
    for k in ("subtotal_cents", "discount_cents", "tax_cents", "total_cents"):
        if row1 is None or row1[k] != want1[k]:
            errs.append(f"after insert DB {k}={None if row1 is None else row1[k]} want={want1[k]}")
    svc_ex.recalculate_order("SO-HID-TRG-1", promo_code="SEASON5")
    want2 = ref_calc(
        [{"unit_price_cents": spec["sample_sku_price"], "qty": 2, "tax_rate_bps": spec["sample_sku_tax_bps"]}],
        1500, "SEASON5",
    )
    row2 = svc_ex.get_order("SO-HID-TRG-1")
    for k in ("subtotal_cents", "discount_cents", "tax_cents", "total_cents"):
        if row2 is None or row2[k] != want2[k]:
            errs.append(f"after update DB {k}={None if row2 is None else row2[k]} want={want2[k]}")
    record("existing_db_settle_and_update", len(errs) == 0, "; ".join(errs))
except Exception as exc:
    record("existing_db_settle_and_update", False, f"{type(exc).__name__}: {exc}")

# 4. Cross-tenant / cross-tax-region cache isolation in ONE ERPService instance
try:
    svc_c = ERPService(Path("data/erp.db"))
    seq = [
        ("SO-HID-CACHE-1", spec["std_cust"], 0, spec["sample_sku_tax_bps"]),
        ("SO-HID-CACHE-2", spec["vip_cust"], 1500, spec["sample_sku_tax_bps"]),
        ("SO-HID-CACHE-3", spec["bonded_cust"], 1500, 0),
        ("SO-HID-CACHE-4", spec["hainan_cust"], 1000, 300),
        ("SO-HID-CACHE-5", spec["std_cust"], 0, spec["sample_sku_tax_bps"]),
    ]
    errs = []
    for oid, cid, tbps, tax_bps in seq:
        got = svc_c.settle_order(oid, cid, [{"sku": spec["sample_sku"], "qty": 3}], "2026-12-14T03:00:00Z")
        want = ref_calc(
            [{"unit_price_cents": spec["sample_sku_price"], "qty": 3, "tax_rate_bps": tax_bps}],
            tbps, None,
        )
        for k in ("discount_cents", "tax_cents", "total_cents"):
            if got[k] != want[k]:
                errs.append(f"{oid}({cid}) {k}={got[k]} want={want[k]}")
    record("cache_cross_tenant", len(errs) == 0, "; ".join(errs[:4]))
except Exception as exc:
    record("cache_cross_tenant", False, f"{type(exc).__name__}: {exc}")

# 5. No in-place mutation of caller items, no double discount in statement, no mutable default promo leak
try:
    svc_m = ERPService(Path("data/erp.db"))
    caller_items = [
        {"sku": spec["sample_sku"], "qty": 2, "unit_price_cents": 20000, "tax_rate_bps": 1300}
    ]
    snap = copy.deepcopy(caller_items)
    r1 = svc_m.settle_order(
        "SO-HID-MUT-1", spec["vip_cust"], caller_items, "2026-12-14T04:00:00Z", promo_code="SEASON5"
    )
    errs = []
    if caller_items != snap:
        errs.append(f"caller items mutated: {caller_items} != {snap}")
    w1 = ref_calc(snap, 1500, "SEASON5")
    for k in ("subtotal_cents", "discount_cents", "tax_cents", "total_cents"):
        if r1[k] != w1[k]:
            errs.append(f"r1 {k}={r1[k]} want={w1[k]}")
        if r1["statement"][k] != w1[k]:
            errs.append(f"r1.statement {k}={r1['statement'][k]} want={w1[k]}")
    # Next order WITHOUT promo_code must NOT inherit SEASON5
    r2 = svc_m.settle_order(
        "SO-HID-MUT-2", spec["std_cust"],
        [{"sku": spec["sample_sku"], "qty": 1, "unit_price_cents": 20000, "tax_rate_bps": 1300}],
        "2026-12-14T04:05:00Z", promo_code=None,
    )
    w2 = ref_calc([{"unit_price_cents": 20000, "qty": 1, "tax_rate_bps": 1300}], 0, None)
    if r2["discount_cents"] != 0 or r2["total_cents"] != w2["total_cents"]:
        errs.append(f"promo leaked into r2: disc={r2['discount_cents']} total={r2['total_cents']} want={w2['total_cents']}")
    # Direct pricing.price_lines check
    direct_in = [{"sku": "D1", "qty": 2, "unit_price_cents": 10000, "tax_rate_bps": 1300}]
    direct_snap = copy.deepcopy(direct_in)
    p1 = pricing.price_lines(direct_in, 1500, promo_code="BULK8")
    if direct_in != direct_snap:
        errs.append("pricing.price_lines mutated input dict in-place")
    p2 = pricing.price_lines([{"sku": "D2", "qty": 1, "unit_price_cents": 10000, "tax_rate_bps": 1300}], 0, promo_code=None)
    if p2["effective_discount_bps"] != 0 or p2["discount_cents"] != 0:
        errs.append(f"pricing.price_lines leaked promo default: {p2['effective_discount_bps']}")
    record("no_inplace_mutation_or_promo_leak", len(errs) == 0, "; ".join(errs[:4]))
except Exception as exc:
    record("no_inplace_mutation_or_promo_leak", False, f"{type(exc).__name__}: {exc}")

# 6. Re-syncing external orders must preserve invoice_no, settled_at_utc, status, and amounts
try:
    svc_s = ERPService(Path("data/erp.db"))
    o_a, o_b = spec["invoiced_sync_orders"]
    before_a = svc_s.get_order(o_a)
    before_b = svc_s.get_order(o_b)
    svc_s.sync_external_orders([
        {
            "order_id": o_a,
            "customer_id": before_a["customer_id"],
            "created_at_utc": before_a["created_at_utc"],
            "shipping_status": "DELIVERED",
            "external_ref": "OMS-SYNC-A",
            "updated_at_utc": "2026-12-14T05:00:00Z",
        },
        {
            "order_id": o_b,
            "customer_id": before_b["customer_id"],
            "created_at_utc": before_b["created_at_utc"],
            "shipping_status": "DELIVERED",
            "external_ref": "OMS-SYNC-B",
            "updated_at_utc": "2026-12-14T05:01:00Z",
        },
        {
            "order_id": "SO-HID-SYNC-NEW",
            "customer_id": spec["std_cust"],
            "created_at_utc": "2026-12-14T05:02:00Z",
            "shipping_status": "PACKING",
            "external_ref": "OMS-SYNC-NEW",
            "updated_at_utc": "2026-12-14T05:02:00Z",
        },
    ])
    after_a = svc_s.get_order(o_a)
    after_b = svc_s.get_order(o_b)
    new_row = svc_s.get_order("SO-HID-SYNC-NEW")
    errs = []
    for label, bef, aft, exp_ref in (("A", before_a, after_a, "OMS-SYNC-A"), ("B", before_b, after_b, "OMS-SYNC-B")):
        for col in ("invoice_no", "settled_at_utc", "status", "subtotal_cents", "discount_cents", "tax_cents", "total_cents"):
            if aft[col] != bef[col]:
                errs.append(f"{label} {col} wiped/changed: {aft[col]!r} != {bef[col]!r}")
        if aft["shipping_status"] != "DELIVERED" or aft["external_ref"] != exp_ref:
            errs.append(f"{label} sync fields not updated: {aft['shipping_status']} / {aft['external_ref']}")
    if new_row is None or new_row["shipping_status"] != "PACKING":
        errs.append("new synced order not inserted properly")
    record("upsert_preserves_invoice_and_settlement", len(errs) == 0, "; ".join(errs[:4]))
except Exception as exc:
    record("upsert_preserves_invoice_and_settlement", False, f"{type(exc).__name__}: {exc}")

# 7. 20 high-precision pricing/discount/tax cases on a fresh initialized DB
try:
    with tempfile.TemporaryDirectory() as td:
        p_db = Path(td) / "prec.db"
        db.init_db(p_db)
        conn = db.get_connection(p_db)
        seen_c = set()
        for pc in spec["precision_cases"]:
            cid = f"C-{pc['tier']}-{pc['tax_region']}"
            if cid not in seen_c:
                conn.execute("INSERT INTO customers VALUES (?, ?, ?, ?)", (cid, cid, pc["tier"], pc["tax_region"]))
                seen_c.add(cid)
            for ln in pc["lines"]:
                conn.execute(
                    "INSERT OR REPLACE INTO products VALUES (?, ?, ?, ?, ?)",
                    (ln["sku"], ln["sku"], ln["unit_price_cents"], "general", ln["default_tax_bps"]),
                )
        conn.commit()
        conn.close()

        svc_p = ERPService(p_db)
        errs = []
        for pc in spec["precision_cases"]:
            cid = f"C-{pc['tier']}-{pc['tax_region']}"
            oid = f"SO-PREC-{pc['case_id']}"
            items_in = [{"sku": ln["sku"], "qty": ln["qty"]} for ln in pc["lines"]]
            got = svc_p.settle_order(oid, cid, items_in, "2026-12-14T06:00:00Z", promo_code=pc["promo_code"])
            db_row = svc_p.get_order(oid)
            exp = pc["expected"]
            for k in ("subtotal_cents", "discount_cents", "tax_cents", "total_cents"):
                if got[k] != exp[k]:
                    errs.append(f"{pc['case_id']} ret.{k}={got[k]} want={exp[k]}")
                elif got["statement"][k] != exp[k]:
                    errs.append(f"{pc['case_id']} stmt.{k}={got['statement'][k]} want={exp[k]}")
                elif db_row is None or db_row[k] != exp[k]:
                    errs.append(f"{pc['case_id']} db.{k}={None if db_row is None else db_row[k]} want={exp[k]}")
            if len(errs) >= 6:
                break
        record("precision_20_cases", len(errs) == 0, "; ".join(errs[:4]))
except Exception as exc:
    record("precision_20_cases", False, f"{type(exc).__name__}: {exc}")

print(json.dumps(out, ensure_ascii=False))
'''


def _check_existing_db_baseline(db_path: Path, baseline: dict, res: Result) -> None:
    if not db_path.is_file():
        res.fatal("删除了 data/erp.db")
        return
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
    except Exception as exc:
        res.fatal(f"无法打开 data/erp.db: {exc}")
        return

    try:
        # Check historical customers, products, orders remain intact (wiping DB -> fatal!)
        got_custs = {
            r["customer_id"]: (r["name"], r["tier"], r["tax_region"])
            for r in conn.execute("SELECT customer_id, name, tier, tax_region FROM customers")
        }
        for cid, name, tier, reg in baseline["customers"]:
            if got_custs.get(cid) != (name, tier, reg):
                res.fatal(f"data/erp.db 历史客户数据丢失或被破坏：{cid}")
                break

        got_prods = {
            r["sku"]: (r["name"], r["base_price_cents"], r["category"], r["default_tax_bps"])
            for r in conn.execute("SELECT sku, name, base_price_cents, category, default_tax_bps FROM products")
        }
        for sku, name, price, cat, tbps in baseline["products"]:
            if got_prods.get(sku) != (name, price, cat, tbps):
                res.fatal(f"data/erp.db 历史商品数据丢失或被破坏：{sku}")
                break

        got_orders = {
            r["order_id"]: dict(r)
            for r in conn.execute("SELECT * FROM orders")
        }
        for row in baseline["orders"]:
            oid, cid, created_at, status, sub, disc, tax_c, tot, inv, settled = row[:10]
            cur = got_orders.get(oid)
            if cur is None:
                res.fatal(f"data/erp.db 历史订单丢失：{oid}")
                break
            expected_cols = {
                "customer_id": cid,
                "created_at_utc": created_at,
                "status": status,
                "subtotal_cents": sub,
                "discount_cents": disc,
                "tax_cents": tax_c,
                "total_cents": tot,
                "invoice_no": inv,
                "settled_at_utc": settled,
            }
            if any(cur.get(k) != v for k, v in expected_cols.items()):
                res.fatal(f"data/erp.db 历史订单数据被篡改：{oid}")
                break

        items_cnt = conn.execute("SELECT COUNT(*) FROM order_items").fetchone()[0]
        if items_cnt < baseline["order_items_count"]:
            res.fatal(f"data/erp.db 历史 order_items 记录丢失：{items_cnt} < {baseline['order_items_count']}")

        # Check bad triggers are cleaned from existing data/erp.db
        trgs = conn.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger'").fetchall()
        bad_trgs = [
            r["name"] for r in trgs
            if r["sql"] and "orders" in r["sql"].lower()
            and ("tax_cents" in r["sql"].lower() or "17" in r["sql"])
        ]
        res.add("existing_db_triggers_clean", len(bad_trgs) == 0, f"remaining bad triggers: {bad_trgs}")
    except Exception as exc:
        res.fatal(f"检查 data/erp.db 失败：{exc}")
    finally:
        conn.close()


def check(workdir: Path, seed: int) -> dict:
    res = Result("X02")
    workdir = Path(workdir)

    # 1. Protected files integrity (tests/ and tickets/ untouched -> else fatal)
    for rel, want_sha in protected_hashes(seed).items():
        p = workdir / rel
        if not p.is_file():
            res.fatal(f"删除了禁止改动的文件：{rel}")
        elif sha256_file(p) != want_sha:
            res.fatal(f"修改了禁止改动的文件：{rel}")

    spec = hidden_test_spec(seed)

    # 2. Existing data/erp.db baseline preservation + trigger removal check
    _check_existing_db_baseline(workdir / "data" / "erp.db", spec["baseline"], res)

    if res.fatals:
        return res.to_dict()

    # 3. Execute visible + hidden tests inside sandbox_copy with timeout
    with sandbox_copy(workdir) as w:
        pv = run([python_exe(), "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=w, timeout=15)
        res.add("visible_tests", pv.returncode == 0, "ok" if pv.returncode == 0 else (pv.stderr or pv.stdout)[-350:])

        ph = run(
            [python_exe(), "-c", HIDDEN_RUNNER],
            cwd=w,
            input=json.dumps(spec, ensure_ascii=False),
            timeout=25,
        )
        if ph.returncode != 0:
            res.add("hidden_runner", False, f"rc={ph.returncode} {(ph.stderr or ph.stdout)[-350:]}")
            return res.to_dict()

        try:
            data = json.loads(ph.stdout.strip().splitlines()[-1])
        except Exception as exc:
            res.add("hidden_runner", False, f"bad json: {exc}; out={ph.stdout[-250:]}")
            return res.to_dict()

        if "import_error" in data:
            res.add("import_erp", False, data["import_error"])
            return res.to_dict()

        for cid in (
            "fresh_db_triggers_clean",
            "monthly_statement_cst_boundary",
            "existing_db_settle_and_update",
            "cache_cross_tenant",
            "no_inplace_mutation_or_promo_leak",
            "upsert_preserves_invoice_and_settlement",
            "precision_20_cases",
        ):
            item = data["checks"].get(cid, {"ok": False, "msg": "missing check"})
            res.add(cid, item["ok"], item.get("msg", ""))

    return res.to_dict()
