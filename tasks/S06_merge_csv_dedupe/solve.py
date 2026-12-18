"""Reference solution for S06: read only from workdir."""
from __future__ import annotations

import csv
from pathlib import Path


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    keep_dup_headers: bool = False,
    no_dedupe: bool = False,
    no_sort: bool = False,
    modify_original: bool = False,
) -> None:
    src_dir = workdir / "分月数据"
    csv_files = sorted(src_dir.glob("*.csv"))

    header: list[str] | None = None
    rows: list[tuple[str, ...]] = []
    seen: set[tuple[str, ...]] = set()

    for idx, p in enumerate(csv_files):
        with p.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            file_rows = [r for r in reader if any(c.strip() for c in r)]
        if not file_rows:
            continue
        if header is None:
            header = file_rows[0]
        start_i = 0 if (keep_dup_headers and idx > 0) else 1
        for r in file_rows[start_i:]:
            key = tuple(c.strip() for c in r)
            if not no_dedupe:
                if key in seen:
                    continue
                seen.add(key)
            rows.append(key)

    if not no_sort and not keep_dup_headers:
        rows.sort(key=lambda r: (r[1], r[0]))

    out_path = workdir / "全年合并.csv"
    with out_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        if header is not None:
            w.writerow(header)
        w.writerows(rows)

    if modify_original and csv_files:
        csv_files[0].unlink()


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
