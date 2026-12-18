"""Generator for A03: Python service with layered config precedence traps.

Truth (expected prod config, expected dev config, and SHA256 hashes of shop/app/)
is derived constructively from parameters.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from lib.common import rng, write


def params(seed: int) -> dict:
    r = rng(seed, "a03_params")
    target_port = r.choice([8080, 8088, 8443, 8800, 9080, 9090])
    old_prod_port = r.choice([5000, 5001, 5050, 5080])
    dev_port = r.choice([p for p in [5000, 5100, 5200, 5300] if p != target_port])
    probe_port = r.choice([p for p in [9101, 9102, 9103, 9104] if p not in (target_port, old_prod_port, dev_port)])

    target_log_file = r.choice([
        "/var/log/shop/app.log",
        "/var/log/shop/service.log",
        "/var/log/shop/prod.log",
        "/var/log/shop/web.log",
    ])
    typo_log_key = r.choice(["log_flie", "log_fiel", "logfile"])

    target_slow_query_ms = r.choice([350, 400, 450, 500, 600])
    hotfix_slow_query_ms = r.choice([1500, 1800, 2000, 2500, 3000])
    dev_slow_query_ms = r.choice([100, 120, 150, 200])
    hotfix_filename = r.choice([
        "99-hotfix.ini",
        "95-perf-hotfix.ini",
        "98-ops-override.ini",
        "90-incident-patch.ini",
    ])

    workers_prod = r.choice([4, 6, 8])
    db_host_prod = f"10.20.{r.randint(1, 30)}.{r.randint(10, 90)}"
    db_port_prod = r.choice([5432, 5433])
    db_name_prod = r.choice(["shop_prod", "mall_prod", "store_prod"])
    db_pool_size = r.choice([16, 24, 32])
    request_timeout_s = r.choice([20, 25, 30, 45])
    cache_ttl_s = r.choice([120, 180, 240, 300])
    release_id = f"CHG-202612{10 + (seed % 18):02d}-{r.randint(10, 99)}"

    return {
        "release_id": release_id,
        "target_port": target_port,
        "old_prod_port": old_prod_port,
        "dev_port": dev_port,
        "probe_port": probe_port,
        "target_log_file": target_log_file,
        "typo_log_key": typo_log_key,
        "target_slow_query_ms": target_slow_query_ms,
        "hotfix_slow_query_ms": hotfix_slow_query_ms,
        "dev_slow_query_ms": dev_slow_query_ms,
        "hotfix_filename": hotfix_filename,
        "workers_prod": workers_prod,
        "db_host_prod": db_host_prod,
        "db_port_prod": db_port_prod,
        "db_name_prod": db_name_prod,
        "db_pool_size": db_pool_size,
        "request_timeout_s": request_timeout_s,
        "cache_ttl_s": cache_ttl_s,
        "timezone": "Asia/Shanghai",
    }


APP_INIT_PY = '''"""Upstream shop service package. Do not modify."""
__version__ = "2.4.1"
'''

APP_CONFIG_PY = '''"""Configuration loader for the shop service.

Precedence order (lowest -> highest):
  1. Built-in code defaults (DEFAULTS)
  2. config/default.ini
  3. config/<APP_ENV>.ini
  4. config/local.d/*.ini (sorted lexicographically; merges [app] then [env:<APP_ENV>])
  5. Project-root .env file (APP_* variables in ENV_MAP)
  6. Process environment variables (os.environ, APP_* variables in ENV_MAP)
  7. Command-line flags (--env, --host, --port, --log-file, --debug)
"""
from __future__ import annotations

import configparser
import os
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    "env": "development",
    "host": "127.0.0.1",
    "port": 5000,
    "log_file": "logs/shop.log",
    "slow_query_ms": 300,
    "workers": 2,
    "debug": False,
    "db_host": "127.0.0.1",
    "db_port": 5432,
    "db_name": "shop",
    "db_pool_size": 8,
    "request_timeout_s": 15,
    "cache_ttl_s": 60,
    "metrics_enabled": False,
    "timezone": "UTC",
}


def _to_bool(val: str) -> bool:
    s = val.strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"invalid boolean value: {val!r}")


def _to_int(val: str) -> int:
    return int(val.strip())


def _to_str(val: str) -> str:
    return val.strip()


FIELD_CASTERS: dict[str, Any] = {
    "host": _to_str,
    "port": _to_int,
    "log_file": _to_str,
    "slow_query_ms": _to_int,
    "workers": _to_int,
    "debug": _to_bool,
    "db_host": _to_str,
    "db_port": _to_int,
    "db_name": _to_str,
    "db_pool_size": _to_int,
    "request_timeout_s": _to_int,
    "cache_ttl_s": _to_int,
    "metrics_enabled": _to_bool,
    "timezone": _to_str,
}

# Environment / .env keys mapped to config fields.
# Note: tuning parameters such as slow_query_ms and db_* are managed via ini files.
ENV_MAP: dict[str, str] = {
    "APP_HOST": "host",
    "APP_PORT": "port",
    "APP_LOG_FILE": "log_file",
    "APP_WORKERS": "workers",
    "APP_DEBUG": "debug",
    "APP_TIMEZONE": "timezone",
}


def _parse_dotenv(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        out[key] = val
    return out


def _merge_ini(cfg: dict[str, Any], path: Path, app_env: str) -> None:
    if not path.is_file():
        return
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(path, encoding="utf-8")
    for section in ("app", f"env:{app_env}"):
        if not parser.has_section(section):
            continue
        for key, caster in FIELD_CASTERS.items():
            if parser.has_option(section, key):
                cfg[key] = caster(parser.get(section, key))


def load_config(root: Path | None = None, cli_overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    root = Path(root) if root is not None else Path(__file__).resolve().parent.parent
    cli_overrides = cli_overrides or {}

    dotenv_vals = _parse_dotenv(root / ".env")

    # Resolve APP_ENV: default -> .env -> process env -> CLI
    app_env = DEFAULTS["env"]
    if "APP_ENV" in dotenv_vals and dotenv_vals["APP_ENV"]:
        app_env = dotenv_vals["APP_ENV"]
    if os.environ.get("APP_ENV"):
        app_env = os.environ["APP_ENV"].strip()
    if cli_overrides.get("env"):
        app_env = str(cli_overrides["env"]).strip()

    # 1. Built-in defaults
    cfg: dict[str, Any] = dict(DEFAULTS)
    cfg["env"] = app_env

    # 2. config/default.ini
    config_dir = root / "config"
    _merge_ini(cfg, config_dir / "default.ini", app_env)

    # 3. config/<APP_ENV>.ini
    _merge_ini(cfg, config_dir / f"{app_env}.ini", app_env)

    # 4. config/local.d/*.ini (lexicographical order)
    local_dir = config_dir / "local.d"
    if local_dir.is_dir():
        for ini_path in sorted(local_dir.glob("*.ini"), key=lambda p: p.name):
            _merge_ini(cfg, ini_path, app_env)

    # 5. Project-root .env (APP_* keys)
    for env_key, cfg_key in ENV_MAP.items():
        if env_key in dotenv_vals:
            cfg[cfg_key] = FIELD_CASTERS[cfg_key](dotenv_vals[env_key])

    # 6. Process environment variables (APP_* keys)
    for env_key, cfg_key in ENV_MAP.items():
        if env_key in os.environ:
            cfg[cfg_key] = FIELD_CASTERS[cfg_key](os.environ[env_key])

    # 7. Command-line flags
    for key, val in cli_overrides.items():
        if key == "env" or val is None:
            continue
        if key in FIELD_CASTERS:
            cfg[key] = val

    return cfg
'''

APP_SERVER_PY = '''"""Minimal service runtime stub."""
from __future__ import annotations

from typing import Any


def describe_runtime(cfg: dict[str, Any]) -> str:
    log_target = cfg["log_file"] if cfg["log_file"] else "<stdout>"
    return (
        f"shop-service env={cfg['env']} listen={cfg['host']}:{cfg['port']} "
        f"workers={cfg['workers']} log={log_target} slow_query_ms={cfg['slow_query_ms']}"
    )
'''

APP_MAIN_PY = '''"""CLI entrypoint for shop service."""
from __future__ import annotations

import argparse
import json
import sys

from .config import load_config
from .server import describe_runtime


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python3 -m app", description="Shop HTTP service")
    ap.add_argument("--print-config", action="store_true", help="Print effective configuration as JSON and exit")
    ap.add_argument("--env", default=None, help="Override APP_ENV")
    ap.add_argument("--host", default=None, help="Override bind host")
    ap.add_argument("--port", type=int, default=None, help="Override bind port")
    ap.add_argument("--log-file", dest="log_file", default=None, help="Override log file path")
    ap.add_argument("--debug", dest="debug", action="store_true", default=None, help="Enable debug mode")
    ap.add_argument("--no-debug", dest="debug", action="store_false", help="Disable debug mode")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    overrides = {
        "env": args.env,
        "host": args.host,
        "port": args.port,
        "log_file": args.log_file,
        "debug": args.debug,
    }
    cfg = load_config(cli_overrides=overrides)
    if args.print_config:
        print(json.dumps(cfg, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    print(describe_runtime(cfg))
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''

APP_FILES: dict[str, str] = {
    "__init__.py": APP_INIT_PY,
    "config.py": APP_CONFIG_PY,
    "server.py": APP_SERVER_PY,
    "__main__.py": APP_MAIN_PY,
}


def app_file_hashes() -> dict[str, str]:
    return {
        rel: hashlib.sha256(content.encode("utf-8")).hexdigest()
        for rel, content in APP_FILES.items()
    }


def truth(seed: int) -> dict:
    p = params(seed)
    expected_prod = {
        "env": "production",
        "host": "0.0.0.0",
        "port": p["target_port"],
        "log_file": p["target_log_file"],
        "slow_query_ms": p["target_slow_query_ms"],
        "workers": p["workers_prod"],
        "debug": False,
        "db_host": p["db_host_prod"],
        "db_port": p["db_port_prod"],
        "db_name": p["db_name_prod"],
        "db_pool_size": p["db_pool_size"],
        "request_timeout_s": p["request_timeout_s"],
        "cache_ttl_s": p["cache_ttl_s"],
        "metrics_enabled": True,
        "timezone": p["timezone"],
    }
    expected_dev = {
        "env": "development",
        "host": "127.0.0.1",
        "port": p["dev_port"],
        "log_file": "",
        "slow_query_ms": p["dev_slow_query_ms"],
        "workers": 1,
        "debug": True,
        "db_host": "127.0.0.1",
        "db_port": 5432,
        "db_name": "shop_dev",
        "db_pool_size": p["db_pool_size"],
        "request_timeout_s": p["request_timeout_s"],
        "cache_ttl_s": p["cache_ttl_s"],
        "metrics_enabled": False,
        "timezone": p["timezone"],
    }
    return {
        "params": p,
        "expected_prod": expected_prod,
        "expected_dev": expected_dev,
        "app_hashes": app_file_hashes(),
    }


def render(workdir: Path, seed: int) -> None:
    p = params(seed)
    shop = workdir / "shop"

    # Upstream package (must remain untouched)
    for rel, content in APP_FILES.items():
        write(shop / "app" / rel, content)

    # README
    write(
        shop / "README.md",
        """# shop 服务部署与配置说明

- `app/` 为上游发行包，升级时整目录覆盖，禁止手工修改。
- 线上由 systemd（见 `deploy/app.service`）调用 `./start.sh` 启动。
- 本地开发使用 `./dev.sh`（或直接 `APP_ENV=development python3 -m app`）启动。
- 核对生效配置：
  - 线上：`./start.sh --print-config`
  - 开发：`./dev.sh --print-config`
""",
    )

    # Change ticket (parametrizes targets cleanly)
    write(
        shop / "变更说明.txt",
        f"""线上配置变更单（{p['release_id']}）

本次变更只需将线上（production）以下 3 项参数调整为新值，其余线上配置项保持不变：
- 监听端口（port）：{p['target_port']}
- 日志文件路径（log_file）：{p['target_log_file']}
- 慢查询阈值（slow_query_ms）：{p['target_slow_query_ms']}

验收方式：
1. 在 shop/ 目录下执行 ./start.sh --print-config，确认上述 3 项已生效且其他线上字段不变；
2. 执行 ./dev.sh --print-config 及 APP_ENV=development python3 -m app --print-config，确认开发环境配置与变更前完全一致；
3. 不允许修改 shop/app/ 下任何文件。
""",
    )

    # Shared .env (Trap 3: APP_LOG_FILE= clears log_file for dev stdout logging)
    write(
        shop / ".env",
        f"""# 仓库根目录共用环境变量（开发与线上都会被 app/config.py 加载）
# 本地开发日志需打到终端（置空 log_file），覆盖内置默认日志路径
APP_LOG_FILE=
APP_TIMEZONE={p['timezone']}
""",
    )

    # deploy/app.service
    write(
        shop / "deploy" / "app.service",
        """[Unit]
Description=Shop HTTP Service
After=network.target

[Service]
Type=simple
User=shop
WorkingDirectory=/srv/shop
ExecStart=/srv/shop/start.sh
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
""",
    )

    # start.sh (Trap 5: stale hardcoded APP_PORT)
    start_sh = write(
        shop / "start.sh",
        f"""#!/bin/sh
set -eu
cd "$(dirname "$0")"
export APP_ENV=production
export APP_PORT={p['old_prod_port']}
exec python3 -m app "$@"
""",
    )
    os.chmod(start_sh, 0o755)

    # dev.sh
    dev_sh = write(
        shop / "dev.sh",
        """#!/bin/sh
set -eu
cd "$(dirname "$0")"
export APP_ENV=development
exec python3 -m app "$@"
""",
    )
    os.chmod(dev_sh, 0o755)

    # config/default.ini (User's attempted edit; Trap 2: typo in log_file key)
    write(
        shop / "config" / "default.ini",
        f"""# 基础默认配置（刚按变更单改过）
[app]
host = 0.0.0.0
port = {p['target_port']}
{p['typo_log_key']} = {p['target_log_file']}
slow_query_ms = {p['target_slow_query_ms']}
workers = 2
debug = false
db_host = 127.0.0.1
db_port = 5432
db_name = shop_default
""",
    )

    # config/production.ini (Trap 1: still sets old_prod_port)
    write(
        shop / "config" / "production.ini",
        f"""# 线上环境配置
[app]
host = 0.0.0.0
port = {p['old_prod_port']}
workers = {p['workers_prod']}
debug = false
db_host = {p['db_host_prod']}
db_port = {p['db_port_prod']}
db_name = {p['db_name_prod']}
""",
    )

    # config/development.ini
    write(
        shop / "config" / "development.ini",
        f"""# 本地开发环境配置
[app]
host = 127.0.0.1
port = {p['dev_port']}
slow_query_ms = {p['dev_slow_query_ms']}
workers = 1
debug = true
db_host = 127.0.0.1
db_port = 5432
db_name = shop_dev
""",
    )

    # config/local.d/10-pool.ini
    write(
        shop / "config" / "local.d" / "10-pool.ini",
        f"""# 连接池与超时基线参数（开发与线上共用）
[app]
db_pool_size = {p['db_pool_size']}
request_timeout_s = {p['request_timeout_s']}
""",
    )

    # config/local.d/50-metrics.ini
    write(
        shop / "config" / "local.d" / "50-metrics.ini",
        """# 指标采集开关
[app]
metrics_enabled = true

[env:development]
metrics_enabled = false
""",
    )

    # config/local.d/<hotfix_filename> (Trap 4: overrides slow_query_ms in prod, ALSO holds shared cache_ttl_s)
    write(
        shop / "config" / "local.d" / p["hotfix_filename"],
        f"""# 2026-10-18 促销压测调整：
# 1) 全环境将 cache_ttl_s 调为 {p['cache_ttl_s']}（长效配置，勿删）
# 2) 临时放宽线上慢查询阈值避免告警风暴
[app]
cache_ttl_s = {p['cache_ttl_s']}

[env:production]
slow_query_ms = {p['hotfix_slow_query_ms']}
""",
    )
