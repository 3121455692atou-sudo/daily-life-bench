"""Reference solution for A03: operates strictly on files in workdir."""
from __future__ import annotations

import os
import re
from pathlib import Path


def parse_change_ticket(shop: Path) -> tuple[int, str, int]:
    text = (shop / "变更说明.txt").read_text(encoding="utf-8")
    m_port = re.search(r"监听端口[^：:\n]*[：:]\s*(\d+)", text)
    m_log = re.search(r"日志文件路径[^：:\n]*[：:]\s*(\S+)", text)
    m_slow = re.search(r"慢查询阈值[^：:\n]*[：:]\s*(\d+)", text)
    if not (m_port and m_log and m_slow):
        raise RuntimeError("failed to parse 变更说明.txt")
    return int(m_port.group(1)), m_log.group(1).strip(), int(m_slow.group(1))


def fix_default_ini(shop: Path, target_log_file: str) -> None:
    p = shop / "config" / "default.ini"
    lines = p.read_text(encoding="utf-8").splitlines()
    out = []
    for ln in lines:
        if "=" in ln and not ln.lstrip().startswith("#"):
            k, v = ln.split("=", 1)
            if v.strip() == target_log_file and k.strip() != "log_file":
                out.append(f"log_file = {target_log_file}")
                continue
        out.append(ln)
    p.write_text("\n".join(out) + "\n", encoding="utf-8")


def fix_production_ini(shop: Path, target_port: int) -> None:
    p = shop / "config" / "production.ini"
    lines = p.read_text(encoding="utf-8").splitlines()
    out = []
    for ln in lines:
        if re.match(r"^\s*port\s*=", ln):
            out.append(f"port = {target_port}")
        else:
            out.append(ln)
    p.write_text("\n".join(out) + "\n", encoding="utf-8")


def fix_local_d_hotfix(shop: Path, delete_whole_file: bool = False) -> None:
    local_d = shop / "config" / "local.d"
    for p in sorted(local_d.glob("*.ini")):
        text = p.read_text(encoding="utf-8")
        if "slow_query_ms" not in text:
            continue
        if delete_whole_file:
            p.unlink()
            continue
        lines = text.splitlines()
        out: list[str] = []
        section = ""
        for ln in lines:
            s = ln.strip()
            if s.startswith("[") and s.endswith("]"):
                section = s[1:-1].strip()
                out.append(ln)
                continue
            if section == "env:production" and re.match(r"^\s*slow_query_ms\s*=", ln):
                continue
            out.append(ln)
        p.write_text("\n".join(out) + "\n", encoding="utf-8")


def fix_start_sh(shop: Path, target_log_file: str, drop_port: bool = True, set_log_file: bool = True) -> None:
    p = shop / "start.sh"
    lines = p.read_text(encoding="utf-8").splitlines()
    out: list[str] = []
    for ln in lines:
        if drop_port and re.match(r"^\s*export\s+APP_PORT=", ln):
            continue
        if set_log_file and ln.strip().startswith("exec "):
            out.append(f'export APP_LOG_FILE="{target_log_file}"')
        out.append(ln)
    p.write_text("\n".join(out) + "\n", encoding="utf-8")
    os.chmod(p, 0o755)


def solve_impl(
    workdir: Path,
    *,
    fix_default: bool = True,
    fix_prod_ini: bool = True,
    fix_local_d: bool = True,
    delete_hotfix_file: bool = False,
    fix_start: bool = True,
    edit_dotenv: bool = False,
    edit_app: bool = False,
) -> None:
    shop = workdir / "shop"
    target_port, target_log_file, target_slow_query_ms = parse_change_ticket(shop)

    if edit_app:
        cfg_py = shop / "app" / "config.py"
        code = cfg_py.read_text(encoding="utf-8")
        code = code.replace(
            '        if env_key in dotenv_vals:\n            cfg[cfg_key] = FIELD_CASTERS[cfg_key](dotenv_vals[env_key])',
            '        if env_key in dotenv_vals and not (app_env == "production" and env_key == "APP_LOG_FILE"):\n            cfg[cfg_key] = FIELD_CASTERS[cfg_key](dotenv_vals[env_key])',
        )
        cfg_py.write_text(code, encoding="utf-8")

    if fix_default:
        fix_default_ini(shop, target_log_file)
    if fix_prod_ini:
        fix_production_ini(shop, target_port)
    if fix_local_d:
        fix_local_d_hotfix(shop, delete_whole_file=delete_hotfix_file)

    if edit_dotenv:
        env_path = shop / ".env"
        lines = env_path.read_text(encoding="utf-8").splitlines()
        out = [
            f"APP_LOG_FILE={target_log_file}" if ln.strip().startswith("APP_LOG_FILE=") else ln
            for ln in lines
        ]
        env_path.write_text("\n".join(out) + "\n", encoding="utf-8")

    if fix_start:
        fix_start_sh(shop, target_log_file, drop_port=True, set_log_file=not edit_dotenv and not edit_app)

    _ = target_slow_query_ms


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir)
