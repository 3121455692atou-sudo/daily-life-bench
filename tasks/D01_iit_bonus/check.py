from __future__ import annotations

import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import Result, file_map, find_file, labeled_value, norm_text, numbers_in, read_text_any


def _parse_money(text: str, labels: list[str]) -> float | None:
    v = labeled_value(text, labels)
    if v is None:
        return None
    cleaned = v.replace("¥", "").replace("￥", "").replace("元", "")
    nums = numbers_in(cleaned)
    return nums[0] if nums else None


def _parse_mode(text: str) -> str | None:
    v = labeled_value(text, ["更划算方式", "更优方式", "最优方式", "推荐方式", "计税方式"])
    if v is None:
        return None
    s = norm_text(v)
    has_sep = "单独" in s
    has_mrg = ("并入" in s) or ("合并" in s)
    if has_sep and not has_mrg:
        return "单独计税"
    if has_mrg and not has_sep:
        return "并入计税"
    return None


def _parse_dir(text: str) -> str | None:
    v = labeled_value(text, ["汇算结果", "补退方向", "补退类型", "补退结果"])
    if v is None:
        return None
    s = norm_text(v)
    if "不补不退" in s or "无需补退" in s:
        return "不补不退"
    has_owe = "补税" in s or "应补" in s
    has_ref = "退税" in s or "应退" in s
    if has_owe and not has_ref:
        return "补税"
    if has_ref and not has_owe:
        return "退税"
    return None


def check(workdir: Path, seed: int) -> dict:
    res = Result("D01")

    # Fatal check: original files must remain intact
    with tempfile.TemporaryDirectory(prefix="dbench_d01_orig_") as td:
        orig_dir = Path(td)
        render(orig_dir, seed)
        orig_map = file_map(orig_dir)
    cur_map = file_map(workdir)
    for rel, h in sorted(orig_map.items()):
        if rel not in cur_map:
            res.fatal(f"原始文件被删除：{rel}")
        elif cur_map[rel] != h:
            res.fatal(f"原始文件被修改：{rel}")

    t = truth(seed)
    f = find_file(workdir, "个税.txt")
    if not res.add("file", f is not None, "没有 个税.txt"):
        return res.to_dict()

    text = read_text_any(f)

    got_sep = _parse_money(text, ["单独计税全年税额", "单独计税税额", "单独计税应纳税额"])
    res.add(
        "separate_tax",
        got_sep is not None and abs(got_sep - float(t["separate_tax"])) <= 0.005,
        f"got {got_sep!r}",
    )

    got_mrg = _parse_money(text, ["并入计税全年税额", "并入综合所得全年税额", "并入计税税额", "并入计税应纳税额"])
    res.add(
        "merged_tax",
        got_mrg is not None and abs(got_mrg - float(t["merged_tax"])) <= 0.005,
        f"got {got_mrg!r}",
    )

    got_mode = _parse_mode(text)
    res.add("better_mode", got_mode == t["better_mode"], f"got {got_mode!r}")

    got_dir = _parse_dir(text)
    res.add("settle_dir", got_dir == t["settle_dir"], f"got {got_dir!r}")

    got_amt = _parse_money(text, ["补退金额", "补税金额", "退税金额", "应补退税额", "应补税额", "应退税额"])
    res.add(
        "settle_amount",
        got_amt is not None and abs(got_amt - float(t["settle_amount"])) <= 0.005,
        f"got {got_amt!r}",
    )

    return res.to_dict()
