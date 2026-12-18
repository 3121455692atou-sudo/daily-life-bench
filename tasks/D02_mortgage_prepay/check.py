from __future__ import annotations

import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import Result, file_map, find_file, labeled_value, numbers_in, read_text_any


def _parse_num(text: str, labels: list[str]) -> float | None:
    v = labeled_value(text, labels)
    if v is None:
        return None
    cleaned = v.replace("¥", "").replace("￥", "").replace("元", "").replace("期", "")
    nums = numbers_in(cleaned)
    return nums[0] if nums else None


def check(workdir: Path, seed: int) -> dict:
    res = Result("D02")

    # Fatal check: original files must not be modified or deleted
    with tempfile.TemporaryDirectory(prefix="dbench_d02_orig_") as td:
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
    f = find_file(workdir, "提前还款.txt")
    if not res.add("file", f is not None, "没有 提前还款.txt"):
        return res.to_dict()

    text = read_text_any(f)

    got = _parse_num(text, ["违约金", "提前还款违约金"])
    res.add("penalty", got is not None and abs(got - float(t["penalty"])) <= 0.01, f"got {got!r}")

    got = _parse_num(text, ["减少月供_新月供", "减少月供 新月供", "减少月供-新月供", "减少月供新月供", "方案一_新月供", "方案一新月供"])
    res.add("plan_a_pmt", got is not None and abs(got - float(t["plan_a_pmt"])) <= 0.01, f"got {got!r}")

    got = _parse_num(text, ["减少月供_净省金额", "减少月供 净省金额", "减少月供-净省金额", "减少月供净省金额", "减少月供_净节省金额", "方案一_净省金额"])
    res.add("plan_a_save", got is not None and abs(got - float(t["plan_a_save"])) <= 0.015, f"got {got!r}")

    got = _parse_num(text, ["缩短期限_新剩余期数", "缩短期限 新剩余期数", "缩短期限-新剩余期数", "缩短期限新剩余期数", "缩短期限_剩余期数", "方案二_新剩余期数"])
    res.add(
        "plan_b_months",
        got is not None and abs(got - round(got)) <= 1e-9 and int(round(got)) == t["plan_b_months"],
        f"got {got!r}",
    )

    got = _parse_num(text, ["缩短期限_新月供", "缩短期限 新月供", "缩短期限-新月供", "缩短期限新月供", "方案二_新月供", "方案二新月供"])
    res.add("plan_b_pmt", got is not None and abs(got - float(t["plan_b_pmt"])) <= 0.01, f"got {got!r}")

    got = _parse_num(text, ["缩短期限_净省金额", "缩短期限 净省金额", "缩短期限-净省金额", "缩短期限净省金额", "缩短期限_净节省金额", "方案二_净省金额"])
    res.add("plan_b_save", got is not None and abs(got - float(t["plan_b_save"])) <= 0.015, f"got {got!r}")

    return res.to_dict()
