"""Checker for B01: ledger timezone & accounting rules."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from gen import protected_hashes, truth
from lib.common import Result, python_exe, run, sandbox_copy, sha256_file

TASK_DIR = Path(__file__).resolve().parent


def check(workdir: Path, seed: int) -> dict:
    res = Result("B01")
    workdir = Path(workdir)

    # 1. Protected files integrity (modifying visible tests or original data -> fatal)
    prot = protected_hashes(seed)
    for rel, expected_sha in prot.items():
        p = workdir / rel
        if not p.exists():
            res.fatal(f"删除了禁止改动的文件：{rel}")
        elif sha256_file(p) != expected_sha:
            res.fatal(f"修改了禁止改动的文件：{rel}")

    with sandbox_copy(workdir) as w:
        # 2. Run visible unit tests inside sandbox copy
        p_vis = run([python_exe(), "-m", "unittest", "discover", "-s", "tests"], cwd=w, timeout=15)
        res.add("visible_tests", p_vis.returncode == 0,
                "ok" if p_vis.returncode == 0 else (p_vis.stderr or p_vis.stdout)[-300:])

        # 3. Run hidden verification script inside sandbox copy
        t = truth(seed)
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
            json.dump(t, tf, ensure_ascii=False)
            truth_path = Path(tf.name)
        try:
            p_hid = run(
                [python_exe(), str(TASK_DIR / "hidden_tests.py"),
                 "--workdir", str(w), "--seed", str(seed), "--truth-json", str(truth_path)],
                cwd=w, timeout=25,
            )
        finally:
            truth_path.unlink(missing_ok=True)

        if p_hid.returncode != 0:
            res.add("hidden_runner", False, f"rc={p_hid.returncode}: {(p_hid.stderr or p_hid.stdout)[-300:]}")
            return res.to_dict()

        try:
            items = json.loads(p_hid.stdout.strip().splitlines()[-1])
        except Exception as e:
            res.add("hidden_runner", False, f"parse error: {e}; out={p_hid.stdout[-200:]}")
            return res.to_dict()

        for item in items:
            res.add(item["id"], item["ok"], item.get("msg", ""))

    return res.to_dict()
