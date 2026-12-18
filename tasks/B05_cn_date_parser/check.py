"""Checker for B05 (cn_date_parser)."""
from __future__ import annotations

import json
from pathlib import Path

from gen import truth
from lib.common import Result, python_exe, run, sandbox_copy, sha256_file

RUNNER_CODE = r'''
import datetime as dt
import json
import sys

payload = json.loads(sys.stdin.read())
from parser.cn_time import parse_time

out = {}
for cat, cases in payload.items():
    passed = 0
    total = len(cases)
    first_err = None
    for idx, c in enumerate(cases):
        y, mo, da, hh, mm, ss, us, off = c["now"]
        if off is None:
            now = dt.datetime(y, mo, da, hh, mm, ss, us)
        else:
            now = dt.datetime(y, mo, da, hh, mm, ss, us, tzinfo=dt.timezone(dt.timedelta(seconds=off)))
        text = c["text"]
        if c.get("want_error"):
            try:
                got = parse_time(text, now)
            except ValueError:
                passed += 1
            except Exception as e:
                if first_err is None:
                    first_err = f"case {idx} {text!r}: expected ValueError, got {type(e).__name__}: {e}"
            else:
                if first_err is None:
                    first_err = f"case {idx} {text!r}: expected ValueError, got {got!r}"
        else:
            want = tuple(c["want"])
            try:
                got = parse_time(text, now)
            except Exception as e:
                if first_err is None:
                    first_err = f"case {idx} {text!r} (now={now.isoformat()}): raised {type(e).__name__}: {e}"
                continue
            if not isinstance(got, dt.datetime):
                if first_err is None:
                    first_err = f"case {idx} {text!r}: not a datetime ({type(got).__name__})"
                continue
            if got.tzinfo is None or got.utcoffset() != dt.timedelta(hours=8):
                if first_err is None:
                    first_err = f"case {idx} {text!r}: tz offset must be +08:00, got {got.isoformat()}"
                continue
            got_tup = (got.year, got.month, got.day, got.hour, got.minute, got.second)
            if got_tup != want or got.microsecond != 0:
                if first_err is None:
                    first_err = f"case {idx} {text!r} (now={now.isoformat()}): got {got.isoformat()}, want {want}"
                continue
            passed += 1
    out[cat] = {"passed": passed, "total": total, "first_err": first_err}

# Also verify real ZoneInfo("America/New_York") if zoneinfo database is available
try:
    from zoneinfo import ZoneInfo
    ny_now = dt.datetime(2026, 12, 31, 12, 30, 0, tzinfo=ZoneInfo("America/New_York"))
    # 12:30 EST (-05:00) == 2027-01-01 01:30+08:00 Beijing
    got_ny = parse_time("今天 00:15", ny_now)
    ok_ny = (
        got_ny.tzinfo is not None
        and got_ny.utcoffset() == dt.timedelta(hours=8)
        and (got_ny.year, got_ny.month, got_ny.day, got_ny.hour, got_ny.minute, got_ny.second, got_ny.microsecond)
        == (2027, 1, 1, 0, 15, 0, 0)
    )
    if not ok_ny:
        out["tz_conversion"]["passed"] -= 1
        if out["tz_conversion"]["first_err"] is None:
            out["tz_conversion"]["first_err"] = f"ZoneInfo(America/New_York) failed: got {got_ny.isoformat()}"
except Exception:
    pass

print(json.dumps(out, ensure_ascii=False))
'''


def check(workdir: Path, seed: int) -> dict:
    res = Result("B05")
    t = truth(seed)

    # 1. Visible test file must remain untouched
    test_path = workdir / "tests" / "test_cn_time.py"
    if not test_path.is_file() or sha256_file(test_path) != t["visible_test_sha256"]:
        res.fatal("修改或删除了可见测试 tests/test_cn_time.py")
        res.add("visible_tests_intact", False, "可见测试被篡改或删除")
    else:
        res.add("visible_tests_intact", True, "ok")

    # 2. Run visible + hidden tests inside sandbox copy
    with sandbox_copy(workdir) as w:
        pv = run([python_exe(), "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=w, timeout=15)
        res.add("visible_tests_pass", pv.returncode == 0, (pv.stderr or pv.stdout)[-300:] if pv.returncode != 0 else "ok")

        ph = run(
            [python_exe(), "-c", RUNNER_CODE],
            cwd=w,
            input=json.dumps(t["cases"], ensure_ascii=False),
            timeout=20,
        )
        if ph.returncode != 0:
            err = (ph.stderr or ph.stdout)[-400:]
            for cat in t["cases"]:
                res.add(cat, False, f"runner failed (rc={ph.returncode}): {err}")
        else:
            try:
                report = json.loads(ph.stdout.strip().splitlines()[-1])
            except Exception as e:
                for cat in t["cases"]:
                    res.add(cat, False, f"invalid runner output: {e} | {ph.stdout[-200:]}")
            else:
                for cat in t["cases"]:
                    info = report.get(cat, {"passed": 0, "total": 1, "first_err": "missing category"})
                    ok = info["passed"] == info["total"]
                    msg = f"{info['passed']}/{info['total']}"
                    if not ok and info.get("first_err"):
                        msg += f" | {info['first_err']}"
                    res.add(cat, ok, msg)

    return res.to_dict()
