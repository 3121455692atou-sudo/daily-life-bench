import re
from pathlib import Path

from gen import render, truth
from lib.common import Result, verify_sources, find_file, labeled_value, numbers_in, read_text_any


def check(workdir: Path, seed: int) -> dict:
    res = Result("A05")
    verify_sources(res, workdir, seed, render)
    t = truth(seed)
    f = find_file(workdir, "排查结果.txt")
    if not res.add("file", f is not None, "没有 排查结果.txt"):
        return res.to_dict()
    text = read_text_any(f)

    v = labeled_value(text, ["接口"]) or ""
    m = re.search(r"/[A-Za-z0-9_\-./]*", v)
    got = m.group(0).rstrip("/.") if m else None
    res.add("slow_path", got == t["path"], f"got {got!r}")

    v = labeled_value(text, ["IP", "ip"]) or ""
    m = re.search(r"(?<![-\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])", v)
    got = m.group(0) if m else None
    res.add("real_ip", got == t["ip"], f"got {got!r}")

    v = labeled_value(text, ["5xx", "5XX"]) or ""
    nums = numbers_in(v)
    got = nums[0] if nums else None
    res.add("count_5xx", got is not None and int(got) == got and int(got) == t["n5xx"], f"got {got!r}")

    v = labeled_value(text, ["后端耗时", "后端", "upstream"]) or ""
    nums = numbers_in(v)
    got = nums[0] if nums else None
    res.add("upstream_sum", got is not None and abs(got - t["upstream"]) <= 0.011, f"got {got!r}")
    return res.to_dict()
