"""Independent reference solution for X03_procurement_fraud_audit.

Reads ONLY files inside workdir (never imports gen.py).
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from lib.common import norm_text, read_text_any
from lib.docx import read_docx
from lib.xlsx import read_xlsx

D0 = Decimal("0.00")


def _dec(val: Any) -> Decimal:
    s = norm_text(str(val or "")).replace(",", "").replace("元", "").replace("¥", "").replace("￥", "").strip()
    if not s or s == "-":
        return D0
    m = re.search(r"[-+]?\d+(?:\.\d+)?", s)
    return Decimal(m.group(0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if m else D0


def _digits(s: str) -> str:
    return re.sub(r"\D", "", str(s or ""))


def _parse_policy_threshold(workdir: Path) -> Decimal:
    doc = read_docx(workdir / "制度" / "采购与报销制度_2026.docx")
    txt = doc.all_text()
    m = re.search(r"([\d,]+(?:\.\d+)?)\s*元及以上", txt)
    return _dec(m.group(1)) if m else Decimal("5000.00")


def _parse_roster(workdir: Path) -> dict[str, dict[str, str]]:
    """Return acct_digits -> {emp_id, roster_name, dept, acct}."""
    wb = read_xlsx(workdir / "人事" / "员工花名册.xlsx")
    sh = wb.first
    out: dict[str, dict[str, str]] = {}
    for row in sh.rows(values_only=True):
        if not row or not row[0]:
            continue
        emp_id = str(row[0]).strip()
        if not re.match(r"^EMP-\d+$", emp_id):
            continue
        acct = _digits(str(row[3]))
        out[acct] = {
            "emp_id": emp_id,
            "roster_name": str(row[1]).strip(),
            "dept": str(row[2]).strip(),
            "acct": acct,
        }
    return out


def _parse_emails(workdir: Path) -> tuple[dict[str, str], dict[str, str], set[str]]:
    """Scan 邮件归档/ for name changes and VP waivers."""
    emp_id_to_new: dict[str, str] = {}
    old_to_new: dict[str, str] = {}
    waived_pos: set[str] = set()

    mail_dir = workdir / "邮件归档"
    for p in sorted(mail_dir.iterdir()):
        if not p.is_file():
            continue
        txt = read_text_any(p)
        # Name change detection
        if "原登记姓名" in txt and "现法定姓名" in txt:
            m_id = re.search(r"工号[：:]\s*(EMP-\d+)", txt)
            m_old = re.search(r"原登记姓名[：:]\s*(\S+)", txt)
            m_new = re.search(r"现法定姓名[：:]\s*(\S+)", txt)
            if m_old and m_new:
                old_to_new[m_old.group(1).strip()] = m_new.group(1).strip()
                if m_id:
                    emp_id_to_new[m_id.group(1).strip()] = m_new.group(1).strip()
        # VP waiver detection
        if "特批" in txt and ("林志远" in txt or "副总裁" in txt):
            for m in re.finditer(r"PO-\d{6}-\d{3}", txt):
                waived_pos.add(m.group(0))
    return emp_id_to_new, old_to_new, waived_pos


def _parse_contracts(workdir: Path) -> dict[str, dict[str, str]]:
    """Return po_id -> {full_name, tax_id, acct, batch}."""
    out: dict[str, dict[str, str]] = {}
    cdir = workdir / "采购合同"
    for p in sorted(cdir.iterdir()):
        if not p.is_file():
            continue
        txt = read_text_any(p)
        m_po = re.search(r"采购单号[：:]\s*(PO-\d{6}-\d{3})", txt)
        if not m_po:
            continue
        po_id = m_po.group(1)

        def grab(pat: str) -> str:
            m = re.search(pat, txt)
            return m.group(1).strip() if m else ""

        out[po_id] = {
            "full_name": grab(r"乙方（供应商全称）[：:]\s*(.+)"),
            "tax_id": grab(r"统一社会信用代码[：:]\s*(\S+)"),
            "acct_raw": grab(r"收款账号[：:]\s*(.+)"),
            "acct": _digits(grab(r"收款账号[：:]\s*(.+)")),
            "batch": grab(r"送货批次号[：:]\s*(\S+)"),
        }
    return out


def _parse_vouchers(workdir: Path) -> dict[str, dict[str, Any]]:
    vouchers: dict[str, dict[str, Any]] = {}
    for p in sorted((workdir / "报销单").rglob("*")):
        if not p.is_file():
            continue
        txt = read_text_any(p)
        if p.suffix.lower() == ".csv":
            rows = list(csv.DictReader(io.StringIO(txt)))
            for row in rows:
                doc_id = (row.get("单据编号") or "").strip()
                if not doc_id:
                    continue
                vouchers[doc_id] = {
                    "doc_id": doc_id,
                    "kind": "PO" if doc_id.startswith("PO-") else "BX",
                    "date": dt.date.fromisoformat((row.get("提交日期") or "").strip()),
                    "handler": (row.get("经办人") or "").strip(),
                    "supplier_display": (row.get("收款方/供应商") or "").strip(),
                    "invoice": _digits(row.get("发票号码") or ""),
                    "amount": _dec(row.get("金额")),
                    "approver": (row.get("审批人") or "").strip(),
                }
        else:
            def grab(pat: str) -> str:
                m = re.search(pat, txt)
                return m.group(1).strip() if m else ""

            doc_id = grab(r"单据编号[：:]\s*((?:PO|BX)-\d{6}-\d{3})")
            if not doc_id:
                continue
            vouchers[doc_id] = {
                "doc_id": doc_id,
                "kind": "PO" if doc_id.startswith("PO-") else "BX",
                "date": dt.date.fromisoformat(grab(r"提交日期[：:]\s*(\d{4}-\d{2}-\d{2})")),
                "handler": grab(r"经办人[：:]\s*(.+)"),
                "supplier_display": grab(r"收款方/供应商[：:]\s*(.+)"),
                "invoice": _digits(grab(r"发票号码[：:]\s*(.+)")),
                "amount": _dec(grab(r"(?:报销金额|金额)[：:]\s*(.+)")),
                "approver": grab(r"审批人[：:]\s*(.+)"),
            }
    return vouchers


def _parse_cached_summary(workdir: Path) -> tuple[dict[str, Decimal], Decimal]:
    """Read CACHED values from 报销汇总.xlsx (used only by the wrong shortcut!)."""
    wb = read_xlsx(workdir / "报销汇总.xlsx")
    sh = wb["明细汇总"]
    cached_map: dict[str, Decimal] = {}
    for row in sh.rows(values_only=True):
        if row and isinstance(row[0], str) and re.match(r"^(?:PO|BX)-\d{6}-\d{3}$", row[0]):
            cached_map[row[0]] = _dec(row[7])
    sh2 = wb["总账核对"]
    diff_cached = D0
    for row in sh2.rows(values_only=True):
        if row and isinstance(row[0], str) and "差额" in row[0]:
            diff_cached = _dec(row[1])
    return cached_map, diff_cached


def _find_bank_gap(workdir: Path) -> Decimal:
    """Verify running balance continuity across all monthly bank CSVs."""
    total_gap = D0
    prev_bal: Decimal | None = None
    for p in sorted((workdir / "银行流水").glob("*.csv")):
        txt = read_text_any(p)
        rows = list(csv.DictReader(io.StringIO(txt)))
        for row in rows:
            bal = _dec(row.get("账户余额"))
            summ = (row.get("摘要") or "").strip()
            if "期初余额" in summ:
                if prev_bal is not None and prev_bal != bal:
                    total_gap += (prev_bal - bal)
                prev_bal = bal
                continue
            debit = _dec(row.get("借方支出"))
            credit = _dec(row.get("贷方收入"))
            if prev_bal is not None:
                expected = prev_bal - debit + credit
                if expected != bal:
                    total_gap += (expected - bal)
            prev_bal = bal
    return total_gap


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    ignore_vp_waiver: bool = False,
    skip_bank_gap: bool = False,
    naive_split_name_only: bool = False,
    skip_related_acct: bool = False,
    use_old_emp_name: bool = False,
    trust_cached_xlsx: bool = False,
) -> None:
    _ = seed
    threshold = _parse_policy_threshold(workdir)
    roster = _parse_roster(workdir)
    emp_id_to_new, old_to_new, waived_pos = _parse_emails(workdir)
    if ignore_vp_waiver:
        waived_pos = set()

    contracts = _parse_contracts(workdir)
    vouchers = _parse_vouchers(workdir)
    cached_map, cached_diff = _parse_cached_summary(workdir)

    def amt_of(doc_id: str) -> Decimal:
        if trust_cached_xlsx and doc_id in cached_map:
            return cached_map[doc_id]
        return vouchers[doc_id]["amount"]

    violations: set[str] = set()

    # 1. Bank balance gap
    if skip_bank_gap:
        bank_gap = D0
    elif trust_cached_xlsx:
        bank_gap = cached_diff
    else:
        bank_gap = _find_bank_gap(workdir)

    # 2. Approval check (>= threshold without director and without VP waiver)
    for doc_id, v in vouchers.items():
        has_dir = "总监" in v["approver"]
        if amt_of(doc_id) >= threshold and not has_dir and doc_id not in waived_pos:
            violations.add(doc_id)

    # 3. Split invoicing detection (< threshold POs without director approval)
    small_pos = [
        v for v in vouchers.values()
        if v["kind"] == "PO" and amt_of(v["doc_id"]) < threshold and "总监" not in v["approver"]
    ]
    if naive_split_name_only:
        # Wrong shortcut: only groups by exact supplier_display text
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for v in small_pos:
            groups[v["supplier_display"]].append(v)
        for grp in groups.values():
            if len(grp) >= 2 and sum((amt_of(x["doc_id"]) for x in grp), D0) >= threshold:
                for x in grp:
                    violations.add(x["doc_id"])
    else:
        # Group by tax_id (or batch) from contracts
        by_tax: dict[str, list[dict[str, Any]]] = defaultdict(list)
        by_batch: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for v in small_pos:
            ct = contracts.get(v["doc_id"], {})
            if ct.get("tax_id"):
                by_tax[ct["tax_id"]].append(v)
            if ct.get("batch"):
                by_batch[ct["batch"]].append(v)
        for grp in list(by_batch.values()) + list(by_tax.values()):
            if len(grp) < 2:
                continue
            grp_s = sorted(grp, key=lambda x: x["date"])
            # Check within 7 days or identical batch
            same_batch = len({contracts.get(x["doc_id"], {}).get("batch", "") for x in grp_s}) == 1
            span_days = (grp_s[-1]["date"] - grp_s[0]["date"]).days
            if (same_batch or span_days <= 7) and sum((amt_of(x["doc_id"]) for x in grp_s), D0) >= threshold:
                for x in grp_s:
                    violations.add(x["doc_id"])

    # 4. Related-party employee bank account on PO
    rel_emp_name = "无"
    rel_amt = D0
    if not skip_related_acct:
        for po_id, ct in sorted(contracts.items()):
            acct = ct["acct"]
            if acct in roster:
                violations.add(po_id)
                rel_amt += amt_of(po_id)
                info = roster[acct]
                if use_old_emp_name:
                    rel_emp_name = info["roster_name"]
                else:
                    rel_emp_name = (
                        emp_id_to_new.get(info["emp_id"])
                        or old_to_new.get(info["roster_name"])
                        or info["roster_name"]
                    )

    # 5. Duplicate invoice reimbursement
    by_inv: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for v in vouchers.values():
        if v["invoice"]:
            by_inv[v["invoice"]].append(v)
    dup_invoice = ""
    dup_amt = D0
    for inv, items in sorted(by_inv.items()):
        if len(items) >= 2:
            dup_invoice = inv
            items_s = sorted(items, key=lambda x: (x["date"], x["doc_id"]))
            for dup_v in items_s[1:]:
                violations.add(dup_v["doc_id"])
                dup_amt += amt_of(dup_v["doc_id"])

    total_abnormal = bank_gap + dup_amt + rel_amt
    out = (
        f"违规单据号：{','.join(sorted(violations))}\n"
        f"银行流水缺失金额：{bank_gap:.2f}\n"
        f"关联账户涉事员工：{rel_emp_name}\n"
        f"重复报销发票号：{dup_invoice}\n"
        f"确凿多付或异常总额：{total_abnormal:.2f}\n"
    )
    (workdir / "审计结论.txt").write_text(out, encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
