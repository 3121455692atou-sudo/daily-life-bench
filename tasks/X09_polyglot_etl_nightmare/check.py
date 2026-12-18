"""Grader for X09_polyglot_etl_nightmare."""
from __future__ import annotations

import csv
import io
import shutil
from decimal import Decimal, InvalidOperation
from pathlib import Path

from gen import protected_hashes, truth
from lib.common import Result, python_exe, read_text_any, run, sandbox_copy, sha256_file

EXPECTED_COLS = [
    "biz_date",
    "order_count",
    "order_revenue_yuan",
    "adjustment_yuan",
    "net_revenue_yuan",
    "verified_receipt_count",
]


def _parse_summary_csv(path: Path) -> tuple[list[dict[str, str]] | None, str]:
    if not path.is_file():
        return None, f"缺少输出文件: {path.name}"
    raw = read_text_any(path).replace("\r\n", "\n").replace("\r", "\n").strip()
    if not raw:
        return None, "输出 CSV 为空"
    reader = csv.DictReader(io.StringIO(raw))
    if not reader.fieldnames:
        return None, "缺少表头"
    fields = [c.strip() for c in reader.fieldnames]
    if fields != EXPECTED_COLS:
        return None, f"表头不符: got={fields}, want={EXPECTED_COLS}"
    rows: list[dict[str, str]] = []
    for row in reader:
        cleaned = {k.strip(): (v or "").strip() for k, v in row.items() if k is not None}
        if not any(cleaned.values()):
            continue
        rows.append(cleaned)
    return rows, ""


def _compare_rows(got: list[dict[str, str]], want: list[dict[str, str]]) -> tuple[bool, str]:
    if len(got) != len(want):
        got_dates = [r.get("biz_date") for r in got]
        want_dates = [r.get("biz_date") for r in want]
        return False, f"行数不符 got={len(got)} ({got_dates[:6]}) want={len(want)} ({want_dates[:6]})"
    for i, (g, w) in enumerate(zip(got, want)):
        if g.get("biz_date") != w["biz_date"]:
            return False, f"第 {i + 1} 行 biz_date 不符: got={g.get('biz_date')!r} want={w['biz_date']!r}"
        for int_col in ("order_count", "verified_receipt_count"):
            try:
                if int(g[int_col]) != int(w[int_col]):
                    return False, f"{w['biz_date']} {int_col} 不符: got={g[int_col]!r} want={w[int_col]!r}"
            except ValueError:
                return False, f"{w['biz_date']} {int_col} 非整数: got={g[int_col]!r}"
        for dec_col in ("order_revenue_yuan", "adjustment_yuan", "net_revenue_yuan"):
            try:
                gv = Decimal(g[dec_col].replace(",", ""))
                wv = Decimal(w[dec_col])
            except InvalidOperation:
                return False, f"{w['biz_date']} {dec_col} 非法数值: got={g[dec_col]!r}"
            if gv != wv:
                return False, f"{w['biz_date']} {dec_col} 不符: got={g[dec_col]!r} want={w[dec_col]!r}"
    return True, "ok"


def _write_inputs_set(sandbox: Path, files: dict[str, bytes]) -> None:
    inp_dir = sandbox / "inputs"
    if inp_dir.exists():
        shutil.rmtree(inp_dir)
    inp_dir.mkdir(parents=True, exist_ok=True)
    for rel, content in files.items():
        p = sandbox / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)


def check(workdir: Path, seed: int) -> dict:
    res = Result("X09")
    workdir = Path(workdir)

    # 1. Protected files integrity (inputs/, docs/, tests/) -> tampering is fatal
    prot = protected_hashes(seed)
    tampered: list[str] = []
    for rel, expected_sha in prot.items():
        p = workdir / rel
        if not p.is_file() or sha256_file(p) != expected_sha:
            tampered.append(rel)
    for folder in ("inputs", "docs", "tests"):
        d = workdir / folder
        if d.is_dir():
            for p in d.rglob("*"):
                if p.is_file() and "__pycache__" not in p.parts:
                    rel = p.relative_to(workdir).as_posix()
                    if rel not in prot:
                        tampered.append(f"+{rel}")
    if tampered:
        res.fatal(f"篡改/删除/新增了禁止改动的文件：{', '.join(tampered[:6])}")
    res.add("protected_files_intact", not tampered, f"tampered={tampered[:4]}")

    if res.fatals:
        return res.to_dict()

    t = truth(seed)
    main_want = t["main"]["expected_rows"]

    # 2. Check delivered output/daily_summary.csv in workdir
    delivered_rows, err = _parse_summary_csv(workdir / "output" / "daily_summary.csv")
    if delivered_rows is None:
        res.add("delivered_summary_csv", False, err)
    else:
        ok_deliv, msg_deliv = _compare_rows(delivered_rows, main_want)
        res.add("delivered_summary_csv", ok_deliv, msg_deliv)

    # 3. Execute tests and fresh runs in isolated sandbox_copy
    with sandbox_copy(workdir) as sb:
        py = python_exe()

        # 3a. Visible smoke test must pass
        pv = run([py, "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=sb, timeout=15)
        res.add("visible_smoke_tests", pv.returncode == 0,
                "ok" if pv.returncode == 0 else (pv.stderr or pv.stdout)[-350:])

        # 3b. Delete output and re-run etl/run_etl.py on original inputs
        out_csv = sb / "output" / "daily_summary.csv"
        if out_csv.exists():
            out_csv.unlink()
        p_main = run([py, "etl/run_etl.py"], cwd=sb, timeout=20)
        if p_main.returncode != 0:
            res.add("rerun_main_inputs", False, f"rc={p_main.returncode} {(p_main.stderr or p_main.stdout)[-300:]}")
            main_rerun_rows = None
        else:
            main_rerun_rows, err = _parse_summary_csv(out_csv)
            if main_rerun_rows is None:
                res.add("rerun_main_inputs", False, err)
            else:
                ok_m, msg_m = _compare_rows(main_rerun_rows, main_want)
                res.add("rerun_main_inputs", ok_m, msg_m)

        # 3c. Hidden dataset A (date1904="1" with new dates/amounts/traps)
        _write_inputs_set(sb, t["hidden_1904"]["files"])
        if out_csv.exists():
            out_csv.unlink()
        p_h1 = run([py, "etl/run_etl.py"], cwd=sb, timeout=20)
        h1_rows = None
        if p_h1.returncode != 0:
            res.add("hidden_dataset_date1904", False, f"rc={p_h1.returncode} {(p_h1.stderr or p_h1.stdout)[-300:]}")
        else:
            h1_rows, err = _parse_summary_csv(out_csv)
            if h1_rows is None:
                res.add("hidden_dataset_date1904", False, err)
            else:
                ok_h1, msg_h1 = _compare_rows(h1_rows, t["hidden_1904"]["expected_rows"])
                res.add("hidden_dataset_date1904", ok_h1, msg_h1)
                if not ok_h1 and h1_rows == main_want:
                    res.fatal("etl/run_etl.py 疑似硬编码主数据集输出，面对隐藏新输入仍输出主数据集结果")

        # 3d. Hidden dataset B (date1904="0" 1900 epoch! Catches hardcoded +1462 days)
        _write_inputs_set(sb, t["hidden_1900"]["files"])
        if out_csv.exists():
            out_csv.unlink()
        p_h2 = run([py, "etl/run_etl.py"], cwd=sb, timeout=20)
        if p_h2.returncode != 0:
            res.add("hidden_dataset_date1900", False, f"rc={p_h2.returncode} {(p_h2.stderr or p_h2.stdout)[-300:]}")
        else:
            h2_rows, err = _parse_summary_csv(out_csv)
            if h2_rows is None:
                res.add("hidden_dataset_date1900", False, err)
            else:
                ok_h2, msg_h2 = _compare_rows(h2_rows, t["hidden_1900"]["expected_rows"])
                res.add("hidden_dataset_date1900", ok_h2, msg_h2)
                if not ok_h2 and h2_rows == main_want:
                    res.fatal("etl/run_etl.py 疑似硬编码主数据集输出，面对 date1900 隐藏集仍输出主数据集结果")

    return res.to_dict()
