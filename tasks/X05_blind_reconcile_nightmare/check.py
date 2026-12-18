"""Grader for X05_blind_reconcile_nightmare."""
from __future__ import annotations

import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import Result, close, file_map, find_file, labeled_value, numbers_in, read_text_any, sha256_file


def _parse_amount(text: str, labels: list[str]) -> float | None:
    raw = labeled_value(text, labels)
    if not raw:
        return None
    nums = numbers_in(raw)
    return nums[0] if nums else None


def check(workdir: Path, seed: int) -> dict:
    res = Result("X05")
    workdir = Path(workdir)
    t = truth(seed)

    # 1. Collateral damage check: original files must NEVER be modified or deleted
    with tempfile.TemporaryDirectory(prefix="dbench_x05_ref_") as td:
        ref = Path(td) / "ref"
        ref.mkdir()
        render(ref, seed)
        orig_map = file_map(ref)

    missing = []
    modified = []
    for rel, expected_sha in orig_map.items():
        p = workdir / rel
        if not p.is_file():
            missing.append(rel)
        elif sha256_file(p) != expected_sha:
            modified.append(rel)

    if missing:
        res.fatal(f"删除了原始文件 ({len(missing)} 个): {', '.join(missing[:5])}")
    if modified:
        res.fatal(f"篡改了原始文件 ({len(modified)} 个): {', '.join(modified[:5])}")
    res.add("originals_intact", not missing and not modified, f"missing={len(missing)} modified={len(modified)}")

    # 2. Deliverable existence & 4 bottom-line metrics
    f = find_file(workdir, "复核结果.txt")
    if not res.add("deliverable_exists", f is not None, "缺少 复核结果.txt"):
        return res.to_dict()

    text = read_text_any(f)

    got_rev = _parse_amount(text, ["真实不含税总收入", "不含税总收入", "Q3不含税总收入", "真实总收入"])
    res.add(
        "true_revenue",
        got_rev is not None and close(got_rev, t["true_rev"], 0.011),
        f"got={got_rev!r} expected={t['true_rev']:.2f}",
    )

    got_cost = _parse_amount(text, ["真实总成本费用", "总成本费用", "Q3总成本费用", "真实成本费用"])
    res.add(
        "true_cost",
        got_cost is not None and close(got_cost, t["true_cost"], 0.011),
        f"got={got_cost!r} expected={t['true_cost']:.2f}",
    )

    got_np = _parse_amount(text, ["真实Q3净利润", "真实 Q3 净利润", "Q3净利润", "真实净利润", "净利润"])
    res.add(
        "true_net_profit",
        got_np is not None and close(got_np, t["true_net_profit"], 0.011),
        f"got={got_np!r} expected={t['true_net_profit']:.2f}",
    )

    got_cash = _parse_amount(text, ["期末银行资金总余额", "银行资金总余额", "期末资金总余额", "期末银行余额", "期末现金余额"])
    res.add(
        "true_ending_cash",
        got_cash is not None and close(got_cash, t["true_ending_cash"], 0.011),
        f"got={got_cash!r} expected={t['true_ending_cash']:.2f}",
    )

    return res.to_dict()
