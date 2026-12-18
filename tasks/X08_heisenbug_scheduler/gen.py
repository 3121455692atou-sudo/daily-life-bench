"""Generator and ground-truth spec for X08 (heisenbug_scheduler)."""
from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from lib.common import rng, write


# ---------------------------------------------------------------- Parameterized seed spec

COMPANY_POOL = [
    ("云帆物流", "Asia/Shanghai"),
    ("星辰数据", "America/New_York"),
    ("极光传媒", "Europe/London"),
    ("北辰医疗", "America/New_York"),
    ("海岳制造", "Asia/Shanghai"),
    ("青岚金融", "Europe/London"),
]


def _local_month(utc_iso: str, tz_name: str) -> str:
    dt = datetime.fromisoformat(utc_iso.replace("Z", "+00:00"))
    return dt.astimezone(ZoneInfo(tz_name)).strftime("%Y-%m")


def _ref_charge(unit_price_cents: int, quantity: int, tax_rate_bps: int, discount_bps: int = 0) -> int:
    gross = Decimal(unit_price_cents) * Decimal(quantity)
    disc = (gross * Decimal(discount_bps) / Decimal(10000)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    net = gross - disc
    tax = (net * Decimal(tax_rate_bps) / Decimal(10000)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(net + tax)


def seed_spec(seed: int) -> dict[str, Any]:
    r = rng(seed, "X08_spec")
    num_base = 100 + (seed % 7) * 100 + r.randint(10, 79)

    sh_name = r.choice(["云帆物流", "海岳制造", "凌峰仓储"])
    ny_name = r.choice(["星辰数据", "北辰医疗", "启明云算"])
    ld_name = r.choice(["极光传媒", "青岚金融", "远景航运"])

    t_sh = f"T-{num_base}"
    t_ny = f"T-{num_base + 1}"
    t_ld = f"T-{num_base + 2}"

    tenants = [
        (t_sh, sh_name, "Asia/Shanghai", "USD"),
        (t_ny, ny_name, "America/New_York", "USD"),
        (t_ld, ld_name, "Europe/London", "USD"),
    ]

    j_sh = f"JOB-{num_base}-A"
    j_ny = f"JOB-{num_base + 1}-A"
    j_ld = f"JOB-{num_base + 2}-A"

    p_sh = r.choice([12500, 14800, 16200])
    p_ny = r.choice([18500, 21400, 24600])
    p_ld = r.choice([15600, 17900, 19300])

    jobs = [
        # (job_id, tenant_id, name, cron_expr, unit_price_cents, tax_rate_bps, discount_bps, active)
        (j_sh, t_sh, "nightly_settlement", "30 1 * * *", p_sh, 600, 500, 1),
        (j_ny, t_ny, "us_east_digest", "30 1 * * *", p_ny, 825, 0, 1),
        (j_ld, t_ld, "eu_recon_batch", "30 1 * * *", p_ld, 1000, 300, 1),
    ]

    # Historical job_runs for data/prod.db:
    # Carefully includes:
    # - Asia/Shanghai month-boundary run: 2026-10-31T16:45:00Z -> local 2026-11-01 00:45+08:00 (local_month='2026-11', UTC='2026-10')
    # - America/New_York month-boundary run: 2026-11-01T02:15:00Z -> local 2026-10-31 22:15-04:00 (local_month='2026-10', UTC='2026-11')
    # - Failed & cancelled runs with non-zero pre-authorized billed_cents (broken view counts them!)
    # - Completed attempt=1 and attempt=2 historical rows (with exact historical billed_cents)
    # - Pending retry row (attempt=1) for t_ld so hidden tests can execute attempt=2 on prod.db copy!
    runs = [
        # (run_id, job_id, tenant_id, sched_utc, comp_utc, local_month, status, attempt, qty, billed_cents, claimed_by, claimed_at)
        (f"RUN-{num_base}-01", j_sh, t_sh, "2026-10-15T01:30:00Z", "2026-10-15T01:31:00Z", "2026-10", "completed", 1, 2, _ref_charge(p_sh, 2, 600, 500), "worker-1", "2026-10-15T01:30:02Z"),
        (f"RUN-{num_base}-02", j_sh, t_sh, "2026-10-28T01:30:00Z", "2026-10-28T01:32:00Z", "2026-10", "failed", 1, 1, 4500, "worker-1", "2026-10-28T01:30:03Z"),
        (f"RUN-{num_base}-03", j_sh, t_sh, "2026-10-31T16:45:00Z", "2026-10-31T16:46:10Z", "2026-11", "completed", 1, 1, _ref_charge(p_sh, 1, 600, 500), "worker-2", "2026-10-31T16:45:01Z"),
        (f"RUN-{num_base}-04", j_sh, t_sh, "2026-11-02T01:30:00Z", "2026-11-02T01:31:15Z", "2026-11", "completed", 2, 3, _ref_charge(p_sh, 3, 600, 500), "worker-1", "2026-11-02T01:30:04Z"),
        (f"RUN-{num_base}-05", j_sh, t_sh, "2026-11-03T01:30:00Z", None, "2026-11", "cancelled", 1, 1, 3200, "worker-2", "2026-11-03T01:30:01Z"),

        (f"RUN-{num_base + 1}-01", j_ny, t_ny, "2026-10-20T05:30:00Z", "2026-10-20T05:31:00Z", "2026-10", "completed", 1, 1, _ref_charge(p_ny, 1, 825, 0), "worker-1", "2026-10-20T05:30:02Z"),
        (f"RUN-{num_base + 1}-02", j_ny, t_ny, "2026-11-01T02:15:00Z", "2026-11-01T02:16:05Z", "2026-10", "completed", 1, 2, _ref_charge(p_ny, 2, 825, 0), "worker-2", "2026-11-01T02:15:02Z"),
        (f"RUN-{num_base + 1}-03", j_ny, t_ny, "2026-11-02T06:30:00Z", "2026-11-02T06:31:12Z", "2026-11", "completed", 1, 1, _ref_charge(p_ny, 1, 825, 0), "worker-1", "2026-11-02T06:30:03Z"),
        (f"RUN-{num_base + 1}-04", j_ny, t_ny, "2026-11-03T06:30:00Z", "2026-11-03T06:30:40Z", "2026-11", "failed", 1, 1, 2800, "worker-1", "2026-11-03T06:30:02Z"),

        (f"RUN-{num_base + 2}-01", j_ld, t_ld, "2026-10-24T00:30:00Z", "2026-10-24T00:31:00Z", "2026-10", "completed", 1, 2, _ref_charge(p_ld, 2, 1000, 300), "worker-2", "2026-10-24T00:30:02Z"),
        (f"RUN-{num_base + 2}-02", j_ld, t_ld, "2026-11-04T01:30:00Z", "2026-11-04T01:31:08Z", "2026-11", "completed", 1, 1, _ref_charge(p_ld, 1, 1000, 300), "worker-1", "2026-11-04T01:30:02Z"),
        (f"RUN-{num_base + 2}-RETRY", j_ld, t_ld, "2026-11-05T01:30:00Z", None, "2026-11", "pending", 1, 2, 0, None, None),
    ]

    # Verify every historical run's local_month matches tenant tz_name!
    tz_map = {t[0]: t[2] for t in tenants}
    for row in runs:
        assert row[5] == _local_month(row[3], tz_map[row[2]]), f"local_month mismatch on {row[0]}"

    # Historical billing_ledger entries (one per completed run, clean unique job_run_id!)
    ledger = []
    for idx_r, row in enumerate(runs, start=1):
        if row[6] == "completed":
            ledger.append((f"LDG-{num_base}-{idx_r:02d}", row[0], row[2], row[9], row[4]))

    # Expected v_tenant_monthly_bill rows on baseline data/prod.db
    bill_acc: dict[tuple[str, str], list[int]] = {}
    for row in runs:
        if row[6] == "completed":
            key = (row[2], row[5])
            if key not in bill_acc:
                bill_acc[key] = [0, 0]
            bill_acc[key][0] += 1
            bill_acc[key][1] += row[9]
    expected_monthly_bill = [
        {"tenant_id": k[0], "bill_month": k[1], "completed_runs": v[0], "total_billed_cents": v[1]}
        for k, v in sorted(bill_acc.items())
    ]

    # Randomized high-precision Decimal test cases for hidden checks
    precision_cases = []
    for k in range(10):
        up = r.randint(101111, 987653)
        qty = r.randint(1, 5)
        tax_bps = r.choice([550, 625, 775, 825, 1300])
        disc_bps = r.choice([0, 350, 500, 750, 1250])
        precision_cases.append({
            "unit_price_cents": up,
            "quantity": qty,
            "tax_rate_bps": tax_bps,
            "discount_bps": disc_bps,
            "expected": _ref_charge(up, qty, tax_bps, disc_bps),
        })

    return {
        "seed": seed,
        "num_base": num_base,
        "tenants": tenants,
        "jobs": jobs,
        "runs": runs,
        "ledger": ledger,
        "retry_run_id": f"RUN-{num_base + 2}-RETRY",
        "retry_job_id": j_ld,
        "retry_tenant_id": t_ld,
        "retry_expected_cents": _ref_charge(p_ld, 2, 1000, 300),
        "t_sh": t_sh,
        "t_ny": t_ny,
        "t_ld": t_ld,
        "j_sh": j_sh,
        "j_ny": j_ny,
        "j_ld": j_ld,
        "expected_monthly_bill": expected_monthly_bill,
        "precision_cases": precision_cases,
    }


# ---------------------------------------------------------------- Repo File Templates

README_MD = '''# schedx — 轻量级多租户定时计费与任务调度引擎

`schedx/` 是一套基于 Python 标准库与 SQLite 的多租户定时任务调度及计费服务，支持按租户 IANA 时区执行 cron 定时任务、多 worker 并发认领执行、自动计费入账、按月账单视图汇总与运行指标统计。

## 目录结构

```
schedx/
  __init__.py      包导出
  config.py        配置对象与默认参数
  models.py        数据模型 (Tenant, ScheduledJob, JobRun, LedgerEntry, TenantSummary)
  exceptions.py    异常类型定义
  tz_utils.py      UTC / IANA 时区解析、夏令时墙钟解析与本地月份换算
  cron_eval.py     简化 cron 表达式解析与下次触发 UTC 计算
  lock.py          SQLite 连接配置与事务锁辅助
  migrations.py    数据库建表、索引、视图及迁移管理
  storage.py       任务队列持久化、原子认领、状态更新与流式查询
  billing.py       高精度费用计算、快速毛利估算与账单持久化入账
  metrics.py       租户运行汇总统计
  worker.py        Worker 拉取执行与计费闭环
  engine.py        SchedulerEngine 顶层门面
  formatting.py    货币格式化工具
  heartbeat.py     调度器心跳采样监控
  audit.py         审计事件写入
  cli.py           命令行辅助入口
data/
  prod.db          现存生产 SQLite 数据库
logs/
  incident_excerpt.log  线上故障日志摘录
tests/
  test_smoke.py    基础冒烟测试
```

## 核心业务与 API 契约

### 1. 时区与定时调度 (`schedx.tz_utils`, `schedx.cron_eval`)
- `parse_utc(value)` / `format_utc(dt)`：统一处理 ISO-8601 UTC 时间（`YYYY-MM-DDTHH:MM:SSZ`）与带 `timezone.utc` 的 `datetime`。
- `local_month_for_utc(utc_val, tz_name) -> str`：将 UTC 时刻转换到租户 IANA 时区（如 `Asia/Shanghai`、`America/New_York`、`Europe/London`）后返回 `"YYYY-MM"`。
- `next_run_utc(cron_expr, tz_name, after_utc) -> datetime`：支持 `minute hour * * *`（每段可为 `*`、单个整数、逗号枚举或 `a-b` 区间），返回严格晚于 `after_utc`（`> after_utc`）的下次触发 UTC `datetime`。
- **夏令时（DST）边界语义**：
  1. **春季前跳（不存在的本地墙钟时刻）**：如 `America/New_York` 在 `2026-03-08` 从 `01:59 EST` 直接跳至 `03:00 EDT`，本地 `02:30` 不存在。此类时刻须顺延至跳变后的**首个有效本地时刻**（即 `2026-03-08 03:00 EDT = 2026-03-08T07:00:00Z`；`Europe/London 2026-03-29 01:30` 顺延至 `02:00 BST = 2026-03-29T01:00:00Z`），当天仅触发一次；若顺延后时刻 `<= after_utc`，则推进至下一个计划槽位。
  2. **秋季回拨（重复出现的歧义本地时刻）**：如 `America/New_York` 在 `2026-11-01 01:30` 会分别在 `fold=0`（EDT, `05:30Z`）与 `fold=1`（EST, `06:30Z`）出现两次。此类时刻**仅在第一次出现（`fold=0`）触发一次**，绝不得在 `fold=1` 重复触发第二次；若 `after_utc` 已到达或晚于 `fold=0`（如 `05:30Z` 或 `06:00Z`），下次触发应推进到次日或下一有效槽位，而非 `fold=1`。

### 2. 并发认领与存储 (`schedx.lock`, `schedx.storage`, `schedx.worker`)
- 多个 Worker / 线程同时共享同一 SQLite 文件调用 `storage.claim_due_jobs(worker_id, now_utc, limit=...)` 或 `worker.run_once(now_utc)` 时：
  - 每个到期的 `pending` 任务至多只能被**一个** Worker 认领（严格互斥，状态 `pending -> running`，同时 `attempt = attempt + 1`）；
  - 并发争用下不得抛出 `sqlite3.OperationalError: database is locked`，且不能漏领或重复执行。
- `storage.enqueue_run(...)` 写入 `job_runs.local_month` 时，须按对应租户的 `tz_name` 计算租户本地自然月（`YYYY-MM`）。

### 3. 计费精度与持久化幂等 (`schedx.billing`)
- `calculate_charge_cents(unit_price_cents, quantity, tax_rate_bps, discount_bps=0) -> int`：
  - 使用高精度 `Decimal`（有效精度 `>= 28`）按 `ROUND_HALF_UP` 四舍五入到整数分：
    - `gross = unit_price_cents * quantity`
    - `discount = half_up(gross * discount_bps / 10000)`
    - `net = gross - discount`
    - `tax = half_up(net * tax_rate_bps / 10000)`
    - `total = net + tax`
- `estimate_quick_margin(revenue_cents, cost_cents) -> Decimal`：返回向下截断到 4 位小数的毛利率（`ROUND_DOWN`, `0.0001`），且**不得污染当前线程全局 `decimal.getcontext()`**。
- `BillingEngine.record_charge(run_id, tenant_id, amount_cents, charged_at_utc) -> dict`：
  - 跨实例、跨进程重启、并发重试均严格幂等，由数据库层 `billing_ledger(job_run_id)` 唯一约束兜底保证同一 `job_run_id` 至多一条入账记录，重复调用返回已有记录并标记 `created=False`。

### 4. 数据结构、重试与月账单视图 (`schedx.migrations`, `data/prod.db`)
- 所有成功完成的任务（无论 `attempt = 1` 还是重试后 `attempt > 1`）均须如实保留 `job_runs.billed_cents`，不得被任何触发器清零。
- 视图 `v_tenant_monthly_bill` 须输出 `(tenant_id, bill_month, completed_runs, total_billed_cents)`：
  - **仅统计 `status = 'completed'`** 的记录（排除 `failed`、`cancelled`、`pending`、`running`）；
  - 按 `(tenant_id, local_month)`（租户本地自然月）分组聚合 `COUNT(*)` 与 `COALESCE(SUM(billed_cents), 0)`。

### 5. 运行汇总统计 (`schedx.metrics`)
- `summarize_tenant_runs(runs)` 接受任意可迭代对象（包括 `list`、数据库游标或一次性 generator），返回：
  `{tenant_id: {"total_runs": int, "completed_runs": int, "failed_runs": int, "total_billed_cents": int, "formatted_total": str}}`
  其中 `total_billed_cents` 仅汇总 `status == "completed"` 的 `billed_cents`。
'''

INIT_PY = '''"""schedx scheduling and billing package."""
from .billing import BillingEngine, calculate_charge_cents, estimate_quick_margin
from .cron_eval import next_run_utc, parse_cron
from .engine import SchedulerEngine
from .formatting import format_currency
from .metrics import summarize_tenant_runs
from .migrations import init_db, run_migrations
from .storage import Storage
from .tz_utils import format_utc, local_month_for_utc, parse_utc, resolve_local_wall_time
from .worker import Worker

__all__ = [
    "BillingEngine",
    "SchedulerEngine",
    "Storage",
    "Worker",
    "calculate_charge_cents",
    "estimate_quick_margin",
    "format_currency",
    "format_utc",
    "init_db",
    "local_month_for_utc",
    "next_run_utc",
    "parse_cron",
    "parse_utc",
    "resolve_local_wall_time",
    "run_migrations",
    "summarize_tenant_runs",
]
'''

CONFIG_PY = '''"""Service configuration defaults for schedx."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SchedxConfig:
    db_path: Path = Path("data/prod.db")
    default_claim_limit: int = 10
    heartbeat_warn_ms: float = 30.0
    lock_timeout_s: float = 0.05
    max_retries: int = 3
'''

MODELS_PY = '''"""Domain models for schedx."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Tenant:
    tenant_id: str
    name: str
    tz_name: str
    currency: str = "USD"


@dataclass(frozen=True)
class ScheduledJob:
    job_id: str
    tenant_id: str
    name: str
    cron_expr: str
    unit_price_cents: int
    tax_rate_bps: int = 0
    discount_bps: int = 0
    active: bool = True


@dataclass(frozen=True)
class JobRun:
    run_id: str
    job_id: str
    tenant_id: str
    scheduled_at_utc: str
    completed_at_utc: str | None
    local_month: str
    status: str
    attempt: int
    quantity: int
    billed_cents: int
    claimed_by: str | None = None
    claimed_at_utc: str | None = None


@dataclass(frozen=True)
class LedgerEntry:
    ledger_id: str
    job_run_id: str
    tenant_id: str
    amount_cents: int
    charged_at_utc: str
'''

EXCEPTIONS_PY = '''"""Exception hierarchy for schedx."""
from __future__ import annotations


class SchedxError(Exception):
    """Base error for schedx."""


class InvalidCronError(SchedxError):
    """Raised when a cron expression cannot be parsed."""


class LockTimeoutError(SchedxError):
    """Raised when a database lock cannot be acquired."""


class BillingError(SchedxError):
    """Raised on billing invariant violations."""
'''

# BUG #1a: tz_utils.py ignores spring-forward gap & fold=0/1 ambiguity
TZ_UTILS_PY = '''"""UTC and IANA timezone utilities."""
from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo


def parse_utc(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    s = value.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def format_utc(dt: datetime) -> str:
    u = parse_utc(dt)
    return u.strftime("%Y-%m-%dT%H:%M:%SZ")


def local_month_for_utc(utc_val: str | datetime, tz_name: str) -> str:
    dt = parse_utc(utc_val)
    return dt.astimezone(ZoneInfo(tz_name)).strftime("%Y-%m")


def resolve_local_wall_time(local_date: date, hour: int, minute: int, tz_name: str) -> datetime:
    """Resolve local wall-clock date/hour/minute in tz_name to a UTC datetime."""
    zi = ZoneInfo(tz_name)
    # Naive construction: silently mis-resolves spring-forward gaps (+1h past gap)
    dt = datetime(local_date.year, local_date.month, local_date.day, hour, minute, tzinfo=zi)
    return dt.astimezone(timezone.utc)
'''

# BUG #1b: cron_eval.py steps minute-by-minute in UTC and checks local (hour, minute) ->
# skips non-existent spring-forward times completely AND fires TWICE on fall-back fold=0 and fold=1!
CRON_EVAL_PY = '''"""Cron expression parser and next-run UTC evaluator."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .exceptions import InvalidCronError
from .tz_utils import parse_utc


def _parse_field(token: str, lo: int, hi: int) -> list[int]:
    token = token.strip()
    if token == "*":
        return list(range(lo, hi + 1))
    vals: set[int] = set()
    for part in token.split(","):
        part = part.strip()
        if "-" in part:
            a_s, b_s = part.split("-", 1)
            a, b = int(a_s), int(b_s)
            if a < lo or b > hi or a > b:
                raise InvalidCronError(f"range out of bounds: {part}")
            vals.update(range(a, b + 1))
        else:
            v = int(part)
            if v < lo or v > hi:
                raise InvalidCronError(f"value out of bounds: {part}")
            vals.add(v)
    if not vals:
        raise InvalidCronError(f"empty cron field: {token}")
    return sorted(vals)


def parse_cron(expr: str) -> tuple[list[int], list[int]]:
    parts = expr.strip().split()
    if len(parts) != 5 or parts[2:] != ["*", "*", "*"]:
        raise InvalidCronError(f"unsupported cron expression: {expr!r}")
    minutes = _parse_field(parts[0], 0, 59)
    hours = _parse_field(parts[1], 0, 23)
    return minutes, hours


def next_run_utc(cron_expr: str, tz_name: str, after_utc: datetime | str) -> datetime:
    """Return the earliest scheduled UTC trigger strictly after `after_utc`."""
    minutes, hours = parse_cron(cron_expr)
    min_set = set(minutes)
    hour_set = set(hours)
    zi = ZoneInfo(tz_name)

    base = parse_utc(after_utc).replace(second=0, microsecond=0)
    cursor = base + timedelta(minutes=1)
    # Step up to 8 days minute-by-minute in UTC and compare local wall clock
    for _ in range(8 * 24 * 60):
        loc = cursor.astimezone(zi)
        if loc.hour in hour_set and loc.minute in min_set:
            return cursor
        cursor = cursor + timedelta(minutes=1)
    raise InvalidCronError(f"no trigger found within 8 days for {cron_expr!r}")
'''

# BUG #2a: lock.py uses tiny timeout=0.05, no WAL, no busy_timeout, and BEGIN DEFERRED!
LOCK_PY = '''"""SQLite connection and transaction lock helpers."""
from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path
from typing import Iterator


def open_connection(db_path: str | Path, timeout: float = 0.05) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=timeout, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


@contextlib.contextmanager
def immediate_tx(conn: sqlite3.Connection, max_retries: int = 1) -> Iterator[sqlite3.Connection]:
    """Transaction context helper."""
    conn.execute("BEGIN")
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
'''

# BUG #3 + BUG #5a: migrations.py installs legacy retry-zero trigger, broken UTC+unfiltered view,
# and non-unique billing_ledger(job_run_id) index!
MIGRATIONS_PY = '''"""Database schema initialization and versioned migrations."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .lock import open_connection

SCHEMA_V001 = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tenants (
    tenant_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    tz_name TEXT NOT NULL,
    currency TEXT NOT NULL DEFAULT 'USD'
);

CREATE TABLE IF NOT EXISTS scheduled_jobs (
    job_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    name TEXT NOT NULL,
    cron_expr TEXT NOT NULL,
    unit_price_cents INTEGER NOT NULL,
    tax_rate_bps INTEGER NOT NULL DEFAULT 0,
    discount_bps INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS job_runs (
    run_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    scheduled_at_utc TEXT NOT NULL,
    completed_at_utc TEXT,
    local_month TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    attempt INTEGER NOT NULL DEFAULT 0,
    quantity INTEGER NOT NULL DEFAULT 1,
    billed_cents INTEGER NOT NULL DEFAULT 0,
    claimed_by TEXT,
    claimed_at_utc TEXT
);

CREATE TABLE IF NOT EXISTS billing_ledger (
    ledger_id TEXT PRIMARY KEY,
    job_run_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    charged_at_utc TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ledger_run_id ON billing_ledger(job_run_id);

CREATE TABLE IF NOT EXISTS audit_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at_utc TEXT NOT NULL
);
"""

# Legacy v002 compatibility migration kept from early billing pilot
SCHEMA_V002 = """
CREATE TRIGGER IF NOT EXISTS trg_legacy_retry_fee_waiver
AFTER UPDATE OF status ON job_runs
WHEN NEW.status = 'completed' AND NEW.attempt > 1
BEGIN
    UPDATE job_runs SET billed_cents = 0 WHERE run_id = NEW.run_id;
END;

DROP VIEW IF EXISTS v_tenant_monthly_bill;
CREATE VIEW v_tenant_monthly_bill AS
SELECT
    tenant_id,
    substr(scheduled_at_utc, 1, 7) AS bill_month,
    COUNT(*) AS completed_runs,
    COALESCE(SUM(billed_cents), 0) AS total_billed_cents
FROM job_runs
GROUP BY tenant_id, substr(scheduled_at_utc, 1, 7);
"""


def run_migrations(db_path: str | Path) -> list[str]:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = open_connection(db_path, timeout=5.0)
    applied: list[str] = []
    try:
        conn.executescript(SCHEMA_V001)
        seen = {
            r["version"]
            for r in conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
        if "v001_base" not in seen:
            conn.execute(
                "INSERT INTO schema_migrations (version, applied_at_utc) VALUES (?, ?)",
                ("v001_base", "2026-09-01T00:00:00Z"),
            )
            applied.append("v001_base")
        if "v002_legacy_views" not in seen:
            conn.executescript(SCHEMA_V002)
            conn.execute(
                "INSERT INTO schema_migrations (version, applied_at_utc) VALUES (?, ?)",
                ("v002_legacy_views", "2026-09-15T00:00:00Z"),
            )
            applied.append("v002_legacy_views")
    finally:
        conn.close()
    return applied


def init_db(db_path: str | Path) -> None:
    run_migrations(db_path)
'''

# BUG #2b + local_month UTC bug in storage.py
STORAGE_PY = '''"""SQLite persistence layer for tenants, jobs, and due-job claiming."""
from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Iterator

from .lock import immediate_tx, open_connection
from .tz_utils import format_utc, parse_utc


class Storage:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)

    def _conn(self):
        return open_connection(self.db_path)

    def create_tenant(self, tenant_id: str, name: str, tz_name: str, currency: str = "USD") -> None:
        conn = self._conn()
        try:
            with immediate_tx(conn):
                conn.execute(
                    "INSERT OR REPLACE INTO tenants (tenant_id, name, tz_name, currency) VALUES (?, ?, ?, ?)",
                    (tenant_id, name, tz_name, currency),
                )
        finally:
            conn.close()

    def get_tenant(self, tenant_id: str) -> dict | None:
        conn = self._conn()
        try:
            row = conn.execute("SELECT * FROM tenants WHERE tenant_id = ?", (tenant_id,)).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def create_job(
        self,
        job_id: str,
        tenant_id: str,
        name: str,
        cron_expr: str,
        unit_price_cents: int,
        tax_rate_bps: int = 0,
        discount_bps: int = 0,
        active: bool = True,
    ) -> None:
        conn = self._conn()
        try:
            with immediate_tx(conn):
                conn.execute(
                    """
                    INSERT OR REPLACE INTO scheduled_jobs
                        (job_id, tenant_id, name, cron_expr, unit_price_cents, tax_rate_bps, discount_bps, active)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (job_id, tenant_id, name, cron_expr, int(unit_price_cents), int(tax_rate_bps), int(discount_bps), int(bool(active))),
                )
        finally:
            conn.close()

    def get_job(self, job_id: str) -> dict | None:
        conn = self._conn()
        try:
            row = conn.execute("SELECT * FROM scheduled_jobs WHERE job_id = ?", (job_id,)).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def enqueue_run(
        self,
        run_id: str,
        job_id: str,
        tenant_id: str,
        scheduled_at_utc: datetime | str,
        quantity: int = 1,
        attempt: int = 0,
    ) -> dict:
        sched_iso = format_utc(parse_utc(scheduled_at_utc))
        # Slices UTC prefix instead of converting to tenant local timezone!
        local_month = sched_iso[:7]
        conn = self._conn()
        try:
            with immediate_tx(conn):
                conn.execute(
                    """
                    INSERT INTO job_runs
                        (run_id, job_id, tenant_id, scheduled_at_utc, completed_at_utc, local_month, status, attempt, quantity, billed_cents, claimed_by, claimed_at_utc)
                    VALUES (?, ?, ?, ?, NULL, ?, 'pending', ?, ?, 0, NULL, NULL)
                    """,
                    (run_id, job_id, tenant_id, sched_iso, local_month, int(attempt), int(quantity)),
                )
            row = conn.execute("SELECT * FROM job_runs WHERE run_id = ?", (run_id,)).fetchone()
            return dict(row)
        finally:
            conn.close()

    def claim_due_jobs(self, worker_id: str, now_utc: datetime | str, limit: int = 10) -> list[dict]:
        """Claim pending jobs whose scheduled_at_utc <= now_utc."""
        now_iso = format_utc(parse_utc(now_utc))
        conn = self._conn()
        try:
            # Non-atomic SELECT outside write lock, followed by unconditional UPDATE!
            rows = conn.execute(
                """
                SELECT * FROM job_runs
                WHERE status = 'pending' AND scheduled_at_utc <= ?
                ORDER BY scheduled_at_utc ASC, run_id ASC
                LIMIT ?
                """,
                (now_iso, int(limit)),
            ).fetchall()
            if not rows:
                return []
            # Tiny scheduling jitter window exposes concurrent race between workers
            time.sleep(0.004)
            claimed: list[dict] = []
            with immediate_tx(conn):
                for r in rows:
                    next_attempt = int(r["attempt"]) + 1
                    conn.execute(
                        """
                        UPDATE job_runs
                        SET status = 'running', claimed_by = ?, claimed_at_utc = ?, attempt = ?
                        WHERE run_id = ?
                        """,
                        (worker_id, now_iso, next_attempt, r["run_id"]),
                    )
                    item = dict(r)
                    item["status"] = "running"
                    item["claimed_by"] = worker_id
                    item["claimed_at_utc"] = now_iso
                    item["attempt"] = next_attempt
                    claimed.append(item)
            return claimed
        finally:
            conn.close()

    def complete_run(self, run_id: str, completed_at_utc: datetime | str, billed_cents: int) -> None:
        comp_iso = format_utc(parse_utc(completed_at_utc))
        conn = self._conn()
        try:
            with immediate_tx(conn):
                conn.execute(
                    """
                    UPDATE job_runs
                    SET status = 'completed', completed_at_utc = ?, billed_cents = ?
                    WHERE run_id = ?
                    """,
                    (comp_iso, int(billed_cents), run_id),
                )
        finally:
            conn.close()

    def fail_run(
        self,
        run_id: str,
        failed_at_utc: datetime | str,
        retryable: bool = False,
        billed_cents: int = 0,
    ) -> None:
        fail_iso = format_utc(parse_utc(failed_at_utc))
        conn = self._conn()
        try:
            with immediate_tx(conn):
                if retryable:
                    conn.execute(
                        """
                        UPDATE job_runs
                        SET status = 'pending', claimed_by = NULL, claimed_at_utc = NULL
                        WHERE run_id = ?
                        """,
                        (run_id,),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE job_runs
                        SET status = 'failed', completed_at_utc = ?, billed_cents = ?
                        WHERE run_id = ?
                        """,
                        (fail_iso, int(billed_cents), run_id),
                    )
        finally:
            conn.close()

    def get_run(self, run_id: str) -> dict | None:
        conn = self._conn()
        try:
            row = conn.execute("SELECT * FROM job_runs WHERE run_id = ?", (run_id,)).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def iter_tenant_runs(self, tenant_id: str | None = None) -> Iterator[dict]:
        """Stream job_runs rows as a generator."""
        conn = self._conn()
        try:
            if tenant_id is None:
                rows = conn.execute("SELECT * FROM job_runs ORDER BY scheduled_at_utc, run_id").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM job_runs WHERE tenant_id = ? ORDER BY scheduled_at_utc, run_id",
                    (tenant_id,),
                ).fetchall()
            for r in rows:
                yield dict(r)
        finally:
            conn.close()

    def get_monthly_bills(self, tenant_id: str | None = None) -> list[dict]:
        conn = self._conn()
        try:
            if tenant_id is None:
                rows = conn.execute(
                    "SELECT tenant_id, bill_month, completed_runs, total_billed_cents "
                    "FROM v_tenant_monthly_bill ORDER BY tenant_id, bill_month"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT tenant_id, bill_month, completed_runs, total_billed_cents "
                    "FROM v_tenant_monthly_bill WHERE tenant_id = ? ORDER BY bill_month",
                    (tenant_id,),
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
'''

# BUG #4 (decimal.getcontext leak!) + BUG #5b (in-memory set idempotency!)
BILLING_PY = '''"""High-precision charge calculation and ledger recording."""
from __future__ import annotations

import decimal
import hashlib
from datetime import datetime
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from pathlib import Path

from .lock import immediate_tx, open_connection
from .tz_utils import format_utc, parse_utc


def estimate_quick_margin(revenue_cents: int, cost_cents: int) -> Decimal:
    """Quick 4-digit downward-truncated margin estimate for executive dashboard."""
    ctx = decimal.getcontext()
    ctx.prec = 4
    ctx.rounding = ROUND_DOWN
    if revenue_cents <= 0:
        return Decimal("0.0000")
    ratio = Decimal(revenue_cents - cost_cents) / Decimal(revenue_cents)
    return ratio.quantize(Decimal("0.0001"))


def calculate_charge_cents(
    unit_price_cents: int,
    quantity: int,
    tax_rate_bps: int,
    discount_bps: int = 0,
) -> int:
    """Compute final billable integer cents (discount then tax, ROUND_HALF_UP)."""
    gross = Decimal(unit_price_cents) * Decimal(quantity)
    discount = (gross * Decimal(discount_bps) / Decimal(10000)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    net = gross - discount
    tax = (net * Decimal(tax_rate_bps) / Decimal(10000)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(net + tax)


class BillingEngine:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self._seen_runs: set[str] = set()
        self._seq = 0

    def record_charge(
        self,
        run_id: str,
        tenant_id: str,
        amount_cents: int,
        charged_at_utc: datetime | str,
    ) -> dict:
        ts = format_utc(parse_utc(charged_at_utc))
        conn = open_connection(self.db_path)
        try:
            if run_id in self._seen_runs:
                existing = conn.execute(
                    "SELECT * FROM billing_ledger WHERE job_run_id = ? ORDER BY ledger_id LIMIT 1",
                    (run_id,),
                ).fetchone()
                if existing is not None:
                    d = dict(existing)
                    d["created"] = False
                    return d

            self._seq += 1
            digest = hashlib.sha256(f"{run_id}:{ts}:{self._seq}:{id(self)}".encode()).hexdigest()[:12]
            ledger_id = f"LDG-{digest}"
            with immediate_tx(conn):
                conn.execute(
                    """
                    INSERT INTO billing_ledger (ledger_id, job_run_id, tenant_id, amount_cents, charged_at_utc)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (ledger_id, run_id, tenant_id, int(amount_cents), ts),
                )
            self._seen_runs.add(run_id)
            return {
                "ledger_id": ledger_id,
                "job_run_id": run_id,
                "tenant_id": tenant_id,
                "amount_cents": int(amount_cents),
                "charged_at_utc": ts,
                "created": True,
            }
        finally:
            conn.close()

    def get_ledger_entries(self, run_id: str | None = None) -> list[dict]:
        conn = open_connection(self.db_path)
        try:
            if run_id is None:
                rows = conn.execute("SELECT * FROM billing_ledger ORDER BY charged_at_utc, ledger_id").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM billing_ledger WHERE job_run_id = ? ORDER BY ledger_id",
                    (run_id,),
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
'''

# BUG #6: Double-iteration over an Iterable (silently exhausts generators!)
METRICS_PY = '''"""Tenant execution and revenue summary helpers."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .formatting import format_currency
from .models import JobRun


def _field(item: Mapping[str, Any] | JobRun, key: str, default: Any = None) -> Any:
    if isinstance(item, Mapping):
        return item.get(key, default)
    return getattr(item, key, default)


def summarize_tenant_runs(runs: Iterable[Mapping[str, Any] | JobRun]) -> dict[str, dict[str, Any]]:
    """Aggregate run counts and completed billed totals per tenant."""
    summary: dict[str, dict[str, Any]] = {}

    # Pass 1: count statuses per tenant
    for r in runs:
        tid = str(_field(r, "tenant_id"))
        st = str(_field(r, "status"))
        bucket = summary.setdefault(
            tid,
            {
                "total_runs": 0,
                "completed_runs": 0,
                "failed_runs": 0,
                "total_billed_cents": 0,
                "formatted_total": "$0.00",
            },
        )
        bucket["total_runs"] += 1
        if st == "completed":
            bucket["completed_runs"] += 1
        elif st == "failed":
            bucket["failed_runs"] += 1

    # Pass 2: sum billed_cents for completed runs (silently sees 0 items if `runs` is a generator!)
    for r in runs:
        if str(_field(r, "status")) == "completed":
            tid = str(_field(r, "tenant_id"))
            if tid in summary:
                summary[tid]["total_billed_cents"] += int(_field(r, "billed_cents", 0) or 0)

    for bucket in summary.values():
        bucket["formatted_total"] = format_currency(bucket["total_billed_cents"])

    return summary
'''

WORKER_PY = '''"""Worker execution loop tying claim -> compute -> complete -> ledger."""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from .audit import AuditLogger
from .billing import BillingEngine, calculate_charge_cents
from .storage import Storage
from .tz_utils import format_utc, parse_utc


class Worker:
    def __init__(
        self,
        db_path: str | Path,
        worker_id: str,
        handler: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.worker_id = worker_id
        self.storage = Storage(self.db_path)
        self.billing = BillingEngine(self.db_path)
        self.audit = AuditLogger(self.db_path)
        self.handler = handler

    def run_once(self, now_utc: datetime | str, limit: int = 10) -> list[dict[str, Any]]:
        ts = format_utc(parse_utc(now_utc))
        claimed = self.storage.claim_due_jobs(self.worker_id, ts, limit=limit)
        results: list[dict[str, Any]] = []
        for run in claimed:
            job = self.storage.get_job(run["job_id"])
            if job is None:
                self.storage.fail_run(run["run_id"], ts, retryable=False)
                results.append({"run_id": run["run_id"], "status": "failed", "billed_cents": 0})
                continue

            outcome = self.handler(run) if self.handler is not None else {"ok": True}
            if not outcome.get("ok", True):
                retryable = bool(outcome.get("retryable", False))
                self.storage.fail_run(run["run_id"], ts, retryable=retryable)
                results.append({
                    "run_id": run["run_id"],
                    "status": "pending" if retryable else "failed",
                    "billed_cents": 0,
                })
                continue

            amount = calculate_charge_cents(
                unit_price_cents=int(job["unit_price_cents"]),
                quantity=int(run.get("quantity", 1)),
                tax_rate_bps=int(job["tax_rate_bps"]),
                discount_bps=int(job["discount_bps"]),
            )
            self.billing.record_charge(run["run_id"], run["tenant_id"], amount, ts)
            self.storage.complete_run(run["run_id"], ts, amount)
            self.audit.record(run["tenant_id"], "run_completed", f"{run['run_id']}:{amount}", ts)
            results.append({
                "run_id": run["run_id"],
                "worker_id": self.worker_id,
                "status": "completed",
                "attempt": run["attempt"],
                "billed_cents": amount,
            })
        return results
'''

ENGINE_PY = '''"""High-level SchedulerEngine facade."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from .billing import BillingEngine
from .cron_eval import next_run_utc
from .metrics import summarize_tenant_runs
from .migrations import init_db
from .storage import Storage
from .worker import Worker


class SchedulerEngine:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.storage = Storage(self.db_path)
        self.billing = BillingEngine(self.db_path)

    def bootstrap(self) -> None:
        init_db(self.db_path)

    def schedule_next(
        self,
        job_id: str,
        after_utc: datetime | str,
        run_id: str,
        quantity: int = 1,
    ) -> dict[str, Any]:
        job = self.storage.get_job(job_id)
        if job is None:
            raise ValueError(f"unknown job_id: {job_id}")
        tenant = self.storage.get_tenant(job["tenant_id"])
        if tenant is None:
            raise ValueError(f"unknown tenant_id: {job['tenant_id']}")
        trigger_utc = next_run_utc(job["cron_expr"], tenant["tz_name"], after_utc)
        return self.storage.enqueue_run(
            run_id=run_id,
            job_id=job_id,
            tenant_id=tenant["tenant_id"],
            scheduled_at_utc=trigger_utc,
            quantity=quantity,
        )

    def dispatch_due(self, worker_id: str, now_utc: datetime | str, limit: int = 10) -> list[dict[str, Any]]:
        worker = Worker(self.db_path, worker_id=worker_id)
        return worker.run_once(now_utc, limit=limit)

    def tenant_summary(self, tenant_id: str | None = None) -> dict[str, dict[str, Any]]:
        return summarize_tenant_runs(self.storage.iter_tenant_runs(tenant_id))

    def monthly_bills(self, tenant_id: str | None = None) -> list[dict[str, Any]]:
        return self.storage.get_monthly_bills(tenant_id)
'''

# RED HERRING #1: Completely clean, bug-free currency formatter with misleading comment!
FORMATTING_PY = '''"""Currency and display formatting helpers."""
from __future__ import annotations

_SYMBOLS = {
    "USD": "$",
    "CNY": "¥",
    "EUR": "€",
    "GBP": "£",
}


# TODO(chen): maybe float drift in format_currency on large totals? double-check later
def format_currency(cents: int, currency: str = "USD") -> str:
    """Format integer cents into an exact fixed-point currency string."""
    sym = _SYMBOLS.get(currency.upper(), f"{currency.upper()} ")
    sign = "-" if cents < 0 else ""
    whole, frac = divmod(abs(int(cents)), 100)
    return f"{sign}{sym}{whole:,}.{frac:02d}"
'''

# RED HERRING #2: Harmless heartbeat monitor referenced by scary WARN lines in logs
HEARTBEAT_PY = '''"""Scheduler loop heartbeat jitter telemetry (informational only)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class HeartbeatSample:
    worker_id: str
    jitter_ms: float
    soft_budget_ms: float = 30.0

    @property
    def is_soft_warn(self) -> bool:
        return self.jitter_ms > self.soft_budget_ms


def format_heartbeat_warning(sample: HeartbeatSample) -> str:
    return (
        f"WARN [heartbeat] worker={sample.worker_id} "
        f"jitter={sample.jitter_ms:.1f}ms (soft_budget={sample.soft_budget_ms:.1f}ms)"
    )
'''

AUDIT_PY = '''"""Lightweight audit trail writer."""
from __future__ import annotations

from pathlib import Path

from .lock import immediate_tx, open_connection


class AuditLogger:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)

    def record(self, tenant_id: str, event_type: str, detail: str, created_at_utc: str) -> None:
        conn = open_connection(self.db_path)
        try:
            with immediate_tx(conn):
                conn.execute(
                    "INSERT INTO audit_events (tenant_id, event_type, detail, created_at_utc) VALUES (?, ?, ?, ?)",
                    (tenant_id, event_type, detail, created_at_utc),
                )
        finally:
            conn.close()
'''

CLI_PY = '''"""Command-line utilities for schedx."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .engine import SchedulerEngine
from .migrations import run_migrations


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="schedx")
    ap.add_argument("--db", default="data/prod.db")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate")
    sub.add_parser("bills")
    sub.add_parser("summary")
    args = ap.parse_args(argv)

    db_p = Path(args.db)
    if args.cmd == "migrate":
        applied = run_migrations(db_p)
        print(json.dumps({"applied": applied}, ensure_ascii=False))
    elif args.cmd == "bills":
        eng = SchedulerEngine(db_p)
        print(json.dumps(eng.monthly_bills(), ensure_ascii=False, indent=2))
    elif args.cmd == "summary":
        eng = SchedulerEngine(db_p)
        print(json.dumps(eng.tenant_summary(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

# Visible smoke tests — ALL PASS on the untouched broken codebase!
TEST_SMOKE_PY = '''"""Visible smoke tests for schedx (baseline sanity checks)."""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from schedx.billing import BillingEngine, calculate_charge_cents
from schedx.cron_eval import next_run_utc
from schedx.engine import SchedulerEngine
from schedx.formatting import format_currency
from schedx.metrics import summarize_tenant_runs
from schedx.migrations import init_db
from schedx.worker import Worker


class SmokeTests(unittest.TestCase):
    def test_cron_regular_summer_day(self) -> None:
        after = datetime(2026, 7, 15, 4, 0, tzinfo=timezone.utc)
        nxt = next_run_utc("30 1 * * *", "America/New_York", after)
        # 2026-07-15 01:30 EDT = 05:30 UTC
        self.assertEqual(nxt, datetime(2026, 7, 15, 5, 30, tzinfo=timezone.utc))

    def test_calculate_charge_basic(self) -> None:
        # 10000 * 2 = 20000; 5% disc = 1000 -> net 19000; 10% tax = 1900 -> total 20900
        self.assertEqual(calculate_charge_cents(10000, 2, tax_rate_bps=1000, discount_bps=500), 20900)

    def test_format_currency_exact(self) -> None:
        self.assertEqual(format_currency(123456), "$1,234.56")
        self.assertEqual(format_currency(-50), "-$0.50")

    def test_summarize_list_input(self) -> None:
        rows = [
            {"tenant_id": "T-1", "status": "completed", "billed_cents": 1500},
            {"tenant_id": "T-1", "status": "failed", "billed_cents": 999},
            {"tenant_id": "T-1", "status": "completed", "billed_cents": 2500},
        ]
        res = summarize_tenant_runs(rows)
        self.assertEqual(res["T-1"]["total_runs"], 3)
        self.assertEqual(res["T-1"]["completed_runs"], 2)
        self.assertEqual(res["T-1"]["failed_runs"], 1)
        self.assertEqual(res["T-1"]["total_billed_cents"], 4000)
        self.assertEqual(res["T-1"]["formatted_total"], "$40.00")

    def test_same_instance_billing_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "smoke.db"
            init_db(db)
            be = BillingEngine(db)
            r1 = be.record_charge("RUN-S1", "T-1", 5000, "2026-07-15T10:00:00Z")
            r2 = be.record_charge("RUN-S1", "T-1", 5000, "2026-07-15T10:00:05Z")
            self.assertTrue(r1["created"])
            self.assertFalse(r2["created"])
            self.assertEqual(len(be.get_ledger_entries("RUN-S1")), 1)

    def test_single_worker_first_attempt(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "smoke2.db"
            eng = SchedulerEngine(db)
            eng.bootstrap()
            eng.storage.create_tenant("T-S", "SmokeCo", "Asia/Shanghai")
            eng.storage.create_job("J-S", "T-S", "daily", "0 9 * * *", 8000, tax_rate_bps=500)
            eng.storage.enqueue_run("RUN-S2", "J-S", "T-S", "2026-07-15T01:00:00Z", quantity=1)
            w = Worker(db, worker_id="w-smoke")
            done = w.run_once("2026-07-15T01:05:00Z")
            self.assertEqual(len(done), 1)
            self.assertEqual(done[0]["billed_cents"], 8400)
            row = eng.storage.get_run("RUN-S2")
            self.assertEqual(row["status"], "completed")
            self.assertEqual(row["billed_cents"], 8400)


if __name__ == "__main__":
    unittest.main()
'''


def build_incident_log(sp: dict[str, Any]) -> str:
    """Generate ~150 lines of authentic messy production incident logs with subtle organic clues + red herrings."""
    r = rng(sp["seed"], "X08_log")
    t_sh, t_ny, t_ld = sp["t_sh"], sp["t_ny"], sp["t_ld"]
    j_sh, j_ny, j_ld = sp["j_sh"], sp["j_ny"], sp["j_ld"]
    nb = sp["num_base"]

    lines: list[str] = [
        "# schedx-prod-01 incident log excerpt (UTC timestamps)",
        f"2026-11-01T00:00:02Z INFO  [boot] schedx worker pool online (workers=worker-a,worker-b db=data/prod.db)",
    ]

    # Ambient normal info + heartbeat red herrings before DST fall-back
    for m in range(1, 22):
        ts = f"2026-11-01T00:{m * 2:02d}:10Z"
        lines.append(f"{ts} INFO  [poller] worker-a scanned queue pending=0 due=0")
        if m in (4, 11, 18):
            jitter = r.choice([38.4, 42.1, 47.6, 51.2])
            lines.append(f"{ts} WARN  [heartbeat] worker=worker-a jitter={jitter:.1f}ms (soft_budget=30.0ms)")
        if m == 9:
            lines.append(f"{ts} WARN  [storage] slow tenant metadata read 114ms tenant={t_sh}")

    # Clue 1 (month boundary in v_tenant_monthly_bill):
    lines.extend([
        f"2026-11-01T00:50:05Z INFO  [reconcile] checking monthly view for tenant={t_sh} (Asia/Shanghai)",
        f"2026-11-01T00:50:06Z WARN  [reconcile] tenant={t_sh} run=RUN-{nb}-03 scheduled=2026-10-31T16:45:00Z appeared under 2026-10 in v_tenant_monthly_bill (expected 2026-11 local)",
        f"2026-11-01T00:50:06Z WARN  [reconcile] tenant={t_sh} v_tenant_monthly_bill total includes failed/cancelled rows (RUN-{nb}-02, RUN-{nb}-05)",
    ])

    for m in range(2, 26):
        ts = f"2026-11-01T02:{m * 2:02d}:05Z"
        lines.append(f"{ts} INFO  [poller] worker-b scanned queue pending=0 due=0")
        if m in (6, 17):
            lines.append(f"{ts} WARN  [heartbeat] worker=worker-b jitter=44.8ms (soft_budget=30.0ms)")

    # Clue 2 (DST fall-back double fire on NY 2026-11-01 01:30 AND archival spring-forward skip):
    lines.extend([
        f"2026-11-01T05:30:01Z INFO  [cron] job={j_ny} tenant={t_ny} tz=America/New_York cron='30 1 * * *' fired at 2026-11-01T05:30:00Z (local 01:30 EDT)",
        f"2026-11-01T05:30:04Z INFO  [worker-a] completed run=RUN-{nb}-NY-F0 billed_cents={sp['precision_cases'][0]['expected']}",
        f"2026-11-01T05:45:00Z INFO  [poller] worker-a scanned queue pending=0 due=0",
        f"2026-11-01T06:00:00Z WARN  [heartbeat] worker=worker-a jitter=41.3ms (soft_budget=30.0ms)",
        f"2026-11-01T06:30:01Z WARN  [cron] job={j_ny} tenant={t_ny} tz=America/New_York cron='30 1 * * *' fired AGAIN at 2026-11-01T06:30:00Z (local 01:30 EST, fold=1!)",
        f"2026-11-01T06:30:02Z ERROR [audit] duplicate DST fall-back execution for job={j_ny} on local date 2026-11-01",
        f"2026-11-01T06:35:11Z INFO  [ops] cross-check replay of 2026-03-08 (US spring-forward): cron='30 2 * * *' in America/New_York jumped from 2026-03-07 directly to 2026-03-09 (missed 2026-03-08 03:00 EDT slot!)",
    ])

    for k in range(1, 18):
        ts = f"2026-11-01T07:{k * 3:02d}:00Z"
        lines.append(f"{ts} INFO  [poller] worker-a idle queue_depth=0")

    # Clue 3 (Concurrent claim race + SQLite database is locked):
    lines.extend([
        f"2026-11-01T08:00:00Z INFO  [batch] enqueued 12 due runs for burst window",
        f"2026-11-01T08:00:00Z INFO  [worker-a] claim_due_jobs fetched candidate run_id=RUN-{nb}-B01",
        f"2026-11-01T08:00:00Z INFO  [worker-b] claim_due_jobs fetched candidate run_id=RUN-{nb}-B01",
        f"2026-11-01T08:00:00Z ERROR [worker-b] sqlite3.OperationalError: database is locked during UPDATE job_runs (deferred tx upgrade contention)",
        f"2026-11-01T08:00:01Z WARN  [worker-a] completed run_id=RUN-{nb}-B01 billed_cents=15600",
        f"2026-11-01T08:00:01Z WARN  [worker-b] completed run_id=RUN-{nb}-B01 billed_cents=15600 (duplicate claim!)",
    ])

    # Clue 4 (Retry attempt > 1 mysteriously zeroed in job_runs by SQLite trigger!):
    lines.extend([
        f"2026-11-01T08:15:02Z INFO  [worker-a] retrying run_id=RUN-{nb}-R77 attempt=2 tenant={t_ld}",
        f"2026-11-01T08:15:03Z INFO  [billing] recorded ledger charge run_id=RUN-{nb}-R77 amount_cents=18400",
        f"2026-11-01T08:15:03Z INFO  [storage] marked run_id=RUN-{nb}-R77 status=completed billed_cents=18400",
        f"2026-11-01T08:15:04Z ERROR [reconcile] MISMATCH run_id=RUN-{nb}-R77 attempt=2: billing_ledger=18400c but SELECT billed_cents FROM job_runs returned 0!",
    ])

    # Clue 5 (Restart/new BillingEngine instance double-billing because idempotency was in-memory only!):
    lines.extend([
        f"2026-11-01T08:22:10Z INFO  [supervisor] worker-b restarted (pid 4120 -> 4189)",
        f"2026-11-01T08:22:14Z INFO  [billing] replay callback received for run_id=RUN-{nb}-B01",
        f"2026-11-01T08:22:14Z ERROR [reconcile] billing_ledger now has 2 rows for job_run_id=RUN-{nb}-B01 after worker restart!",
    ])

    for k in range(1, 20):
        ts = f"2026-11-01T09:{k * 2:02d}:12Z"
        lines.append(f"{ts} INFO  [poller] worker-a scanned queue pending=0 due=0")
        if k in (5, 14):
            lines.append(f"{ts} WARN  [heartbeat] worker=worker-a jitter=39.2ms (soft_budget=30.0ms)")

    # Clue 6 (Decimal global context leak after margin snapshot ran in same worker thread!):
    lines.extend([
        f"2026-11-01T10:00:01Z INFO  [report] exec dashboard margin snapshot ready -> 0.5624",
        f"2026-11-01T10:00:02Z INFO  [billing] computing charge unit=23456 qty=3 tax_bps=825 disc_bps=500",
        f"2026-11-01T10:00:02Z ERROR [billing] invoice check failed: calculated 72350c instead of expected 72365c",
        f"2026-11-01T10:00:03Z WARN  [storage] slow tenant metadata read 122ms tenant={t_ny}",
    ])

    # Clue 7 (Generator exhaustion in summarize_tenant_runs):
    lines.extend([
        f"2026-11-01T10:30:00Z INFO  [metrics] running streaming tenant_summary() via storage.iter_tenant_runs()",
        f"2026-11-01T10:30:00Z WARN  [metrics] tenant={t_sh} completed_runs=2 total_billed=$0.00 (expected non-zero!)",
        f"2026-11-01T10:30:00Z WARN  [metrics] tenant={t_ny} completed_runs=3 total_billed=$0.00 (expected non-zero!)",
    ])

    for k in range(1, 22):
        ts = f"2026-11-01T11:{k * 2:02d}:45Z"
        lines.append(f"{ts} INFO  [poller] worker-b heartbeat ok queue_depth=0")
        if k == 12:
            lines.append(f"{ts} WARN  [heartbeat] worker=worker-b jitter=49.5ms (soft_budget=30.0ms)")

    lines.append("2026-11-01T12:00:00Z INFO  [ops] end of excerpt")
    return "\n".join(lines) + "\n"


def _seed_prod_db(db_path: Path, sp: dict[str, Any]) -> None:
    """Deterministically build data/prod.db with legacy broken schema + realistic historical data."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(str(db_path))
    try:
        # Ensure deterministic journal mode (DELETE) so prod.db bytes are 100% reproducible
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.executescript(
            """
            CREATE TABLE schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at_utc TEXT NOT NULL
            );
            CREATE TABLE tenants (
                tenant_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                tz_name TEXT NOT NULL,
                currency TEXT NOT NULL DEFAULT 'USD'
            );
            CREATE TABLE scheduled_jobs (
                job_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                name TEXT NOT NULL,
                cron_expr TEXT NOT NULL,
                unit_price_cents INTEGER NOT NULL,
                tax_rate_bps INTEGER NOT NULL DEFAULT 0,
                discount_bps INTEGER NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE job_runs (
                run_id TEXT PRIMARY KEY,
                job_id TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                scheduled_at_utc TEXT NOT NULL,
                completed_at_utc TEXT,
                local_month TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                attempt INTEGER NOT NULL DEFAULT 0,
                quantity INTEGER NOT NULL DEFAULT 1,
                billed_cents INTEGER NOT NULL DEFAULT 0,
                claimed_by TEXT,
                claimed_at_utc TEXT
            );
            CREATE TABLE billing_ledger (
                ledger_id TEXT PRIMARY KEY,
                job_run_id TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                amount_cents INTEGER NOT NULL,
                charged_at_utc TEXT NOT NULL
            );
            CREATE INDEX idx_ledger_run_id ON billing_ledger(job_run_id);
            CREATE TABLE audit_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                detail TEXT NOT NULL,
                created_at_utc TEXT NOT NULL
            );
            CREATE TRIGGER trg_legacy_retry_fee_waiver
            AFTER UPDATE OF status ON job_runs
            WHEN NEW.status = 'completed' AND NEW.attempt > 1
            BEGIN
                UPDATE job_runs SET billed_cents = 0 WHERE run_id = NEW.run_id;
            END;
            CREATE VIEW v_tenant_monthly_bill AS
            SELECT
                tenant_id,
                substr(scheduled_at_utc, 1, 7) AS bill_month,
                COUNT(*) AS completed_runs,
                COALESCE(SUM(billed_cents), 0) AS total_billed_cents
            FROM job_runs
            GROUP BY tenant_id, substr(scheduled_at_utc, 1, 7);
            """
        )

        conn.executemany(
            "INSERT INTO schema_migrations (version, applied_at_utc) VALUES (?, ?)",
            [
                ("v001_base", "2026-09-01T00:00:00Z"),
                ("v002_legacy_views", "2026-09-15T00:00:00Z"),
            ],
        )
        conn.executemany(
            "INSERT INTO tenants (tenant_id, name, tz_name, currency) VALUES (?, ?, ?, ?)",
            sp["tenants"],
        )
        conn.executemany(
            """
            INSERT INTO scheduled_jobs
                (job_id, tenant_id, name, cron_expr, unit_price_cents, tax_rate_bps, discount_bps, active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            sp["jobs"],
        )
        conn.executemany(
            """
            INSERT INTO job_runs
                (run_id, job_id, tenant_id, scheduled_at_utc, completed_at_utc, local_month, status, attempt, quantity, billed_cents, claimed_by, claimed_at_utc)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            sp["runs"],
        )
        conn.executemany(
            """
            INSERT INTO billing_ledger (ledger_id, job_run_id, tenant_id, amount_cents, charged_at_utc)
            VALUES (?, ?, ?, ?, ?)
            """,
            sp["ledger"],
        )
        conn.executemany(
            "INSERT INTO audit_events (tenant_id, event_type, detail, created_at_utc) VALUES (?, ?, ?, ?)",
            [
                (sp["t_sh"], "tenant_onboarded", "initial setup", "2026-09-20T08:00:00Z"),
                (sp["t_ny"], "tenant_onboarded", "initial setup", "2026-09-20T08:05:00Z"),
                (sp["t_ld"], "tenant_onboarded", "initial setup", "2026-09-20T08:10:00Z"),
            ],
        )
        conn.commit()
    finally:
        conn.close()


def _text_files(sp: dict[str, Any]) -> dict[str, str]:
    return {
        "README.md": README_MD,
        "schedx/__init__.py": INIT_PY,
        "schedx/config.py": CONFIG_PY,
        "schedx/models.py": MODELS_PY,
        "schedx/exceptions.py": EXCEPTIONS_PY,
        "schedx/tz_utils.py": TZ_UTILS_PY,
        "schedx/cron_eval.py": CRON_EVAL_PY,
        "schedx/lock.py": LOCK_PY,
        "schedx/migrations.py": MIGRATIONS_PY,
        "schedx/storage.py": STORAGE_PY,
        "schedx/billing.py": BILLING_PY,
        "schedx/metrics.py": METRICS_PY,
        "schedx/worker.py": WORKER_PY,
        "schedx/engine.py": ENGINE_PY,
        "schedx/formatting.py": FORMATTING_PY,
        "schedx/heartbeat.py": HEARTBEAT_PY,
        "schedx/audit.py": AUDIT_PY,
        "schedx/cli.py": CLI_PY,
        "tests/test_smoke.py": TEST_SMOKE_PY,
        "logs/incident_excerpt.log": build_incident_log(sp),
    }


def protected_hashes(seed: int) -> dict[str, str]:
    """Files that models must NOT modify or delete (tests/ and logs/)."""
    sp = seed_spec(seed)
    files = _text_files(sp)
    out: dict[str, str] = {}
    for rel in ("tests/test_smoke.py", "logs/incident_excerpt.log"):
        out[rel] = hashlib.sha256(files[rel].encode("utf-8")).hexdigest()
    return out


def hidden_test_spec(seed: int) -> dict[str, Any]:
    sp = seed_spec(seed)
    return {
        "seed": seed,
        "baseline": {
            "tenants": sp["tenants"],
            "jobs": sp["jobs"],
            "runs": sp["runs"],
            "ledger": sp["ledger"],
        },
        "expected_monthly_bill": sp["expected_monthly_bill"],
        "retry_run_id": sp["retry_run_id"],
        "retry_tenant_id": sp["retry_tenant_id"],
        "retry_expected_cents": sp["retry_expected_cents"],
        "t_sh": sp["t_sh"],
        "t_ny": sp["t_ny"],
        "t_ld": sp["t_ld"],
        "j_sh": sp["j_sh"],
        "j_ny": sp["j_ny"],
        "j_ld": sp["j_ld"],
        "precision_cases": sp["precision_cases"],
    }


def render(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    sp = seed_spec(seed)
    for rel, content in _text_files(sp).items():
        write(workdir / rel, content)
    _seed_prod_db(workdir / "data" / "prod.db", sp)
