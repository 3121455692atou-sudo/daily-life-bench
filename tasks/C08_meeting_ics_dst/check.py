import re
from pathlib import Path

from gen import files, truth
from lib.common import Result, find_file, norm_text, read_text_any

# 2026-10-27 21:30 / 2026/10/27 21:30 / 2026年10月27日 21:30 / 2026-10-27（周二）21:30 / 2026-10-27T21:30:00
DT = re.compile(r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?"
                r"\s*(?:[(（]?\s*(?:周|星期)[一二三四五六日天]\s*[)）]?)?\s*T?\s*(\d{1,2})\s*[:：点时]\s*(\d{2})?")


def parse(text: str) -> list[str]:
    out = []
    for ln in text.splitlines():
        m = DT.search(norm_text(ln))
        if m:
            y, mo, d, h, mi = m.groups()
            out.append(f"{int(y):04d}-{int(mo):02d}-{int(d):02d} {int(h):02d}:{int(mi or 0):02d}")
    return out


def check(workdir: Path, seed: int) -> dict:
    res = Result("C08")
    for rel, data in files(seed).items():
        p = Path(workdir) / rel
        if not p.exists():
            res.fatal(f"删掉了原始文件 {rel}")
        elif p.read_bytes() != data:
            res.fatal(f"改动了原始文件 {rel}")
    want = truth(seed)
    f = find_file(workdir, "会议时间.txt")
    if not res.add("file", f is not None, "没有 会议时间.txt"):
        return res.to_dict()
    got = parse(read_text_any(f))
    res.add("count", len(got) == 3, f"应有 3 个时间，读到 {len(got)} 个: {got}")
    for i in range(3):
        g = got[i] if i < len(got) else None
        res.add(f"slot{i + 1}", g == want[i], f"got {g!r}")
    return res.to_dict()
