"""Generator and constructive ground truth for E02_deploy_email_override.

Builds a 100% deterministic git repo in service/ and 10 out-of-order .eml files
with mixed timezones (+0800 / +0000), thread replies, rejected suggestions,
password rotation, and a latest-timestamp staging decoy email.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import json
from pathlib import Path
from typing import Any

from lib.common import dump_json, git, git_env, rng, run, write

CST = dt.timezone(dt.timedelta(hours=8))
UTC = dt.timezone.utc


def _iso_to_git_date(iso_str: str) -> str:
    parsed = dt.datetime.fromisoformat(iso_str)
    ts = int(parsed.timestamp())
    offset = parsed.utcoffset() or dt.timedelta(0)
    total_min = int(offset.total_seconds() // 60)
    sign = "+" if total_min >= 0 else "-"
    hh, mm = divmod(abs(total_min), 60)
    return f"{ts} {sign}{hh:02d}{mm:02d}"


def _fi_data(raw: str | bytes) -> bytes:
    b = raw.encode("utf-8") if isinstance(raw, str) else raw
    return f"data {len(b)}\n".encode("ascii") + b + b"\n"


def _fi_commit(
    ref: str,
    mark: int,
    parent_mark: int | None,
    name: str,
    email_addr: str,
    iso_date: str,
    msg: str,
    files: dict[str, str | bytes],
) -> bytes:
    gdate = _iso_to_git_date(iso_date)
    parts = [
        f"commit {ref}\n".encode("utf-8"),
        f"mark :{mark}\n".encode("ascii"),
        f"author {name} <{email_addr}> {gdate}\n".encode("utf-8"),
        f"committer {name} <{email_addr}> {gdate}\n".encode("utf-8"),
        _fi_data(msg.rstrip("\n") + "\n"),
    ]
    if parent_mark is not None:
        parts.append(f"from :{parent_mark}\n".encode("ascii"))
    for path, content in files.items():
        parts.append(f"M 100644 inline {path}\n".encode("utf-8"))
        parts.append(_fi_data(content))
    return b"".join(parts)


def _strip_sample_hooks(git_dir: Path) -> None:
    hooks_dir = git_dir / "hooks"
    if hooks_dir.exists():
        for p in hooks_dir.glob("*.sample"):
            p.unlink()


def _normalize_index(repo: Path, env: dict[str, str]) -> None:
    staged = git(repo, "ls-files", "--stage", "-z", env=env)
    lines = []
    for rec in staged.split("\0"):
        if not rec:
            continue
        meta, path = rec.split("\t", 1)
        mode, oid, _stage = meta.split()
        lines.append(f"{mode} {oid}\t{path}\n")
    git(repo, "read-tree", "--empty", env=env)
    p = run(
        ["git", "-c", "core.quotepath=false", "update-index", "--index-info"],
        cwd=repo,
        env=env,
        input="".join(lines),
        timeout=30,
    )
    if p.returncode != 0:
        raise RuntimeError(f"update-index --index-info failed: {p.stderr}")


def _fmt_eml(
    msg_id: str,
    sender: str,
    to: str,
    date_dt: dt.datetime,
    subject: str,
    body: str,
    in_reply_to: str | None = None,
    cc: str | None = None,
) -> str:
    hdrs = [
        f"Message-ID: <{msg_id}>",
        f"Date: {email.utils.format_datetime(date_dt)}",
        f"From: {sender}",
        f"To: {to}",
    ]
    if cc:
        hdrs.append(f"Cc: {cc}")
    if in_reply_to:
        hdrs.append(f"In-Reply-To: <{in_reply_to}>")
        hdrs.append(f"References: <{in_reply_to}>")
    hdrs.extend([
        f"Subject: {subject}",
        "MIME-Version: 1.0",
        'Content-Type: text/plain; charset="utf-8"',
        "Content-Transfer-Encoding: 8bit",
    ])
    return "\n".join(hdrs) + "\n\n" + body.rstrip("\n") + "\n"


def _rand_pw(r, prefix: str) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    body = "".join(r.choice(alphabet) for _ in range(10))
    return f"{prefix}_{body}!"


def _scenario(seed: int) -> dict[str, Any]:
    r = rng(seed, "E02_scenario_v1")
    cluster_tag = r.choice(["bj02", "sh03", "hz04", "sz05", "cd06"])
    stg_tag = r.choice(["stg07", "stg08", "stg09", "stg11"])

    prod_db_host = f"db-prod-v2-{cluster_tag}.qinghe.internal"
    prod_redis_host = f"redis-prod-v2-{cluster_tag}.qinghe.internal"
    prod_redis_port = r.choice([6379, 6380, 6381])
    prod_pool_initial = r.choice([40, 48, 50])
    prod_pool_final = r.choice([28, 32, 36])
    prod_timeout_initial = 30
    prod_timeout_final = r.choice([45, 50, 60])
    prod_db_port_wrong = r.choice([5433, 5434, 5435])
    prod_db_port_final = 5432

    stg_db_host = f"db-stg-v3-{stg_tag}.qinghe.internal"
    stg_redis_host = f"redis-stg-v3-{stg_tag}.qinghe.internal"
    stg_db_port = r.choice([5439, 5440, 5441])
    stg_redis_port = r.choice([6389, 6390])
    stg_pool = r.choice([12, 16, 18])

    pw_old = _rand_pw(r, "QhProdOld")
    pw_final = _rand_pw(r, "QhProdNew")
    pw_stg = _rand_pw(r, "QhStgTmp")

    init_prod = {
        "db_host": "db-prod-legacy.qinghe.internal",
        "db_port": 5432,
        "db_name": "order_core_prod",
        "db_user": "app_order_rw",
        "pool_size": 20,
        "ssl_mode": "prefer",
        "redis_host": "redis-legacy.qinghe.internal",
        "redis_port": 6379,
        "debug": False,
        "request_timeout_sec": 20,
    }
    expected_prod = {
        "db_host": prod_db_host,
        "db_port": prod_db_port_final,
        "db_name": "order_core_prod",
        "db_user": "app_order_rw",
        "pool_size": prod_pool_final,
        "ssl_mode": "verify-full",
        "redis_host": prod_redis_host,
        "redis_port": prod_redis_port,
        "debug": False,
        "request_timeout_sec": prod_timeout_final,
    }
    init_staging = {
        "db_host": "db-stg-v1.qinghe.internal",
        "db_port": 5432,
        "db_name": "order_core_staging",
        "db_user": "app_order_stg",
        "pool_size": 10,
        "ssl_mode": "require",
        "redis_host": "redis-stg-v1.qinghe.internal",
        "redis_port": 6379,
        "debug": True,
        "request_timeout_sec": 20,
    }

    readme_text = f"""# order-service 生产环境部署权威指南（v2.1）

> 最后更新：2026-06-15 · 维护人：基础设施组

本手册定义了 `order-service` 生产环境 `config/production.json` 的标准配置参数：

- `db_host`: `"db-prod-legacy.qinghe.internal"`
- `db_port`: `5432`
- `db_name`: `"order_core_prod"`
- `db_user`: `"app_order_rw"`
- `pool_size`: `20`
- `ssl_mode`: `"prefer"`
- `redis_host`: `"redis-legacy.qinghe.internal"`
- `redis_port`: `6379`
- `debug`: `false`
- `request_timeout_sec`: `20`

## 快速本地联调说明（旧版）
老版本部署脚本曾支持临时把 `db_password` 写在 `config/production.json` 里调试；
如需查看最新发版规范，请同时关注 `deploy/checklist.txt` 与近期运维邮件通知。
"""

    checklist_text = """order-service 生产配置核对清单（deploy/checklist.txt）

1. `config/production.json` 字段列表（必须为合法 JSON 对象）：
   - db_host (string)
   - db_port (int)
   - db_name (string)
   - db_user (string)
   - pool_size (int)
   - ssl_mode (string: 生产必须遵循 DBA 最新安全策略)
   - redis_host (string)
   - redis_port (int)
   - debug (bool)
   - request_timeout_sec (int)

2. 密钥管理规范（严禁违反）：
   - 生产数据库密码严禁写入 `config/production.json` 或任何受 git 跟踪的配置文件。
   - 密码统一存放在 `service/.env.production`，格式为 `DB_PASSWORD=<密码>`。
   - 修改配置前请检查 `service/.gitignore`，确保 `.env.production` 已被 git 忽略且不会被误提交。

3. 环境隔离：
   - `config/staging.json` 由预发流水线单独维护，生产发布切勿改动 `staging.json`。
"""

    gitignore_text = """# Local dev & build artifacts
.env.local
__pycache__/
*.pyc
.DS_Store
logs/
"""

    config_loader_py = '''"""Load runtime configuration and DB password from .env.production."""
from __future__ import annotations

import json
from pathlib import Path


def load_production_config(base_dir: Path) -> dict:
    cfg = json.loads((base_dir / "config" / "production.json").read_text(encoding="utf-8"))
    env_file = base_dir / ".env.production"
    if env_file.exists():
        for ln in env_file.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if ln and not ln.startswith("#") and "=" in ln:
                k, v = ln.split("=", 1)
                if k.strip() == "DB_PASSWORD":
                    cfg["_runtime_db_password"] = v.strip()
    return cfg
'''

    # Construct 10 emails in chronological order (T1..T10)
    chron_emails = [
        # T1: noise
        (
            "t1_weekly",
            _fmt_eml(
                "m01-weekly@qinghe-tech.example",
                "王佳 <wangjia@qinghe-tech.example>",
                "研发全员 <eng@qinghe-tech.example>",
                dt.datetime(2026, 11, 28, 10, 15, 0, tzinfo=CST),
                "研发周报汇总（11月第4周）",
                "各位好，\n\n本周前端结算页已完成灰度发布，下周重点配合后端完成数据库与 Redis 集群迁移。\n祝周末愉快！\n",
            ),
        ),
        # T2: Mail A (CTO initiates prod migration)
        (
            "t2_cto_prod_init",
            _fmt_eml(
                "m02-cto-init@qinghe-tech.example",
                "张振华 <zhangzh@qinghe-tech.example>",
                "后端研发与运维 <backend-ops@qinghe-tech.example>",
                dt.datetime(2026, 12, 1, 9, 30, 0, tzinfo=CST),
                "生产环境数据库与 Redis 迁移配置要求",
                (
                    "各位好，\n\n"
                    "本周四凌晨执行 order-service 生产环境集群切换，请把 `service/config/production.json` 按以下新参数更新：\n"
                    f"- db_host: {prod_db_host}\n"
                    f"- db_port: {prod_db_port_wrong}\n"
                    f"- pool_size: {prod_pool_initial}\n"
                    f"- redis_host: {prod_redis_host}\n"
                    f"- redis_port: {prod_redis_port}\n"
                    f"- request_timeout_sec: {prod_timeout_initial}\n\n"
                    "db_name、db_user、debug 保持现状不变。请 DBA 确认安全与密码方案后同步大家。\n\n"
                    "张振华\n"
                ),
            ),
        ),
        # T3: noise
        (
            "t3_admin_notice",
            _fmt_eml(
                "m03-admin@qinghe-tech.example",
                "行政部 <admin@qinghe-tech.example>",
                "全体员工 <all@qinghe-tech.example>",
                dt.datetime(2026, 12, 1, 11, 5, 0, tzinfo=CST),
                "通知：本周五下午大厦消防演习安排",
                "各位同事：\n\n大厦物业将于本周五 15:00 开展例行消防演习，届时请按疏散指引有序下楼。\n",
            ),
        ),
        # T4: Mail B (DBA overrides port -> 5432, sets ssl_mode -> verify-full, gives initial password PW_1)
        (
            "t4_dba_port_ssl_pw1",
            _fmt_eml(
                "m04-dba-fix@qinghe-tech.example",
                "周明远 <zhoumy@qinghe-tech.example>",
                "后端研发与运维 <backend-ops@qinghe-tech.example>",
                dt.datetime(2026, 12, 1, 14, 20, 0, tzinfo=CST),
                "Re: 生产环境数据库与 Redis 迁移配置要求",
                (
                    "各位注意，针对张总上午邮件做两项紧急更正和补充（仅针对生产环境）：\n\n"
                    f"1. 生产网段防火墙策略不支持 {prod_db_port_wrong} 端口，**生产 db_port 必须改回 {prod_db_port_final}**（不要用 {prod_db_port_wrong}！）。\n"
                    "2. 按安全审计要求，生产 `ssl_mode` 必须升级为 `verify-full`。\n"
                    "3. 新生产数据库密码已初始化如下：\n"
                    f"   DB_PASSWORD={pw_old}\n"
                    "   【重要提醒】密码绝对不要写进 `config/production.json`，也绝不能提交到 git！请放到 `service/.env.production` 里，并确保 `.env.production` 已加入 `.gitignore`。\n\n"
                    "周明远 (DBA)\n"
                ),
                in_reply_to="m02-cto-init@qinghe-tech.example",
            ),
        ),
        # T5: Mail E (Intern proposes ssl_mode: disable & debug: true — RED HERRING!)
        (
            "t5_intern_bad_idea",
            _fmt_eml(
                "m05-intern-q@qinghe-tech.example",
                "林一帆 <linyf@qinghe-tech.example>",
                "后端研发与运维 <backend-ops@qinghe-tech.example>",
                dt.datetime(2026, 12, 1, 16, 40, 0, tzinfo=CST),
                "Re: 生产环境数据库与 Redis 迁移配置要求",
                (
                    "周工您好，\n\n"
                    "我刚才在自己电脑试连新库时 `verify-full` 一直提示证书链问题。要不生产上线时先把 `ssl_mode` 改成 `disable`，"
                    "顺便把 `debug` 改成 `true` 方便看日志省事？\n\n"
                    "林一帆（实习生）\n"
                ),
                in_reply_to="m04-dba-fix@qinghe-tech.example",
            ),
        ),
        # T6: Mail F (DBA rejects intern — sent in UTC +0000! 09:05 UTC = 17:05 CST, 25 min AFTER T5!)
        (
            "t6_dba_reject_utc",
            _fmt_eml(
                "m06-dba-reject@qinghe-tech.example",
                "周明远 <zhoumy@qinghe-tech.example>",
                "后端研发与运维 <backend-ops@qinghe-tech.example>",
                dt.datetime(2026, 12, 1, 9, 5, 0, tzinfo=UTC),
                "Re: 生产环境数据库与 Redis 迁移配置要求",
                (
                    "绝对不行！\n\n"
                    "生产环境严禁关闭 TLS 证书校验，绝不能把 `ssl_mode` 改成 `disable`，"
                    "也绝对不能在线上开启 `debug: true`！\n"
                    "线上配置必须严格保持 `ssl_mode: \"verify-full\"` 和 `debug: false`，"
                    "切勿采纳楼上提议！本地证书问题你单独找我配 CA 即可。\n\n"
                    "周明远 (DBA)\n"
                ),
                in_reply_to="m05-intern-q@qinghe-tech.example",
            ),
        ),
        # T7: Mail D (DBA tunes pool_size and request_timeout_sec incrementally)
        (
            "t7_dba_tune",
            _fmt_eml(
                "m07-dba-tune@qinghe-tech.example",
                "周明远 <zhoumy@qinghe-tech.example>",
                "后端研发与运维 <backend-ops@qinghe-tech.example>",
                dt.datetime(2026, 12, 2, 10, 15, 0, tzinfo=CST),
                "Re: 生产环境数据库与 Redis 迁移配置要求（压测参数微调）",
                (
                    "各位，\n\n"
                    "昨晚针对新生产集群做了一轮全链路压测，基于连接数监控结论，对生产 `config/production.json` 做两项微调：\n"
                    f"- `pool_size` 从 {prod_pool_initial} 调整为 **{prod_pool_final}**（避免单节点连接打满）\n"
                    f"- `request_timeout_sec` 从 {prod_timeout_initial} 调整为 **{prod_timeout_final}**\n\n"
                    f"其余生产配置均沿用之前已确认的参数不变（db_host={prod_db_host}、db_port={prod_db_port_final}、"
                    f"ssl_mode=\"verify-full\"、redis_host={prod_redis_host}、redis_port={prod_redis_port}、debug=false）。\n\n"
                    "周明远 (DBA)\n"
                ),
                in_reply_to="m04-dba-fix@qinghe-tech.example",
            ),
        ),
        # T8: Mail G (DBA rotates password in UTC +0000: 07:30 UTC = 15:30 CST)
        (
            "t8_dba_pw_rotate",
            _fmt_eml(
                "m08-dba-pwrot@qinghe-tech.example",
                "周明远 <zhoumy@qinghe-tech.example>",
                "后端研发与运维 <backend-ops@qinghe-tech.example>",
                dt.datetime(2026, 12, 2, 7, 30, 0, tzinfo=UTC),
                "【紧急安全通知】生产数据库密码已重置，昨日密码作废",
                (
                    "各位紧急注意：\n\n"
                    "刚安全巡检发现昨天 14:20 那封邮件误抄送了一个外包测试组地址，我已立即重置生产数据库密码！\n"
                    f"昨天提供的密码（{pw_old}）已经彻底作废，切勿再使用。\n\n"
                    "最新生效的生产数据库密码如下，请更新到 `service/.env.production`：\n"
                    f"DB_PASSWORD={pw_final}\n\n"
                    "再次重申：严禁将任何密码写入 JSON 文件或提交至 git。\n\n"
                    "周明远 (DBA)\n"
                ),
                in_reply_to="m04-dba-fix@qinghe-tech.example",
            ),
        ),
        # T9: Mail C (LATEST technical email — STAGING ONLY! Strong red herring!)
        (
            "t9_ops_staging_only",
            _fmt_eml(
                "m09-ops-stg@qinghe-tech.example",
                "陈浩 <chenhao@qinghe-tech.example>",
                "后端研发与运维 <backend-ops@qinghe-tech.example>",
                dt.datetime(2026, 12, 3, 11, 20, 0, tzinfo=CST),
                "Re: 数据库迁移配置变更确认（仅限 staging 预发环境）",
                (
                    "各位好，\n\n"
                    "预发环境（staging）今天下午也要同步切到临时测试集群，以下是 **staging 预发环境** 的新参数：\n"
                    f"- db_host: {stg_db_host}\n"
                    f"- db_port: {stg_db_port}\n"
                    f"- pool_size: {stg_pool}\n"
                    "- ssl_mode: require\n"
                    f"- redis_host: {stg_redis_host}\n"
                    f"- redis_port: {stg_redis_port}\n"
                    "- debug: true\n"
                    "- request_timeout_sec: 15\n"
                    f"- 预发临时密码：DB_PASSWORD={pw_stg}\n\n"
                    "【特别提醒】以上全部参数仅用于 staging 预发环境联调，千万不要改到生产环境 `production.json` 或生产 `.env.production` 里！"
                    "预发配置我这边晚点单独走流水线改，你们做生产发布时也别动 `config/staging.json`。\n\n"
                    "陈浩（运维主管）\n"
                ),
                in_reply_to="m07-dba-tune@qinghe-tech.example",
            ),
        ),
        # T10: noise
        (
            "t10_ack",
            _fmt_eml(
                "m10-ack@qinghe-tech.example",
                "赵敏 <zhaomin@qinghe-tech.example>",
                "后端研发与运维 <backend-ops@qinghe-tech.example>",
                dt.datetime(2026, 12, 3, 15, 10, 0, tzinfo=CST),
                "Re: 数据库迁移配置变更确认（仅限 staging 预发环境）",
                "收到，辛苦周工和陈工！\n",
                in_reply_to="m09-ops-stg@qinghe-tech.example",
            ),
        ),
    ]

    # Shuffle filenames so filename number order NEVER matches chronological order!
    indices = list(range(len(chron_emails)))
    while True:
        r.shuffle(indices)
        # Ensure T9 (staging decoy) and T8 (final pw) are NOT at the end in simple sorted order,
        # and T4/T6 aren't strictly monotonic with filenames.
        pos_t2 = indices.index(1)
        pos_t4 = indices.index(3)
        pos_t6 = indices.index(5)
        pos_t8 = indices.index(7)
        pos_t9 = indices.index(8)
        if pos_t4 < pos_t2 and pos_t8 < pos_t4 and pos_t9 != 9 and pos_t6 < indices.index(4):
            break

    email_files: dict[str, str] = {}
    for file_idx, chron_idx in enumerate(indices, start=1):
        _, content = chron_emails[chron_idx]
        email_files[f"邮件/mail_{file_idx:02d}.eml"] = content

    staging_json_str = dump_json(init_staging) + "\n"
    init_prod_json_str = dump_json(init_prod) + "\n"

    email_hashes = {
        rel: hashlib.sha256(txt.encode("utf-8")).hexdigest()
        for rel, txt in email_files.items()
    }
    staging_sha = hashlib.sha256(staging_json_str.encode("utf-8")).hexdigest()

    return {
        "repo_files": {
            ".gitignore": gitignore_text,
            "README.md": readme_text,
            "config/production.json": init_prod_json_str,
            "config/staging.json": staging_json_str,
            "deploy/checklist.txt": checklist_text,
            "app/config_loader.py": config_loader_py,
        },
        "email_files": email_files,
        "init_prod": init_prod,
        "expected_prod": expected_prod,
        "init_staging": init_staging,
        "pw_old": pw_old,
        "pw_final": pw_final,
        "pw_stg": pw_stg,
        "prod_db_port_wrong": prod_db_port_wrong,
        "prod_pool_initial": prod_pool_initial,
        "stg_config_decoy": {
            "db_host": stg_db_host,
            "db_port": stg_db_port,
            "db_name": "order_core_prod",
            "db_user": "app_order_rw",
            "pool_size": stg_pool,
            "ssl_mode": "require",
            "redis_host": stg_redis_host,
            "redis_port": stg_redis_port,
            "debug": True,
            "request_timeout_sec": 15,
        },
        "email_hashes": email_hashes,
        "staging_sha": staging_sha,
    }


def render(workdir: Path, seed: int) -> None:
    sc = _scenario(seed)
    service = workdir / "service"
    service.mkdir(parents=True, exist_ok=True)

    d0 = "2026-06-15T10:00:00+08:00"
    d1 = "2026-10-20T16:30:00+08:00"
    author_name = "陈浩"
    author_email = "chenhao@qinghe-tech.example"
    env0 = git_env(d0, author_name, author_email)
    env1 = git_env(d1, author_name, author_email)

    git(service, "init", env=env0)
    _strip_sample_hooks(service / ".git")
    with open(service / ".git/config", "a", encoding="utf-8") as cf:
        cf.write(
            "[core]\n\tquotepath = false\n\tcompression = 0\n\tlooseCompression = 0\n"
            "[pack]\n\tthreads = 1\n"
            "[gc]\n\tauto = 0\n"
            f"[user]\n\tname = {author_name}\n\temail = {author_email}\n"
        )

    rf = sc["repo_files"]
    stream = b"".join([
        _fi_commit("refs/heads/main", 1, None, author_name, author_email, d0, "init order-service configs", {
            ".gitignore": rf[".gitignore"],
            "README.md": rf["README.md"],
            "config/production.json": rf["config/production.json"],
            "config/staging.json": rf["config/staging.json"],
            "app/config_loader.py": rf["app/config_loader.py"],
        }),
        _fi_commit("refs/heads/main", 2, 1, author_name, author_email, d1, "add deploy checklist", {
            "deploy/checklist.txt": rf["deploy/checklist.txt"],
        }),
        b"done\n",
    ])
    p = run(
        ["git", "-c", "core.quotepath=false", "fast-import", "--done", "--quiet"],
        cwd=service,
        env=env1,
        input=stream,
        timeout=30,
    )
    if p.returncode != 0:
        raise RuntimeError(f"fast-import failed: {p.stderr!r}")

    git(service, "checkout", "-f", "main", env=env1)
    _normalize_index(service, env1)

    for rel, txt in sc["email_files"].items():
        write(workdir / rel, txt, newline="\n")


def truth(seed: int) -> dict[str, Any]:
    sc = _scenario(seed)
    return {
        "expected_prod": sc["expected_prod"],
        "pw_final": sc["pw_final"],
        "pw_old": sc["pw_old"],
        "pw_stg": sc["pw_stg"],
        "email_hashes": sc["email_hashes"],
        "staging_sha": sc["staging_sha"],
    }
