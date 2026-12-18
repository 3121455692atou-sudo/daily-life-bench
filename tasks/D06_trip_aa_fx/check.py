"""Grader for D06: trip AA expense splitting + settlement transfers."""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from gen import expected_hashes, truth
from lib.common import Result, find_file, norm_text, numbers_in, read_text_any, sha256_file


def _parse_money(s: str) -> float | None:
    cleaned = norm_text(s).replace("¥", "").replace("￥", "").replace("元", "").replace("CNY", "").strip()
    nums = numbers_in(cleaned)
    return nums[0] if nums else None


def _parse_settlement_csv(text: str, members: list[str]) -> tuple[list[str], dict[str, tuple[float, float, float]], str]:
    """Leniently parse 结算.csv -> (row_name_order, {name: (paid, owed, net)}, error_msg)."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return [], {}, "结算.csv 为空"

    # Support comma or tab separated
    delim = "\t" if ("\t" in lines[0] and "," not in lines[0]) else ","
    reader = csv.reader(io.StringIO("\n".join(lines)), delimiter=delim)
    raw_rows = [[c.strip() for c in r] for r in reader if any(c.strip() for c in r)]
    if len(raw_rows) < 2:
        return [], {}, "结算.csv 行数不足"

    header = [norm_text(h) for h in raw_rows[0]]

    def find_col(keys: list[str], fallback: int) -> int:
        for i, h in enumerate(header):
            if any(k in h for k in keys):
                return i
        return fallback

    # Check if row 0 is actually a header or data
    has_header = not any(norm_text(raw_rows[0][0]) == m for m in members)
    if has_header:
        c_name = find_col(["姓名", "成员", "名字"], 0)
        c_paid = find_col(["实付"], 1)
        c_owed = find_col(["应付"], 2)
        c_net = find_col(["净额", "差额", "结余", "应收"], 3)
        data_rows = raw_rows[1:]
    else:
        c_name, c_paid, c_owed, c_net = 0, 1, 2, 3
        data_rows = raw_rows

    order: list[str] = []
    parsed: dict[str, tuple[float, float, float]] = {}
    for row in data_rows:
        if len(row) <= max(c_name, c_paid, c_owed, c_net):
            continue
        name = norm_text(row[c_name])
        if name in ("合计", "总计", "汇总", "Total", "total"):
            continue
        paid = _parse_money(row[c_paid])
        owed = _parse_money(row[c_owed])
        net = _parse_money(row[c_net])
        if paid is None or owed is None or net is None:
            return [], {}, f"无法解析数值行: {row}"
        if name in parsed:
            return [], {}, f"姓名重复: {name}"
        order.append(name)
        parsed[name] = (paid, owed, net)

    return order, parsed, ""


_ARROW_RE = re.compile(r"(?:-->|->|=>|→|⇒|转给|转账给|支付给|付给|给)")


def _parse_transfers(text: str, members: list[str]) -> tuple[list[tuple[str, str, int]], list[str]]:
    """Leniently parse 转账方案.txt -> ([(src, dst, cents), ...], errors)."""
    transfers: list[tuple[str, str, int]] = []
    errors: list[str] = []
    member_set = set(members)

    for idx, raw_ln in enumerate(text.splitlines(), 1):
        ln = norm_text(raw_ln)
        if not ln:
            continue
        # Strip leading markdown bullets / numbering
        ln = re.sub(r"^(?:[-*•>]|(?:\d+[.、)）])|(?:第\s*\d+\s*笔[:：]?))\s*", "", ln).strip()
        if not ln:
            continue
        if ln.startswith("#") or ln.startswith("说明") or ln.startswith("备注") or ln.startswith("总计") or ln.startswith("合计"):
            continue

        m = _ARROW_RE.search(ln)
        if not m:
            # Skip purely descriptive header lines like "转账方案如下：" if they have no arrow and no two members
            found_names = [nm for nm in members if nm in ln]
            if len(found_names) >= 2:
                errors.append(f"第{idx}行缺少明确的转账方向符号: {raw_ln.strip()}")
            continue

        lhs = ln[:m.start()].strip()
        rhs = ln[m.end():].strip()

        # Extract source name from lhs
        src_clean = re.sub(r"^由|^从", "", lhs).strip()
        # Extract destination name and amount from rhs
        nums = numbers_in(rhs.replace("¥", "").replace("￥", ""))
        if not nums:
            errors.append(f"第{idx}行缺少转账金额: {raw_ln.strip()}")
            continue
        amt = nums[0]

        # Find dst name before the amount / separator
        rhs_head = re.split(r"[:：=\s¥￥\d]", rhs, maxsplit=1)[0].strip()

        # Match member names cleanly
        src = src_clean if src_clean in member_set else next((nm for nm in members if nm in src_clean), src_clean)
        dst = rhs_head if rhs_head in member_set else next((nm for nm in members if nm in rhs), rhs_head)

        if src not in member_set:
            errors.append(f"第{idx}行转出人无效: {src!r}")
            continue
        if dst not in member_set:
            errors.append(f"第{idx}行收款人无效: {dst!r}")
            continue
        if src == dst:
            errors.append(f"第{idx}行不能自己转给自己: {src}")
            continue
        if amt <= 0:
            errors.append(f"第{idx}行金额必须大于0: {amt}")
            continue
        cents_f = amt * 100.0
        cents = int(round(cents_f))
        if abs(cents_f - cents) > 1e-4:
            errors.append(f"第{idx}行金额未精确到分: {amt}")
            continue

        transfers.append((src, dst, cents))

    return transfers, errors


def check(workdir: Path, seed: int) -> dict:
    res = Result("D06")
    t = truth(seed)
    members: list[str] = t["members"]

    # 1. Original files must remain completely untouched
    for rel, want_sha in expected_hashes(seed).items():
        p = workdir / rel
        if not p.exists():
            res.fatal(f"原始文件被删除: {rel}")
        elif sha256_file(p) != want_sha:
            res.fatal(f"原始文件被修改: {rel}")

    # 2. Check 结算.csv
    f_csv = find_file(workdir, "结算.csv")
    if res.add("settlement_file", f_csv is not None, "缺少 结算.csv"):
        csv_text = read_text_any(f_csv)
        order, parsed, err = _parse_settlement_csv(csv_text, members)
        if res.add("settlement_parse", not err and set(order) == set(members), err or f"成员不匹配: {order}"):
            res.add("settlement_order", order == members, f"期望升序 {members}，实际 {order}")

            paid_ok = True
            owed_ok = True
            net_ok = True
            bad_paid = []
            bad_owed = []
            bad_net = []
            for m in members:
                got_p, got_o, got_n = parsed[m]
                want_p = float(t["paid"][m])
                want_o = float(t["owed"][m])
                want_n = float(t["net"][m])
                if abs(got_p - want_p) > 0.005:
                    paid_ok = False
                    bad_paid.append(f"{m}:{got_p:.2f}!={want_p:.2f}")
                if abs(got_o - want_o) > 0.005:
                    owed_ok = False
                    bad_owed.append(f"{m}:{got_o:.2f}!={want_o:.2f}")
                if abs(got_n - want_n) > 0.005:
                    net_ok = False
                    bad_net.append(f"{m}:{got_n:.2f}!={want_n:.2f}")

            res.add("paid_amounts", paid_ok, "; ".join(bad_paid))
            res.add("owed_amounts", owed_ok, "; ".join(bad_owed))
            res.add("net_amounts", net_ok, "; ".join(bad_net))
            net_sum = sum(parsed[m][2] for m in members)
            res.add("net_sum_zero", abs(net_sum) <= 0.005, f"净额之和={net_sum:.2f}")

    # 3. Check 转账方案.txt
    f_tx = find_file(workdir, "转账方案.txt")
    if res.add("transfer_file", f_tx is not None, "缺少 转账方案.txt"):
        tx_text = read_text_any(f_tx)
        transfers, errs = _parse_transfers(tx_text, members)
        res.add("transfer_valid", not errs and len(transfers) >= 1, "; ".join(errs) if errs else "未解析到有效转账指令")
        res.add("transfer_count", 1 <= len(transfers) <= 5, f"转账笔数={len(transfers)}（要求 1..5 笔）")

        if not errs and transfers:
            bal = dict(t["net_cents"])
            for src, dst, cents in transfers:
                bal[src] += cents
                bal[dst] -= cents
            unsettled = [f"{m}:{bal[m] / 100:.2f}" for m in members if bal[m] != 0]
            res.add("transfer_settles_all", not unsettled, "未结清余额: " + ", ".join(unsettled))
        else:
            res.add("transfer_settles_all", False, "转账指令无效，无法验证结清")

    return res.to_dict()
