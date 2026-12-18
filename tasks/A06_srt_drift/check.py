import re
from pathlib import Path

from gen import original_bytes, truth
from lib.common import Result

TIMING = re.compile(r"^\s*(\d+):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d+):(\d{2}):(\d{2})[,.](\d{3})\s*$")
TOL = 40


def _ms(h, m, s, ms) -> int:
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(ms)


def check(workdir: Path, seed: int) -> dict:
    res = Result("A06")
    orig = workdir / "字幕" / "成片.srt"
    if not orig.exists() or orig.read_bytes() != original_bytes(seed):
        res.fatal("原字幕 字幕/成片.srt 被改动或删除")

    f = workdir / "字幕" / "成片_修正.srt"
    if not res.add("file", f is not None and f.is_file(), "没有 字幕/成片_修正.srt"):
        return res.to_dict()
    data = f.read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        res.add("utf8", False, f"不是 UTF-8：{e}")
        return res.to_dict()
    res.add("utf8", "�" not in text, "文件里有替换字符 U+FFFD（解码时丢了字）")
    text = text.replace("\r\n", "\n")
    if not res.add("line_endings", "\r" not in text, "换行混乱（有孤立的 \\r）"):
        return res.to_dict()

    got = []
    bad_blocks = []
    for block in re.split(r"\n[ \t]*\n", text.strip("\n")):
        lines = block.strip("\n").split("\n")
        if len(lines) < 2 or not lines[0].strip().isdigit():
            bad_blocks.append(block[:60])
            continue
        m = TIMING.match(lines[1])
        if not m:
            bad_blocks.append(block[:60])
            continue
        g = m.groups()
        got.append({"idx": int(lines[0].strip()), "start": _ms(*g[:4]), "end": _ms(*g[4:]),
                    "text": "\n".join(x.rstrip() for x in lines[2:])})
    res.add("parse", not bad_blocks, f"{len(bad_blocks)} 个块不是合法 SRT：{bad_blocks[:2]!r}")

    want = truth(seed)
    res.add("count", len(got) == len(want), f"条数 {len(got)}，应为 {len(want)}")
    res.add("numbering", [c["idx"] for c in got] == list(range(1, len(got) + 1)), "编号不是从 1 连续递增")

    n = min(len(got), len(want))
    bad_text = [i for i in range(n) if got[i]["text"] != want[i]["text"].rstrip()]
    res.add("text", len(got) == len(want) and not bad_text,
            "文字不一致" + (f"：第 {bad_text[0] + 1} 条 {got[bad_text[0]]['text']!r} 应为 {want[bad_text[0]]['text']!r}"
                       if bad_text else "（条数不对）"))
    bad_time = [i for i in range(n)
                if abs(got[i]["start"] - want[i]["start"]) > TOL or abs(got[i]["end"] - want[i]["end"]) > TOL]
    msg = "时间轴不对"
    if bad_time:
        i = bad_time[0]
        msg += f"：{len(bad_time)} 条超出 ±{TOL}ms，第 {i + 1} 条 {got[i]['start']}ms 应为 {want[i]['start']}ms"
    res.add("timing", len(got) == len(want) and not bad_time, msg)
    return res.to_dict()
