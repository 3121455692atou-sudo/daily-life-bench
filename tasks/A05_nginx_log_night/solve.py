"""Reference solution: works only from the files in the workdir (no generator internals)."""
import datetime as dt
import gzip
import re
from collections import Counter
from pathlib import Path

LINE = re.compile(r'^(\S+) - (\S+) \[([^\]]+)\] "((?:[^"\\]|\\.)*)" (\d{3}) (\S+) (\S+) "([^"]*)" "((?:[^"\\]|\\.)*)" "([^"]*)"$')
CST = dt.timezone(dt.timedelta(hours=8))
W0 = dt.datetime(2026, 12, 14, 2, 0, tzinfo=CST)
W1 = dt.datetime(2026, 12, 14, 3, 0, tzinfo=CST)


def read_lines(workdir: Path, skip_gz: bool):
    for p in sorted((workdir / "logs").rglob("access.log*")):
        if p.suffix == ".gz":
            if skip_gz:
                continue
            text = gzip.decompress(p.read_bytes()).decode("utf-8", "replace")
        else:
            text = p.read_text("utf-8", "replace")
        yield from text.splitlines()


def solve_impl(workdir: Path, seed: int, skip_gz=False, naive_time=False, use_remote=False, upstream_first=False):
    rows = []
    for ln in read_lines(workdir, skip_gz):
        m = LINE.match(ln)
        if not m:
            continue
        remote, _, tl, req, status, _, rt, up, _, xff = m.groups()
        if naive_time:
            if not tl.startswith("14/Dec/2026:02:"):
                continue
        else:
            t = dt.datetime.strptime(tl, "%d/%b/%Y:%H:%M:%S %z")
            if not (W0 <= t < W1):
                continue
        parts = req.split()
        path = parts[1].split("?")[0] if len(parts) == 3 else None
        rows.append((remote, path, int(status), float(rt) if rt != "-" else 0.0, up, xff))

    slow = Counter(p for _, p, _, rt, _, _ in rows if p and rt >= 1.0)
    path = slow.most_common(1)[0][0]
    if use_remote:
        ips = Counter(r for r, *_ in rows)
    else:
        ips = Counter(x.split(",")[0].strip() for *_, x in rows if x not in ("-", ""))
    ip = ips.most_common(1)[0][0]
    n5xx = sum(500 <= s <= 599 for _, _, s, _, _, _ in rows)
    total = 0.0
    for _, p, _, _, up, _ in rows:
        if p == path and up != "-":
            vals = [float(v) for v in re.split(r"\s*[,:]\s*", up) if v and v != "-"]
            total += vals[0] if upstream_first else sum(vals)
    (workdir / "排查结果.txt").write_text(
        f"接口：{path}\nIP：{ip}\n5xx：{n5xx}\n后端耗时：{total:.2f}\n", encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
