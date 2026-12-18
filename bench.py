#!/usr/bin/env python3
"""日常生活 benchmark 出题和判分工具。

  python3 bench.py list
  python3 bench.py build   TASK DIR [--seed N]   # 生成一份现场，交给模型作答
  python3 bench.py prompt  TASK                  # 打印题面
  python3 bench.py check   TASK DIR [--seed N]   # 给交卷后的现场判分
  python3 bench.py solve   TASK DIR [--seed N]   # 套用参考解
  python3 bench.py selftest [TASK ...] [--seeds 0,1,2] [-j N]

TASK is a task folder name or its id prefix (e.g. A05).
Each task folder has meta.json, prompt.md, build.py, check.py, solve.py, NOTES.md and wrong/*.py.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import importlib.util
import json
import os
import stat
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TASKS = ROOT / "tasks"
sys.path.insert(0, str(ROOT))
sys.path.insert(1, str(ROOT / "lib"))


def task_dirs() -> list[Path]:
    return sorted(p for p in TASKS.iterdir() if p.is_dir() and (p / "meta.json").exists())


def find_task(name: str) -> Path:
    hits = [p for p in task_dirs() if p.name == name or p.name.split("_")[0] == name or p.name.startswith(name)]
    if len(hits) != 1:
        raise SystemExit(f"task {name!r}: {len(hits)} matches")
    return hits[0]


def load(task: Path, module: str):
    """Load task module fresh. Task dir goes first on sys.path so siblings (gen.py etc.) import."""
    # A new task can import a different module with the same bare name (gen, solve, ...).
    prefix = str(TASKS) + os.sep
    sys.path[:] = [str(task)] + [x for x in sys.path if not str(x).startswith(prefix)]
    for key, value in list(sys.modules.items()):
        if str(getattr(value, "__file__", "")).startswith(prefix):
            sys.modules.pop(key, None)
    path = task / module if module.endswith(".py") else task / f"{module}.py"
    spec = importlib.util.spec_from_file_location(f"task_{task.name}_{path.stem}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def meta(task: Path) -> dict:
    return json.loads((task / "meta.json").read_text(encoding="utf-8"))


def do_build(task: Path, workdir: Path, seed: int) -> None:
    workdir.mkdir(parents=True, exist_ok=True)
    if any(workdir.iterdir()):
        raise SystemExit(f"{workdir} 不是空文件夹")
    if (task / "case.json").exists() and not (task / "media").is_dir():
        raise SystemExit("图片录像题要先装素材，见 README 的「图片和录像题」一节")
    load(task, "build").build(workdir, seed)


def submission_issue(workdir: Path) -> str | None:
    """Workdirs may contain relative symlinks (X10) but never depend on external files."""
    root = workdir.resolve()
    if not root.is_dir() or workdir.is_symlink():
        return "工作目录不存在或指向其他位置"
    for p in root.rglob("*"):
        mode = p.lstat().st_mode
        if stat.S_ISLNK(mode):
            try:
                if Path(os.readlink(p)).is_absolute() or not p.resolve().is_relative_to(root):
                    return f"工作区以外的链接：{p.relative_to(root)}"
            except (OSError, RuntimeError):
                return f"无法解析链接：{p.relative_to(root)}"
        elif not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
            return f"不支持的特殊文件：{p.relative_to(root)}"
    return None


def do_check(task: Path, workdir: Path, seed: int) -> dict:
    from lib.scoring import score
    try:
        info = meta(task)
        issue = submission_issue(workdir)
        if issue:
            return score(info["id"], {"task": info["id"], "pass": False,
                         "checks": [{"id": "workdir", "ok": False, "msg": issue}], "fatal": [issue]})
        result = load(task, "check").check(workdir.resolve(), seed)
        # All explicitly named CSV deliverables and the D04 summary require UTF-8.
        for name in info["deliverables"]:
            if not (name.endswith(".csv") or (info["id"] == "D04" and name == "汇总.txt")):
                continue
            output = workdir / name
            if output.is_file():
                try:
                    output.read_bytes().decode("utf-8-sig")
                except UnicodeDecodeError:
                    checks = result["checks"]
                    checks.append({"id": "deliverable_encoding", "ok": False, "msg": f"{name} 需要 UTF-8"})
                    result["pass"] = False
        return score(info["id"], result)
    except Exception:
        return {"task": task.name, "pass": False, "partial": None, "points": None, "parts": [], "error": "checker_crash",
                "checks": [{"id": "checker_crash", "ok": False, "msg": traceback.format_exc()[-1500:]}], "fatal": []}


# ---------------------------------------------------------------- selftest

def selftest_one(task: Path, seeds: list[int]) -> dict:
    """Run in a subprocess per task so module names never collide."""
    out = {"task": task.name, "ok": True, "lines": []}

    def bad(msg: str) -> None:
        out["ok"] = False
        out["lines"].append("FAIL " + msg)

    m = meta(task)
    if m.get("time_limit_min") != 30:
        bad("all tasks require a 30-minute time limit")
    if not m.get("parametrized", True):
        seeds = seeds[:1]
    for seed in seeds:
        tmp = Path(tempfile.mkdtemp(prefix=f"dbench_{task.name.split('_')[0]}_"))
        try:
            a, b = tmp / "a", tmp / "b"
            t0 = time.monotonic()
            do_build(task, a, seed)
            do_build(task, b, seed)
            from lib.common import tree_hash
            if tree_hash(a) != tree_hash(b):
                bad(f"seed {seed}: build not deterministic")
            original = tmp / "original"
            shutil.copytree(b, original, symlinks=True)
            r = do_check(task, b, seed)
            if r.get("error"):
                bad(f"seed {seed}: untouched: {r['checks']}")
            elif r["pass"] or r["points"] != 0:
                bad(f"seed {seed}: untouched workdir earned {r['points']}")
            load(task, "solve").solve(a, seed)
            r = do_check(task, a, seed)
            if not r["pass"] or r["points"] != 10:
                fails = [c for c in r["checks"] if not c["ok"]]
                bad(f"seed {seed}: reference fails: {json.dumps(fails[:4], ensure_ascii=False)[:800]} {r['fatal']}")
            wrong = sorted((task / "wrong").glob("*.py")) if (task / "wrong").exists() else []
            if not wrong:
                bad("no wrong/*.py shortcuts")
            # Each wrong answer starts from an untouched copy of the same inputs.
            # Keep an unexamined baseline; some checks execute code on a disposable copy.
            for w in wrong:
                d = tmp / f"w_{w.stem}"
                shutil.copytree(original, d, symlinks=True)
                load(task, f"wrong/{w.name}").apply(d, seed)
                rw = do_check(task, d, seed)
                shutil.rmtree(d)
                if rw.get("error"):
                    bad(f"seed {seed}: wrong/{w.name} checker failed: {rw['checks']}")
                elif rw["pass"] or not 0 <= rw["points"] < 10:
                    bad(f"seed {seed}: wrong/{w.name} unexpectedly passed or has invalid score")
                else:
                    failed = [c["id"] for c in rw["checks"] if not c["ok"]] + (["FATAL"] if rw["fatal"] else [])
                    out["lines"].append(f"  seed {seed} wrong/{w.stem}: {rw['points']}/10 fails on {failed[:5]}")
            out["lines"].append(f"  seed {seed}: {time.monotonic() - t0:.1f}s")
        except Exception:
            bad(f"seed {seed}: exception\n{traceback.format_exc()[-2000:]}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    for c in ("build", "check", "solve"):
        s = sub.add_parser(c)
        s.add_argument("task")
        s.add_argument("dir")
        s.add_argument("--seed", type=int, default=0)
    s = sub.add_parser("prompt")
    s.add_argument("task")
    s = sub.add_parser("selftest")
    s.add_argument("tasks", nargs="*")
    s.add_argument("--seeds", default="0,1,2")
    s.add_argument("-j", type=int, default=4)
    s = sub.add_parser("_selftest_one")
    s.add_argument("task")
    s.add_argument("--seeds", default="0,1,2")
    a = ap.parse_args()

    if a.cmd == "list":
        for t in task_dirs():
            m = meta(t)
            print(f"{m['id']:<4} {m.get('tier', ''):<3} {m.get('category', ''):<4} {m.get('time_limit_min', ''):>3}min  {m['title']}")
    elif a.cmd == "build":
        do_build(find_task(a.task), Path(a.dir), a.seed)
        print(f"built {a.task} seed={a.seed} -> {a.dir}")
    elif a.cmd == "prompt":
        print((find_task(a.task) / "prompt.md").read_text(encoding="utf-8"))
    elif a.cmd == "check":
        from lib.isolation import grade
        verdict = grade(find_task(a.task), Path(a.dir), a.seed)
        print(json.dumps(verdict, ensure_ascii=False, indent=2))
        if verdict.get("error"):
            sys.exit(2)
    elif a.cmd == "solve":
        load(find_task(a.task), "solve").solve(Path(a.dir), a.seed)
    elif a.cmd == "_selftest_one":
        r = selftest_one(find_task(a.task), [int(x) for x in a.seeds.split(",")])
        print(json.dumps(r, ensure_ascii=False))
    elif a.cmd == "selftest":
        tasks = [find_task(t) for t in a.tasks] if a.tasks else task_dirs()

        def run(t: Path) -> dict:
            p = subprocess.run([sys.executable, __file__, "_selftest_one", t.name, "--seeds", a.seeds],
                               capture_output=True, text=True)
            try:
                return json.loads(p.stdout.strip().splitlines()[-1])
            except Exception:
                return {"task": t.name, "ok": False, "lines": ["FAIL crashed", p.stdout[-1500:], p.stderr[-1500:]]}

        bad = 0
        with cf.ThreadPoolExecutor(a.j) as ex:
            for r in ex.map(run, tasks):
                print(("OK   " if r["ok"] else "FAIL ") + r["task"])
                for ln in r["lines"]:
                    if not r["ok"] or ln.startswith("FAIL"):
                        print("     " + ln)
                bad += not r["ok"]
        print(f"\n{len(tasks) - bad}/{len(tasks)} tasks pass selftest")
        sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
