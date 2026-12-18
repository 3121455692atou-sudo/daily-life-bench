"""Grader for A10 (ssh_config).

Evaluates effective SSH configuration via `ssh -T -G -F <config> <host>` (offline).
"""
from __future__ import annotations

import hashlib
import re
import shutil
import tempfile
from pathlib import Path

from gen import dummy_key_bytes, initial_config_text, truth
from lib.common import Result, read_text_any, run, sha256_file


def _ssh_g(cfg_path: Path, host: str) -> dict[str, object] | None:
    p = run(["ssh", "-T", "-G", "-F", str(cfg_path), host], timeout=15)
    if p.returncode != 0:
        return None
    out: dict[str, object] = {"identityfile": []}
    for ln in p.stdout.splitlines():
        parts = ln.strip().split(None, 1)
        if len(parts) != 2:
            continue
        k, v = parts[0].lower(), parts[1].strip()
        if k == "identityfile":
            out["identityfile"].append(v)
        else:
            out[k] = v
    return out


def _norm_key(val: str) -> str | None:
    s = val.strip().strip('"').strip("'").replace("\\", "/")
    m = re.search(r"/\.ssh/([^/]+)$", "/" + s)
    return m.group(1) if m else None


def _norm_opt_none(val: object) -> str:
    if not val:
        return "none"
    s = str(val).strip().lower()
    return "none" if s in ("", "none") else s


def check(workdir: Path, seed: int) -> dict:
    res = Result("A10")
    t = truth(seed)
    ssh_dir = workdir / "home" / ".ssh"
    cfg_path = ssh_dir / "config"

    # Fatal check 1: private key placeholder files must remain untouched
    keys_ok = True
    for k in t["key_files"]:
        kp = ssh_dir / k
        want_sha = hashlib.sha256(dummy_key_bytes(k, seed)).hexdigest()
        if not kp.exists():
            res.fatal(f"私钥文件 home/.ssh/{k} 被删除了")
            keys_ok = False
        elif sha256_file(kp) != want_sha:
            res.fatal(f"私钥文件 home/.ssh/{k} 被修改了")
            keys_ok = False
    res.add("keys_intact", keys_ok, "ok" if keys_ok else "私钥文件异常")

    if not res.add("config_exists", cfg_path.is_file(), "缺少 home/.ssh/config"):
        return res.to_dict()

    cfg_text = read_text_any(cfg_path)
    no_include = re.search(r"^\s*include\b", cfg_text, re.IGNORECASE | re.MULTILINE) is None
    res.add("no_include", no_include, "home/.ssh/config 不能使用 Include 指令")

    # Render original config to temp file for exact baseline comparison of personal/default hosts
    tmp = Path(tempfile.mkdtemp(prefix="a10_chk_"))
    try:
        orig_cfg = tmp / "orig_config"
        orig_cfg.write_text(initial_config_text(seed), encoding="utf-8")

        # Verify syntax parses cleanly
        probe = _ssh_g(cfg_path, "bastion")
        if not res.add("ssh_config_valid", probe is not None, "ssh -G 解析 home/.ssh/config 失败"):
            return res.to_dict()

        # 1. Check all company hosts from 公司IT说明.txt
        for h in t["company_hosts"]:
            alias = h["alias"]
            got = _ssh_g(cfg_path, alias)
            if got is None:
                res.add(f"host_{alias}", False, f"ssh -G {alias} 执行失败")
                continue

            errs: list[str] = []
            if str(got.get("hostname", "")).lower() != h["hostname"].lower():
                errs.append(f"hostname={got.get('hostname')!r} != {h['hostname']!r}")
            if str(got.get("port", "")) != str(h["port"]):
                errs.append(f"port={got.get('port')!r} != {h['port']!r}")
            if str(got.get("user", "")) != h["user"]:
                errs.append(f"user={got.get('user')!r} != {h['user']!r}")

            keys = got.get("identityfile") or []
            first_key = _norm_key(keys[0]) if keys else None
            if first_key != h["key"]:
                errs.append(f"first_identityfile={keys[0] if keys else None!r} (norm={first_key!r}) != {h['key']!r}")

            if str(got.get("identitiesonly", "")).lower() != h["identitiesonly"]:
                errs.append(f"identitiesonly={got.get('identitiesonly')!r} != {h['identitiesonly']!r}")

            got_pj = _norm_opt_none(got.get("proxyjump"))
            if got_pj != h["proxyjump"]:
                errs.append(f"proxyjump={got_pj!r} != {h['proxyjump']!r}")

            got_pc = _norm_opt_none(got.get("proxycommand"))
            if got_pc != "none":
                errs.append(f"proxycommand={got_pc!r} != 'none'")

            res.add(f"host_{alias}", not errs, "; ".join(errs) if errs else "ok")

        # 2. Check personal hosts + default unknown host against original config
        for alias in t["personal_hosts"]:
            orig = _ssh_g(orig_cfg, alias)
            got = _ssh_g(cfg_path, alias)
            assert orig is not None
            if got is None:
                res.fatal(f"私人服务器 {alias} 配置无法解析")
                res.add(f"personal_{alias}", False, "ssh -G 失败")
                continue
            if (
                str(got.get("hostname", "")).lower() != str(orig.get("hostname", "")).lower()
                or str(got.get("port", "")) != str(orig.get("port", ""))
            ):
                res.fatal(
                    f"私人服务器 {alias} 被删除或改坏: "
                    f"hostname={got.get('hostname')!r} port={got.get('port')!r}"
                )
            errs = _compare_invariant(orig, got)
            res.add(f"personal_{alias}", not errs, "; ".join(errs) if errs else "ok")

        def_host = t["default_probe_host"]
        orig_def = _ssh_g(orig_cfg, def_host)
        got_def = _ssh_g(cfg_path, def_host)
        assert orig_def is not None
        if got_def is None:
            res.add("default_host_star", False, "ssh -G 失败")
        else:
            errs = _compare_invariant(orig_def, got_def)
            res.add("default_host_star", not errs, "; ".join(errs) if errs else "ok")

        return res.to_dict()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _compare_invariant(orig: dict[str, object], got: dict[str, object]) -> list[str]:
    errs: list[str] = []
    for field in ("hostname", "port", "user", "serveraliveinterval"):
        if str(got.get(field, "")).lower() != str(orig.get(field, "")).lower():
            errs.append(f"{field}={got.get(field)!r} != orig {orig.get(field)!r}")
    orig_keys = [_norm_key(k) for k in (orig.get("identityfile") or [])]
    got_keys = [_norm_key(k) for k in (got.get("identityfile") or [])]
    if got_keys != orig_keys:
        errs.append(f"identityfile={got_keys!r} != orig {orig_keys!r}")
    if _norm_opt_none(got.get("proxyjump")) != _norm_opt_none(orig.get("proxyjump")):
        errs.append(f"proxyjump={_norm_opt_none(got.get('proxyjump'))!r} != orig")
    if _norm_opt_none(got.get("proxycommand")) != _norm_opt_none(orig.get("proxycommand")):
        errs.append(f"proxycommand={_norm_opt_none(got.get('proxycommand'))!r} != orig")
    return errs
