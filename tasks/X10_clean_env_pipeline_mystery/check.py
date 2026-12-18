"""Grader for X10_clean_env_pipeline_mystery."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import shutil
import tarfile
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from gen import protected_hashes, truth
from lib.common import Result, python_exe, read_text_any, run, sandbox_copy, sha256_file

EXPECTED_COLS = [
    "region",
    "order_count",
    "gross_yuan",
    "tax_yuan",
    "net_yuan",
    "median_order_yuan",
]


def _clean_path_for_python() -> str:
    py = Path(python_exe())
    dirs: list[str] = []
    for d in (str(py.parent), str(py.resolve().parent), "/usr/bin", "/bin"):
        if d and d not in dirs:
            dirs.append(d)
    return ":".join(dirs)


def _check_dist_artifacts(
    dist_dir: Path,
    expected: dict[str, Any],
    assets_map: dict[str, str],
) -> tuple[bool, str]:
    summary_p = dist_dir / "summary.csv"
    manifest_p = dist_dir / "release_manifest.json"
    bundle_p = dist_dir / "bundle.tar.gz"

    for p in (summary_p, manifest_p, bundle_p):
        if not p.is_file():
            return False, f"缺少产物: {p.name}"

    # 1. summary.csv semantic + exact numeric check
    raw_csv = read_text_any(summary_p).replace("\r\n", "\n").replace("\r", "\n").strip()
    if not raw_csv:
        return False, "summary.csv 为空"
    reader = csv.DictReader(io.StringIO(raw_csv))
    if not reader.fieldnames or [c.strip() for c in reader.fieldnames] != EXPECTED_COLS:
        return False, f"summary.csv 表头不符: got={reader.fieldnames}"
    got_rows = [
        {k.strip(): (v or "").strip() for k, v in r.items() if k is not None}
        for r in reader
        if any((v or "").strip() for v in r.values())
    ]
    want_rows = expected["summary_rows"]
    if len(got_rows) != len(want_rows):
        return False, f"summary.csv 行数不符 got={len(got_rows)} want={len(want_rows)}"
    for g, w in zip(got_rows, want_rows):
        if g.get("region") != w["region"]:
            return False, f"region 顺序或不符 got={g.get('region')!r} want={w['region']!r}"
        try:
            if int(g["order_count"]) != int(w["order_count"]):
                return False, f"{w['region']} order_count got={g['order_count']} want={w['order_count']}"
        except ValueError:
            return False, f"{w['region']} order_count 非整数: {g['order_count']!r}"
        for col in ("gross_yuan", "tax_yuan", "net_yuan", "median_order_yuan"):
            try:
                gv = Decimal(g[col].replace(",", ""))
                wv = Decimal(w[col])
            except InvalidOperation:
                return False, f"{w['region']} {col} 非法数值: {g[col]!r}"
            if gv != wv:
                return False, f"{w['region']} {col} 不符 got={g[col]!r} want={w[col]!r}"

    # 2. release_manifest.json check
    try:
        got_man = json.loads(read_text_any(manifest_p))
    except Exception as exc:
        return False, f"release_manifest.json 解析失败: {exc}"
    want_man = expected["manifest"]
    if got_man.get("release_channel") != want_man["release_channel"]:
        return False, f"release_channel 不符 got={got_man.get('release_channel')!r} want={want_man['release_channel']!r}"
    if got_man.get("total_orders") != want_man["total_orders"]:
        return False, f"total_orders 不符 got={got_man.get('total_orders')!r} want={want_man['total_orders']!r}"
    for money_k in ("total_gross_yuan", "total_net_yuan"):
        try:
            if Decimal(str(got_man.get(money_k, "")).replace(",", "")) != Decimal(want_man[money_k]):
                return False, f"{money_k} 不符 got={got_man.get(money_k)!r} want={want_man[money_k]!r}"
        except InvalidOperation:
            return False, f"{money_k} 非法: {got_man.get(money_k)!r}"
    if got_man.get("regions") != want_man["regions"]:
        return False, f"regions 不符 got={got_man.get('regions')!r} want={want_man['regions']!r}"
    actual_sum_sha = hashlib.sha256(summary_p.read_bytes()).hexdigest()
    if got_man.get("summary_sha256") != actual_sum_sha:
        return False, f"manifest summary_sha256 与实际 summary.csv 不一致"
    if sorted(got_man.get("asset_files") or []) != sorted(want_man["asset_files"]):
        return False, f"asset_files 不符 got={got_man.get('asset_files')!r} want={want_man['asset_files']!r}"

    # 3. bundle.tar.gz contents check
    try:
        with tarfile.open(bundle_p, "r:gz") as tf:
            members: dict[str, bytes] = {}
            for m in tf.getmembers():
                if m.isfile():
                    norm_name = m.name[2:] if m.name.startswith("./") else m.name.lstrip("/")
                    fobj = tf.extractfile(m)
                    members[norm_name] = fobj.read() if fobj is not None else b""
    except Exception as exc:
        return False, f"bundle.tar.gz 无法解压: {exc}"

    if members.get("summary.csv") != summary_p.read_bytes():
        return False, "bundle.tar.gz 内 summary.csv 缺失或内容不匹配"
    if members.get("release_manifest.json") != manifest_p.read_bytes():
        return False, "bundle.tar.gz 内 release_manifest.json 缺失或内容不匹配"
    for fname, content in assets_map.items():
        key = f"assets/{fname}"
        if key not in members:
            return False, f"bundle.tar.gz 缺少素材文件: {key}"
        if members[key] != content.encode("utf-8"):
            return False, f"bundle.tar.gz 素材内容不匹配: {key}"

    return True, "ok"


def _same_as_main(dist_dir: Path, main_expected: dict[str, Any]) -> bool:
    man_p = dist_dir / "release_manifest.json"
    if not man_p.is_file():
        return False
    try:
        man = json.loads(read_text_any(man_p))
    except Exception:
        return False
    return (
        man.get("release_channel") == main_expected["manifest"]["release_channel"]
        and man.get("total_orders") == main_expected["manifest"]["total_orders"]
        and man.get("total_gross_yuan") == main_expected["manifest"]["total_gross_yuan"]
    )


def check(workdir: Path, seed: int) -> dict:
    res = Result("X10")
    workdir = Path(workdir)

    # 1. Protected files integrity (data/, docs/, tests/, config/prod, config/legacy, config/README)
    prot = protected_hashes(seed)
    tampered: list[str] = []
    for rel, expected_sha in prot.items():
        p = workdir / rel
        if not p.is_file() or sha256_file(p) != expected_sha:
            tampered.append(rel)
    for folder in ("data", "docs", "tests"):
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

    sc = truth(seed)
    main_exp = sc["main_expected"]

    # 2. Check config/active.json is a valid symlink resolving to config/prod/settings.json
    active_p = workdir / "config" / "active.json"
    prod_p = (workdir / "config" / "prod" / "settings.json").resolve()
    link_ok = active_p.is_symlink() and active_p.exists() and active_p.resolve() == prod_p
    res.add(
        "active_config_symlink",
        link_ok,
        "ok" if link_ok else f"config/active.json 不是指向 prod/settings.json 的有效软链接 (is_symlink={active_p.is_symlink()}, exists={active_p.exists()})",
    )

    # 3. Check delivered dist/ artifacts in workdir
    ok_deliv, msg_deliv = _check_dist_artifacts(workdir / "dist", main_exp, sc["assets"])
    res.add("delivered_dist_artifacts", ok_deliv, msg_deliv)

    # 4. Run full clean-env verification & hidden regression tests in isolated sandbox_copy
    clean_path = _clean_path_for_python()
    with sandbox_copy(workdir) as sb:
        py = python_exe()

        # 4a. Visible contract test
        pv = run([py, "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=sb, timeout=15)
        res.add("visible_contract_test", pv.returncode == 0,
                "ok" if pv.returncode == 0 else (pv.stderr or pv.stdout)[-300:])

        with tempfile.TemporaryDirectory(prefix="dbench_x10_cwd_") as foreign_cwd_str, \
             tempfile.TemporaryDirectory(prefix="dbench_x10_home_") as clean_home_str:
            # Even the original broken script writes to ../logs, ../build and ../dist.
            # Keep that parent private to this check, never the shared temp root.
            foreign_cwd = Path(foreign_cwd_str) / "outside"
            foreign_cwd.mkdir()
            clean_env = {
                "PATH": clean_path,
                "HOME": clean_home_str,
                "TMPDIR": clean_home_str,
                "LC_ALL": "C",
            }

            # 4b. Direct execution of 02_normalize.py --help (verifies CRLF shebang truly fixed)
            step02 = sb / "pipeline" / "steps" / "02_normalize.py"
            if step02.is_file():
                first_line = step02.read_bytes().split(b"\n", 1)[0]
                if b"\r" in first_line:
                    res.add("step02_shebang_direct_exec", False, "02_normalize.py shebang 仍含 CRLF (\\r)")
                else:
                    try:
                        p02 = run([str(step02), "--help"], cwd=foreign_cwd, env=clean_env, timeout=10)
                        res.add("step02_shebang_direct_exec", p02.returncode == 0,
                                "ok" if p02.returncode == 0 else f"rc={p02.returncode} {(p02.stderr or p02.stdout)[:200]}")
                    except OSError as exc:
                        res.add("step02_shebang_direct_exec", False, f"OSError: {exc}")
            else:
                res.add("step02_shebang_direct_exec", False, "缺少 pipeline/steps/02_normalize.py")

            # 4c. Wipe dist/ and build/, run pipeline/run_clean.sh from foreign_cwd in env -i LC_ALL=C
            for dname in ("dist", "build", "logs"):
                dp = sb / dname
                if dp.exists():
                    shutil.rmtree(dp)
            p_run = run(
                ["/bin/sh", str(sb / "pipeline" / "run_clean.sh")],
                cwd=foreign_cwd,
                env=clean_env,
                timeout=25,
            )
            ok_main_run = False
            if p_run.returncode != 0:
                res.add("clean_env_foreign_cwd_run", False,
                        f"rc={p_run.returncode} stderr={(p_run.stderr or p_run.stdout)[-350:]}")
            else:
                ok_main_run, msg_r = _check_dist_artifacts(sb / "dist", main_exp, sc["assets"])
                res.add("clean_env_foreign_cwd_run", ok_main_run, msg_r)

            # 4d. Hidden regression A: run whenever main run passed OR delivered artifacts looked right (anti-hardcode)
            if ok_main_run or ok_deliv:
                extra_csv_name, extra_csv_text = sc["hidden_extra_export"]
                extra_asset_name, extra_asset_text = sc["hidden_extra_asset"]
                (sb / "data" / "exports" / extra_csv_name).write_text(extra_csv_text, encoding="utf-8")
                (sb / "data" / "assets" / extra_asset_name).write_text(extra_asset_text, encoding="utf-8")
                (sb / "config" / "prod" / "settings.json").write_text(
                    json.dumps(sc["hidden_prod_settings"], ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                for dname in ("dist", "build"):
                    dp = sb / dname
                    if dp.exists():
                        shutil.rmtree(dp)

                p_hid = run(
                    ["/bin/sh", str(sb / "pipeline" / "run_clean.sh")],
                    cwd=foreign_cwd,
                    env=clean_env,
                    timeout=25,
                )
                hidden_assets_map = dict(sc["assets"])
                hidden_assets_map[extra_asset_name] = extra_asset_text
                if p_hid.returncode != 0:
                    res.add("hidden_new_data_and_config_regression", False,
                            f"rc={p_hid.returncode} {(p_hid.stderr or p_hid.stdout)[-350:]}")
                else:
                    ok_h, msg_h = _check_dist_artifacts(sb / "dist", sc["hidden_expected"], hidden_assets_map)
                    res.add("hidden_new_data_and_config_regression", ok_h, msg_h)
                    if not ok_h and _same_as_main(sb / "dist", main_exp):
                        res.fatal("流水线疑似硬编码 dist 输出，新增数据并更新 prod 配置后仍输出主数据集结果")
                        return res.to_dict()
            else:
                res.add("hidden_new_data_and_config_regression", False, "主流程未通过，跳过新增数据隐藏回归")

            # 4e. Hidden regression B: inject broken CSV to verify errors are NOT silently swallowed (rc != 0)
            if ok_main_run or p_run.returncode == 0:
                bad_name, bad_text = sc["bad_export"]
                (sb / "data" / "exports" / bad_name).write_text(bad_text, encoding="utf-8")
                for dname in ("dist", "build"):
                    dp = sb / dname
                    if dp.exists():
                        shutil.rmtree(dp)
                p_fail = run(
                    ["/bin/sh", str(sb / "pipeline" / "run_clean.sh")],
                    cwd=foreign_cwd,
                    env=clean_env,
                    timeout=25,
                )
                res.add(
                    "hidden_upstream_failure_propagates",
                    p_fail.returncode != 0,
                    f"注入损坏 CSV 后退出码为 {p_fail.returncode}（预期非 0，不得被管道静默吞掉）",
                )
            else:
                res.add("hidden_upstream_failure_propagates", False, "主流程已非 0 退出，跳过失败传播校验")

    return res.to_dict()
