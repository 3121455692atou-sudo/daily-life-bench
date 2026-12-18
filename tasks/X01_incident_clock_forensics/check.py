"""Checker for X01: multi-host clock drift & duplicate-charge production forensics."""
from __future__ import annotations

import re
from pathlib import Path

from gen import expected_original_hashes, truth
from lib.common import (
    Result,
    find_file,
    labeled_value,
    norm_text,
    numbers_in,
    read_text_any,
    sha256_file,
)

VALID_COMPONENTS = ("distributed_lock", "redis_oom", "nginx_retry", "db_deadlock")
ORDER_RE = re.compile(r"ORD\d{8}-\d+")


def _extract_signed_drift(text: str) -> float | None:
    """Extract signed drift seconds without stripping a leading '-' sign after ':'."""
    for starts_only in (True, False):
        for lab in ("时钟偏移秒数", "偏移秒数", "时钟偏移"):
            lab_n = norm_text(lab)
            for raw in text.splitlines():
                ln = re.sub(r"^[\s\-*#>|`]+|^\d+[.、)]\s*", "", norm_text(raw))
                i = ln.find(lab_n)
                if i == 0 or (i > 0 and not starts_only):
                    rest = ln[i + len(lab_n):]
                    rest = re.sub(r"^[\s:：=|*`]+", "", rest)
                    rest = re.sub(r"^[—\-]\s+(?=[+\-\d])", "", rest)
                    nums = numbers_in(rest)
                    if nums:
                        return nums[0]
    return None


def _extract_orders_field(text: str) -> list[str]:
    v = labeled_value(text, ["净多扣订单列表", "多扣订单列表", "净多扣订单", "订单列表"])
    if v:
        found = ORDER_RE.findall(norm_text(v))
        if found:
            return found
    # Fallback: orders might be listed on lines immediately after the label
    lines = text.splitlines()
    for idx, raw in enumerate(lines):
        ln = norm_text(raw)
        if any(k in ln for k in ("净多扣订单列表", "多扣订单列表", "净多扣订单", "订单列表")):
            collected: list[str] = ORDER_RE.findall(ln)
            for nxt in lines[idx + 1:]:
                n = norm_text(nxt)
                if any(stop in n for stop in ("净多扣总金额", "多扣总金额", "总金额", "时钟异常", "时钟偏移", "真实根因")):
                    break
                collected.extend(ORDER_RE.findall(n))
            if collected:
                return collected
    return []


def check(workdir: Path, seed: int) -> dict:
    res = Result("X01")
    workdir = Path(workdir)

    # 1. Original files must be completely untouched (collateral damage -> fatal)
    orig = expected_original_hashes(seed)
    for rel, want_sha in orig.items():
        p = workdir / rel
        if not p.is_file():
            res.fatal(f"删除了原始文件：{rel}")
        elif sha256_file(p) != want_sha:
            res.fatal(f"修改了原始文件：{rel}")

    t = truth(seed)
    f = find_file(workdir, "事故报告.txt")
    if not res.add("report_file", f is not None, "缺少 事故报告.txt"):
        return res.to_dict()
    text = read_text_any(f)

    # 2. Drifted node name
    v_node = labeled_value(text, ["时钟异常节点", "异常节点"]) or ""
    m_node = re.search(r"worker-[a-z0-9-]+", norm_text(v_node).lower())
    got_node = m_node.group(0) if m_node else None
    res.add("drifted_node", got_node == t["drifted_node"], f"got {got_node!r}, want {t['drifted_node']!r}")

    # 3. Signed clock drift seconds (tolerance +/- 3s)
    got_drift = _extract_signed_drift(text)
    drift_ok = (
        got_drift is not None
        and abs(got_drift - t["drift_sec"]) <= 3.0
        and (got_drift > 0) == (t["drift_sec"] > 0)
    )
    res.add("clock_drift_sec", drift_ok, f"got {got_drift!r}, want {t['drift_sec']:+d}")

    # 4. Root cause component (must uniquely select distributed_lock)
    v_rc = norm_text(labeled_value(text, ["真实根因组件", "根因组件", "真实根因"]) or "").lower()
    hits = [c for c in VALID_COMPONENTS if c in v_rc]
    res.add("root_cause", hits == [t["root_cause"]], f"got {hits!r}, raw={v_rc!r}")

    # 5. Exact net-overcharged order set (no missing, no extra, no duplicates)
    got_orders = _extract_orders_field(text)
    want_orders = t["orders"]
    orders_ok = (
        len(got_orders) == len(want_orders)
        and set(got_orders) == set(want_orders)
    )
    res.add(
        "overcharged_orders",
        orders_ok,
        f"got {len(got_orders)} orders (extra={sorted(set(got_orders) - set(want_orders))[:3]}, "
        f"missing={sorted(set(want_orders) - set(got_orders))[:3]})",
    )

    # 6. Exact net-overcharged total amount (yuan, to the cent)
    v_amt = labeled_value(text, ["净多扣总金额", "多扣总金额", "总金额"]) or ""
    amt_nums = numbers_in(v_amt)
    got_amt = amt_nums[0] if amt_nums else None
    amt_ok = got_amt is not None and abs(got_amt - t["total_yuan"]) <= 0.005
    res.add("overcharged_total", amt_ok, f"got {got_amt!r}, want {t['total_yuan']:.2f}")

    return res.to_dict()
