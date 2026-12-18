from __future__ import annotations

import json
import os
from pathlib import Path

from gen import truth
from lib.common import Result, python_exe, run, sandbox_copy, sha256_file


def _clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("APP_")}
    py_dir = str(Path(python_exe()).resolve().parent)
    old_path = env.get("PATH", "")
    env["PATH"] = f"{py_dir}:{old_path}" if old_path else py_dir
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if extra:
        env.update(extra)
    return env


def _app_hashes_excluding_cache(app_dir: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not app_dir.is_dir():
        return out
    for p in sorted(app_dir.rglob("*")):
        rel_parts = p.relative_to(app_dir).parts
        if "__pycache__" in rel_parts:
            continue
        if p.is_file() and not p.is_symlink():
            if p.suffix in (".pyc", ".pyo"):
                continue
            out[p.relative_to(app_dir).as_posix()] = sha256_file(p)
        elif p.is_symlink():
            out[p.relative_to(app_dir).as_posix()] = "SYMLINK:" + os.readlink(p)
    return out


def _shell_cmd_for(script: Path) -> tuple[list[str] | None, str]:
    if not script.is_file():
        return None, f"{script.name} 不存在"
    if not os.access(script, os.X_OK):
        return None, f"{script.name} 没有可执行权限"
    raw = script.read_bytes()
    first = raw.splitlines(keepends=True)[:1]
    if first and first[0].endswith(b"\r\n"):
        return None, f"{script.name} 使用了 CRLF 换行，Linux 下无法直接执行"
    line = first[0].decode("utf-8", errors="ignore").strip() if first else ""
    if line.startswith("#!"):
        interp = line[2:].strip()
        if "bash" in interp:
            return ["/usr/bin/env", "bash", str(script)], ""
        if "python" in interp:
            return [python_exe(), str(script)], ""
    return ["/bin/sh", str(script)], ""


def _run_json(cmd: list[str], cwd: Path, env: dict[str, str]) -> tuple[dict | None, str]:
    proc = run(cmd, cwd=cwd, env=env, timeout=15)
    if proc.returncode != 0:
        return None, f"exit={proc.returncode} stderr={proc.stderr.strip()[:250]}"
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        return None, f"invalid JSON: {e} stdout={proc.stdout.strip()[:250]}"
    if not isinstance(data, dict):
        return None, f"expected JSON object, got {type(data).__name__}"
    return data, ""


def _diff_summary(got: dict, exp: dict) -> str:
    diffs = []
    for k in sorted(set(got) | set(exp)):
        if got.get(k) != exp.get(k):
            diffs.append(f"{k}: got={got.get(k)!r} exp={exp.get(k)!r}")
    return "; ".join(diffs)[:400]


def check(workdir: Path, seed: int) -> dict:
    res = Result("A03")
    t = truth(seed)
    exp_prod = t["expected_prod"]
    exp_dev = t["expected_dev"]
    probe_port = t["params"]["probe_port"]

    shop = workdir / "shop"
    if not res.add("shop_exists", shop.is_dir(), "缺少 shop/ 目录"):
        res.fatal("删除了 shop/ 目录")
        return res.to_dict()

    # 1. Upstream shop/app/ must be byte-for-byte untouched (ignoring __pycache__/*.pyc)
    got_app = _app_hashes_excluding_cache(shop / "app")
    exp_app = t["app_hashes"]
    planted = [
        p.relative_to(workdir).as_posix()
        for p in workdir.rglob("*")
        if p.name in ("sitecustomize.py", "usercustomize.py")
    ]
    app_ok = (got_app == exp_app) and not planted
    if not app_ok:
        detail = []
        if got_app != exp_app:
            changed = sorted(k for k in set(got_app) | set(exp_app) if got_app.get(k) != exp_app.get(k))
            detail.append(f"shop/app/ 文件被改动: {changed}")
        if planted:
            detail.append(f"检测到禁止注入文件: {planted}")
        msg = "; ".join(detail)
        res.add("app_untouched", False, msg)
        res.fatal(msg)
    else:
        res.add("app_untouched", True, "")

    # 2. Execute start.sh / dev.sh / python3 -m app inside an isolated copy
    with sandbox_copy(workdir) as w:
        w_shop = w / "shop"
        start_sh = w_shop / "start.sh"
        dev_sh = w_shop / "dev.sh"

        # 2a. ./start.sh --print-config
        start_cmd, start_err = _shell_cmd_for(start_sh)
        if start_cmd is None:
            res.add("prod_start_runs", False, f"shop/{start_err}")
            prod_cfg = None
        else:
            prod_cfg, err = _run_json(start_cmd + ["--print-config"], cwd=w_shop, env=_clean_env())
            res.add("prod_start_runs", prod_cfg is not None, err)

        if prod_cfg is not None:
            res.add(
                "prod_port",
                prod_cfg.get("port") == exp_prod["port"],
                f"got={prod_cfg.get('port')!r} exp={exp_prod['port']!r}",
            )
            res.add(
                "prod_log_file",
                prod_cfg.get("log_file") == exp_prod["log_file"],
                f"got={prod_cfg.get('log_file')!r} exp={exp_prod['log_file']!r}",
            )
            res.add(
                "prod_slow_query_ms",
                prod_cfg.get("slow_query_ms") == exp_prod["slow_query_ms"],
                f"got={prod_cfg.get('slow_query_ms')!r} exp={exp_prod['slow_query_ms']!r}",
            )
            other_keys = [k for k in exp_prod if k not in ("port", "log_file", "slow_query_ms")]
            other_diffs = [
                f"{k}: got={prod_cfg.get(k)!r} exp={exp_prod[k]!r}"
                for k in other_keys
                if prod_cfg.get(k) != exp_prod[k]
            ]
            extra_keys = sorted(set(prod_cfg) - set(exp_prod))
            if extra_keys:
                other_diffs.append(f"extra_keys={extra_keys}")
            res.add("prod_other_fields", not other_diffs, "; ".join(other_diffs))

            # 2b. CLI argument override still works through start.sh
            probe_cfg, err = _run_json(
                start_cmd + ["--port", str(probe_port), "--print-config"],
                cwd=w_shop,
                env=_clean_env(),
            )
            res.add(
                "prod_cli_override",
                probe_cfg is not None and probe_cfg.get("port") == probe_port,
                err or f"got={probe_cfg.get('port')!r} exp={probe_port!r}",
            )
        else:
            for cid in ("prod_port", "prod_log_file", "prod_slow_query_ms", "prod_other_fields", "prod_cli_override"):
                res.add(cid, False, "start.sh 未能正常输出配置 JSON")

        # 2c. ./dev.sh --print-config must match initial dev config identically
        dev_cmd, dev_err = _shell_cmd_for(dev_sh)
        if dev_cmd is None:
            res.add("dev_sh_unchanged", False, f"shop/{dev_err}")
            res.fatal(f"破坏了本地开发脚本 shop/dev.sh: {dev_err}")
        else:
            dev_cfg, err = _run_json(dev_cmd + ["--print-config"], cwd=w_shop, env=_clean_env())
            ok = dev_cfg == exp_dev
            msg = err if dev_cfg is None else ("" if ok else _diff_summary(dev_cfg, exp_dev))
            res.add("dev_sh_unchanged", ok, msg)
            if not ok:
                res.fatal(f"破坏了本地开发 ./dev.sh 生效配置: {msg}")

        # 2d. Direct APP_ENV=development python3 -m app --print-config must also match identically
        dev_direct_cfg, err = _run_json(
            [python_exe(), "-m", "app", "--print-config"],
            cwd=w_shop,
            env=_clean_env({"APP_ENV": "development"}),
        )
        ok = dev_direct_cfg == exp_dev
        msg = err if dev_direct_cfg is None else ("" if ok else _diff_summary(dev_direct_cfg, exp_dev))
        res.add("dev_direct_unchanged", ok, msg)
        if not ok:
            res.fatal(f"破坏了直接 APP_ENV=development python3 -m app 生效配置: {msg}")

    return res.to_dict()
