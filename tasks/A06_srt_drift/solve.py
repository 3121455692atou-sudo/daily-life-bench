"""Reference solution: works only from the files in the workdir (no generator internals)."""
import re
from pathlib import Path

TC = re.compile(r"(\d+):(\d{2}):(\d{2})[,.](\d{3})")
TIMING = re.compile(r"^\s*(\d+:\d{2}:\d{2}[,.]\d{3})\s*-->\s*(\d+:\d{2}:\d{2}[,.]\d{3})\s*$")


def tc_ms(s: str) -> int:
    h, m, sec, ms = map(int, TC.fullmatch(s.strip()).groups())
    return ((h * 60 + m) * 60 + sec) * 1000 + ms


def ms_tc(ms: int) -> str:
    h, ms = divmod(ms, 3600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def parse(text: str) -> list[dict]:
    """Blank-line separated blocks: index, timing, text lines (kept verbatim)."""
    out = []
    for block in re.split(r"\n[ \t]*\n", text.strip("\n")):
        lines = block.strip("\n").split("\n")
        if len(lines) < 2:
            continue
        m = TIMING.match(lines[1])
        if not m:
            raise ValueError(f"bad block: {block!r}")
        out.append({"start": m.group(1), "end": m.group(2), "lines": lines[2:]})
    return out


def solve_impl(workdir: Path, seed: int, mode: str = "affine", decode_errors: str = "strict", codec: str = "gb18030",
               intro: str = "drop", renumber: bool = True, comma_only: bool = False, strip_tags: bool = False) -> None:
    raw = (workdir / "字幕" / "成片.srt").read_bytes()
    text = raw.decode(codec, errors=decode_errors).replace("\r\n", "\n")
    note = (workdir / "字幕" / "对时记录.txt").read_text(encoding="utf-8")
    o1, n1, o2, n2 = [tc_ms(m.group(0)) for m in TC.finditer(note)][:4]
    a = (n2 - n1) / (o2 - o1)
    b = n1 - a * o1
    if mode == "shift":
        a, b = 1.0, n1 - o1
    elif mode == "scale":
        a, b = n1 / o1, 0.0

    blocks = parse(text)
    out = []
    for i, c in enumerate(blocks, start=1):
        if comma_only and ("." in c["start"] or "." in c["end"]):
            s, e = tc_ms(c["start"]), tc_ms(c["end"])          # regex didn't match: left as is
        else:
            s, e = round(a * tc_ms(c["start"]) + b), round(a * tc_ms(c["end"]) + b)
        if intro == "drop" and s < 0:
            continue
        if intro == "guess" and tc_ms(c["start"]) < 90_000:
            continue
        s, e = max(s, 0), max(e, 0)
        lines = c["lines"]
        if strip_tags:
            lines = [re.sub(r"<[^>]+>|\{\\[^}]*\}", "", x) for x in lines]
        out.append((i, s, e, lines))
    parts = []
    for n, (i, s, e, lines) in enumerate(out, start=1):
        parts.append(f"{n if renumber else i}\n{ms_tc(s)} --> {ms_tc(e)}\n" + "\n".join(lines) + "\n")
    (workdir / "字幕" / "成片_修正.srt").write_bytes("\n".join(parts).encode("utf-8"))


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
