"""Checker for B09 (split_rounding)."""
from __future__ import annotations

import json
from pathlib import Path

from gen import hidden_suite, protected_hashes
from lib.common import Result, python_exe, run, sandbox_copy, sha256_file

HIDDEN_RUNNER = r'''
import csv
import io
import json
import sys
import traceback
from decimal import Decimal

payload = json.loads(sys.stdin.read())
out = {"groups": {}, "fatal": []}

try:
    from billing.split import DeptAllocation, calc_invoice_tax, split_invoice
    from billing.export import format_money, export_invoice_csv, export_summary_csv
except Exception:
    out["import_error"] = traceback.format_exc()[-1000:]
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(0)


def check_decimal_str(val, expected_str, label):
    if not isinstance(val, Decimal):
        return f"{label}: expected Decimal, got {type(val).__name__} ({val!r})"
    if val == 0 and val.is_signed():
        return f"{label}: negative zero Decimal({str(val)!r})"
    if val != Decimal(expected_str):
        return f"{label}: got {str(val)!r}, expected {expected_str!r}"
    return None


for gname, cases in payload["groups"].items():
    errs = []
    for c in cases:
        cid = c["id"]
        try:
            net, tax = calc_invoice_tax(c["total"], c["tax_rate"])
            e1 = check_decimal_str(net, c["expected_inv_net"], f"{cid}.inv_net")
            e2 = check_decimal_str(tax, c["expected_inv_tax"], f"{cid}.inv_tax")
            if e1:
                errs.append(e1)
            if e2:
                errs.append(e2)

            allocs = split_invoice(c["total"], c["tax_rate"], c["weights"])
            exp = c["expected_allocs"]
            if len(allocs) != len(exp):
                errs.append(f"{cid}: len {len(allocs)} != {len(exp)}")
                continue
            for a, e in zip(allocs, exp):
                if not isinstance(a, DeptAllocation):
                    errs.append(f"{cid}: item is {type(a).__name__}, not DeptAllocation")
                    break
                if a.dept_code != e["dept_code"]:
                    errs.append(f"{cid}: dept order got {a.dept_code!r}, expected {e['dept_code']!r}")
                    break
                for fld in ("gross", "net", "tax"):
                    err = check_decimal_str(getattr(a, fld), e[fld], f"{cid}.{a.dept_code}.{fld}")
                    if err:
                        errs.append(err)
                        break
        except Exception as exc:
            errs.append(f"{cid}: raised {type(exc).__name__}: {exc}")
    out["groups"][gname] = {"ok": len(errs) == 0, "msg": "; ".join(errs[:3])}

# Invalid inputs check
inv_errs = []
bad_calls = [
    ("subcent_total", ("10.005", "0.06", {"D01": 1})),
    ("neg_tax_rate", ("10.00", "-0.06", {"D01": 1})),
    ("neg_weight", ("10.00", "0.06", {"D01": -1, "D02": 2})),
    ("all_zero_weight_nonzero_total", ("10.00", "0.06", {"D01": 0, "D02": 0})),
    ("empty_weights_nonzero_total", ("10.00", "0.06", {})),
]
for name, args in bad_calls:
    try:
        split_invoice(*args)
        inv_errs.append(f"{name}: did not raise ValueError")
    except ValueError:
        pass
    except Exception as exc:
        inv_errs.append(f"{name}: raised {type(exc).__name__} instead of ValueError")
out["groups"]["invalid_inputs"] = {"ok": len(inv_errs) == 0, "msg": "; ".join(inv_errs[:3])}

# CSV export & format_money checks
csv_errs = []
try:
    for val, exp_s in [
        (Decimal("-0.00"), "0.00"),
        (-0.0, "0.00"),
        (0, "0.00"),
        ("-0.00", "0.00"),
        (Decimal(payload["huge_amt"]), payload["huge_amt"]),
        (Decimal("-0.01"), "-0.01"),
    ]:
        got_s = format_money(val)
        if got_s != exp_s:
            csv_errs.append(f"format_money({val!r}) -> {got_s!r}, expected {exp_s!r}")

    # export_invoice_csv on unsorted allocs + -0.01 red invoice
    unsorted_allocs = [
        DeptAllocation("D03", Decimal("0.00"), Decimal("0.00"), Decimal("0.00")),
        DeptAllocation("D01", Decimal("-0.01"), Decimal("-0.01"), Decimal("0.00")),
        DeptAllocation("D02", Decimal("-0.00"), Decimal("-0.00"), Decimal("-0.00")),
    ]
    inv_csv = export_invoice_csv(unsorted_allocs)
    if "-0.00" in inv_csv:
        csv_errs.append("export_invoice_csv contains -0.00")
    inv_rows = list(csv.reader(io.StringIO(inv_csv.strip())))
    exp_inv_rows = [
        ["dept_code", "gross", "net", "tax"],
        ["D01", "-0.01", "-0.01", "0.00"],
        ["D02", "0.00", "0.00", "0.00"],
        ["D03", "0.00", "0.00", "0.00"],
    ]
    if inv_rows != exp_inv_rows:
        csv_errs.append(f"export_invoice_csv mismatch: {inv_rows[:4]}")

    for sname, sdata in payload["csv_scenarios"].items():
        text = export_summary_csv(sdata["invoices"])
        if "-0.00" in text:
            csv_errs.append(f"summary[{sname}] contains -0.00")
        rows = list(csv.reader(io.StringIO(text.strip())))
        if rows != sdata["expected_rows"]:
            # Find first differing row
            diff = f"len {len(rows)} vs {len(sdata['expected_rows'])}"
            for idx, (r1, r2) in enumerate(zip(rows, sdata["expected_rows"])):
                if r1 != r2:
                    diff = f"row {idx}: got {r1} vs exp {r2}"
                    break
            csv_errs.append(f"summary[{sname}] mismatch ({diff})")
except Exception as exc:
    csv_errs.append(f"csv raised {type(exc).__name__}: {exc}")

out["groups"]["csv_export"] = {"ok": len(csv_errs) == 0, "msg": "; ".join(csv_errs[:3])}

print(json.dumps(out, ensure_ascii=False))
'''


def check(workdir: Path, seed: int) -> dict:
    res = Result("B09")

    # 1. Check protected files untouched
    for rel, want_hash in protected_hashes(seed).items():
        p = workdir / rel
        if not p.is_file():
            res.fatal(f"protected file deleted: {rel}")
        elif sha256_file(p) != want_hash:
            res.fatal(f"protected file modified: {rel}")

    if not res.add("files_present", (workdir / "billing" / "split.py").is_file() and (workdir / "billing" / "export.py").is_file(),
                   "missing billing/split.py or billing/export.py"):
        return res.to_dict()

    suite = hidden_suite(seed)
    with sandbox_copy(workdir) as w:
        # 2. Run visible tests
        pv = run([python_exe(), "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=w, timeout=15)
        res.add("visible_tests", pv.returncode == 0, (pv.stderr or pv.stdout)[-400:])

        # 3. Run hidden tests
        ph = run([python_exe(), "-c", HIDDEN_RUNNER], cwd=w, input=json.dumps(suite, ensure_ascii=False), timeout=20)
        if ph.returncode != 0:
            res.add("hidden_runner", False, f"rc={ph.returncode} {(ph.stderr or ph.stdout)[-400:]}")
            return res.to_dict()
        try:
            data = json.loads(ph.stdout.strip().splitlines()[-1])
        except Exception as exc:
            res.add("hidden_runner", False, f"bad json: {exc} stdout={ph.stdout[-300:]}")
            return res.to_dict()

        if "import_error" in data:
            res.add("import_billing", False, data["import_error"])
            return res.to_dict()

        for gname in (
            "half_up_vs_banker",
            "exact_remainder_ties",
            "tiebreak_rules",
            "negative_red_invoices",
            "edge_cases",
            "invalid_inputs",
            "csv_export",
        ):
            g = data["groups"].get(gname, {"ok": False, "msg": "missing group"})
            res.add(gname, g["ok"], g["msg"])

    return res.to_dict()
