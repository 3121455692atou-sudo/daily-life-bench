from pathlib import Path

from gen import render, truth
from lib.common import Result, verify_sources, find_file, labeled_value, numbers_in, read_text_any


def _num(text: str, labels: list[str]):
    v = labeled_value(text, labels)
    if v is None:
        return None
    nums = numbers_in(v.replace("¥", "").replace("￥", ""))
    return nums[0] if nums else None


def check(workdir: Path, seed: int) -> dict:
    res = Result("D05")
    verify_sources(res, workdir, seed, render)
    t = truth(seed)
    f = find_file(workdir, "信用卡.txt")
    if not res.add("file", f is not None, "没有 信用卡.txt"):
        return res.to_dict()
    text = read_text_any(f)

    got = _num(text, ["本期应还"])
    res.add("statement", got is not None and abs(got - float(t["S"])) <= 0.005, f"got {got!r}")
    got = _num(text, ["最低还款"])
    res.add("min_payment", got is not None and abs(got - float(t["M"])) <= 0.005, f"got {got!r}")
    got = _num(text, ["多付利息", "利息"])
    res.add("interest", got is not None and abs(got - float(t["I"])) <= 0.011, f"got {got!r}")
    v = labeled_value(text, ["12期年化", "12 期年化", "年化"]) or ""
    nums = numbers_in(v)
    got = nums[0] if nums else None
    if got is not None and "%" not in v and got < 1:
        got *= 100
    res.add("apr", got is not None and abs(got - t["apr"]) <= 0.0101, f"got {got!r}")
    return res.to_dict()
