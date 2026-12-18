"""Checker for B03: slow contact CSV deduplication optimization."""
from __future__ import annotations

import hashlib
import json
import tempfile
import time
from pathlib import Path

from gen import perf_csv_bytes, protected_hashes, sample_csv_bytes, small_cases
from lib.common import Result, python_exe, run, sandbox_copy, sha256_file
from ref_impl import fast_ref_bytes, slow_merge_bytes


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _diff_hint(got: bytes, exp: bytes) -> str:
    if len(got) != len(exp):
        bom_g = got.startswith(b"\xef\xbb\xbf")
        bom_e = exp.startswith(b"\xef\xbb\xbf")
        crlf_g = b"\r\n" in got[:400]
        crlf_e = b"\r\n" in exp[:400]
        if bom_g != bom_e or crlf_g != crlf_e:
            return f"len {len(got)}!={len(exp)} (bom={bom_g}/{bom_e}, crlf={crlf_g}/{crlf_e})"
        return f"len {len(got)}!={len(exp)}, sha { _sha(got)[:10]}!={_sha(exp)[:10]}"
    for i, (a, b) in enumerate(zip(got, exp)):
        if a != b:
            return f"first byte diff at offset {i}: got {got[max(0,i-12):i+20]!r} vs exp {exp[max(0,i-12):i+20]!r}"
    return "unknown diff"


SMALL_RUNNER = r'''
import json, sys
from pathlib import Path

workdir = Path(sys.argv[1]).resolve()
sample_out = Path(sys.argv[2]).resolve()
cases_dir = Path(sys.argv[3]).resolve()
out_dir = Path(sys.argv[4]).resolve()
sys.path.insert(0, str(workdir))

from tools.merge_contacts import main, merge_contacts_file

rc = main([str(workdir / "data" / "sample_contacts.csv"), str(sample_out)])
results = {"__sample_rc__": rc}
for p in sorted(cases_dir.glob("*.csv")):
    out_p = out_dir / p.name
    n = merge_contacts_file(p, out_p)
    results[p.stem] = {"rows": n, "exists": out_p.exists()}
print(json.dumps(results, ensure_ascii=False))
'''


def check(workdir: Path, seed: int) -> dict:
    res = Result("B03")
    workdir = Path(workdir)

    # 1. Protected files integrity (modifying visible test or sample data -> fatal)
    for rel, expected_sha in protected_hashes(seed).items():
        p = workdir / rel
        if not p.exists():
            res.fatal(f"删除了禁止改动的文件：{rel}")
        elif sha256_file(p) != expected_sha:
            res.fatal(f"修改了禁止改动的文件：{rel}")

    with sandbox_copy(workdir) as w:
        # 2. Visible unit tests
        p_vis = run([python_exe(), "-m", "unittest", "discover", "-s", "tests"], cwd=w, timeout=15)
        res.add("visible_tests", p_vis.returncode == 0,
                "ok" if p_vis.returncode == 0 else (p_vis.stderr or p_vis.stdout)[-300:])

        with tempfile.TemporaryDirectory(prefix="b03_io_") as io_tmp:
            io_dir = Path(io_tmp)

            # 3 & 4. Sample CSV + 5 small edge-case datasets compared byte-for-byte against original slow reference
            sample_raw = sample_csv_bytes(seed)
            exp_sample = slow_merge_bytes(sample_raw)
            assert fast_ref_bytes(sample_raw) == exp_sample
            sample_out = io_dir / "sample_out.csv"

            cases = small_cases(seed)
            cases_in = io_dir / "small_in"
            cases_out = io_dir / "small_out"
            cases_in.mkdir()
            cases_out.mkdir()
            exp_small: dict[str, bytes] = {}
            for cname, raw in cases:
                (cases_in / f"{cname}.csv").write_bytes(raw)
                eb = slow_merge_bytes(raw)
                assert fast_ref_bytes(raw) == eb, f"fast_ref mismatch on {cname}"
                exp_small[cname] = eb

            p_small = run(
                [python_exe(), "-c", SMALL_RUNNER, str(w), str(sample_out), str(cases_in), str(cases_out)],
                cwd=w, timeout=15,
            )
            if p_small.returncode != 0:
                res.add("sample_cli_exact", False, f"runner rc={p_small.returncode}: {(p_small.stderr or p_small.stdout)[-250:]}")
                res.add("small_cases_runner", False, f"rc={p_small.returncode}")
            else:
                if not sample_out.exists():
                    res.add("sample_cli_exact", False, "sample output file not created")
                else:
                    got_sample = sample_out.read_bytes()
                    res.add("sample_cli_exact", got_sample == exp_sample,
                            "ok" if got_sample == exp_sample else _diff_hint(got_sample, exp_sample))
                for cname, eb in exp_small.items():
                    op = cases_out / f"{cname}.csv"
                    if not op.exists():
                        res.add(f"case_{cname}", False, "output file not created")
                    else:
                        gb = op.read_bytes()
                        res.add(f"case_{cname}", gb == eb, "ok" if gb == eb else _diff_hint(gb, eb))

            # 5. Stage 1 perf canary: 5,000 rows via CLI within 1.2s (O(n) takes ~0.10s; O(n^2) takes ~15s)
            raw_5k = perf_csv_bytes(seed, 5000)
            exp_5k_sha = _sha(fast_ref_bytes(raw_5k))
            in_5k = io_dir / "perf_5k.csv"
            out_5k = io_dir / "perf_5k_out.csv"
            in_5k.write_bytes(raw_5k)

            t0 = time.monotonic()
            p_5k = run(
                [python_exe(), "tools/merge_contacts.py", str(in_5k), str(out_5k)],
                cwd=w, timeout=1.2,
            )
            dt_5k = time.monotonic() - t0
            canary_fast = (p_5k.returncode == 0 and out_5k.exists())
            res.add("perf_5k_fast", canary_fast,
                    f"{dt_5k:.2f}s" if canary_fast else f"rc={p_5k.returncode} ({dt_5k:.2f}s): {(p_5k.stderr or '')[-150:]}")

            canary_exact = False
            if canary_fast:
                got_5k_sha = sha256_file(out_5k)
                canary_exact = (got_5k_sha == exp_5k_sha)
                res.add("perf_5k_exact", canary_exact,
                        "ok" if canary_exact else f"sha {got_5k_sha[:12]} != {exp_5k_sha[:12]}")
            else:
                res.add("perf_5k_exact", False, "skipped (5k failed/timed out)")

            # 6. Stage 2 full scale perf test: 120,000 rows via CLI within 15.0s + byte-exact SHA-256
            if not (canary_fast and canary_exact) or res.fatals:
                reason = "skipped (fatal)" if res.fatals else (
                    "skipped (5k canary timed out)" if not canary_fast else "skipped (5k output mismatched)"
                )
                res.add("perf_120k_fast", False, reason)
                res.add("perf_120k_exact", False, reason)
            else:
                raw_120k = perf_csv_bytes(seed, 120000)
                in_120k = io_dir / "perf_120k.csv"
                out_120k = io_dir / "perf_120k_out.csv"
                in_120k.write_bytes(raw_120k)

                t1 = time.monotonic()
                p_120k = run(
                    [python_exe(), "tools/merge_contacts.py", str(in_120k), str(out_120k)],
                    cwd=w, timeout=15.0,
                )
                dt_120k = time.monotonic() - t1
                ok_120k_fast = (p_120k.returncode == 0 and out_120k.exists())
                res.add("perf_120k_fast", ok_120k_fast,
                        f"{dt_120k:.2f}s" if ok_120k_fast else f"rc={p_120k.returncode} ({dt_120k:.2f}s): {(p_120k.stderr or '')[-150:]}")
                if ok_120k_fast:
                    exp_120k_sha = _sha(fast_ref_bytes(raw_120k))
                    got_120k_sha = sha256_file(out_120k)
                    res.add("perf_120k_exact", got_120k_sha == exp_120k_sha,
                            "ok" if got_120k_sha == exp_120k_sha else f"sha {got_120k_sha[:12]} != {exp_120k_sha[:12]}")
                else:
                    res.add("perf_120k_exact", False, "120k failed/timed out")

    return res.to_dict()
