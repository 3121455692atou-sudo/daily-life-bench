# X08 零工单多模块调度计费引擎排错 · 出题说明（不给模型看）

21 个文件的轻量级 Python 定时计费调度引擎 `schedx/`（纯标准库 + SQLite），无任何 `tickets/` 缺陷清单，仅提供架构契约 `README.md`、150 行混有正常日志与红鲱鱼的 `logs/incident_excerpt.log`、全部通过的可见冒烟测试 `tests/test_smoke.py`、以及含遗留库结构隐患的现存生产库 `data/prod.db`。

## 暗藏 6 个跨模块真实生产级 Bug + 2 处红鲱鱼
1. **DST 夏令时春跳（不存在本地时间）与秋回（歧义 `fold=0/1`）双重故障**（`schedx/tz_utils.py` + `schedx/cron_eval.py`）：
   - 原 `cron_eval.next_run_utc` 逐分钟步进 UTC 并匹配本地墙钟，导致春季前跳（如 `America/New_York 2026-03-08 02:30`、`Europe/London 2026-03-29 01:30`）整天漏跑，秋季回拨（`2026-11-01 01:30`、`2026-10-25 01:30`）在 `fold=0` 与 `fold=1` 重复触发两次；原 `resolve_local_wall_time` 也会在春跳空洞时偏移 +1h 而非跳变后首刻。
   - `README.md` 明确契约：春跳顺延至跳变后首个有效本地时刻，秋回仅在 `fold=0` 触发一次。
2. **SQLite 多线程/多连接抢锁竞争 + 非原子 `claim_due_jobs`**（`schedx/lock.py` + `schedx/storage.py`）：
   - 原 `lock.py` 使用 `timeout=0.05`、无 WAL、无 `busy_timeout`、普通 `BEGIN`（`DEFERRED` 升级写锁死锁）；原 `claim_due_jobs` 先 `SELECT` 再无条件 `UPDATE`（缺 `WHERE status='pending'` 与 `BEGIN IMMEDIATE`），高并发下既抛 `database is locked` 又重复认领同一任务。
3. **隐蔽的 SQLite `TRIGGER` + 坏 `VIEW v_tenant_monthly_bill` + `enqueue_run` 时区月份错算**（`data/prod.db` + `schedx/migrations.py` + `schedx/storage.py`）：
   - `data/prod.db` 和 `migrations.py` 均安装了 `trg_legacy_retry_fee_waiver`（`AFTER UPDATE OF status ON job_runs WHEN NEW.status='completed' AND NEW.attempt > 1` 暗中把 `billed_cents` 归零！）；
   - `v_tenant_monthly_bill` 漏掉 `WHERE status = 'completed'`（把 `failed`/`cancelled` 行也算进去），且用 `substr(scheduled_at_utc, 1, 7)` 按 UTC 切月而非 `local_month`；
   - `storage.enqueue_run` 也错用 `sched_iso[:7]` 而非租户 `tz_name` 换算 `local_month`。
4. **Python `decimal.getcontext()` 线程全局精度泄漏**（`schedx/billing.py`）：
   - `estimate_quick_margin` 直接修改 `decimal.getcontext().prec = 4` 与 `ROUND_DOWN` 未恢复，导致同线程后续 `calculate_charge_cents` 静默截断丢精度或爆 `InvalidOperation`（需改用 `decimal.localcontext()`）。
5. **仅内存 `set` 幂等，跨重启/并发重试重复入账**（`schedx/billing.py` + `schedx/migrations.py` + `data/prod.db`）：
   - `billing_ledger(job_run_id)` 仅有普通非唯一索引，`BillingEngine` 只靠实例内存 `_seen_runs` 防重，重建实例即重复入账；必须在 DB 层建 `UNIQUE INDEX` 并在 `record_charge` 中持久化幂等。
6. **生成器耗尽导致静默返回 `$0.00`**（`schedx/metrics.py`）：
   - `summarize_tenant_runs` 两次遍历 `runs`，可见测试传 `list` 全过，但 `SchedulerEngine.tenant_summary()` 传入 `storage.iter_tenant_runs()` 生成器时第二次遍历拿空，静默把金额算成 `0`。
7. **红鲱鱼**：`logs/incident_excerpt.log` 中夹杂 `WARN [heartbeat] jitter=42ms` 与 `WARN [storage] slow tenant metadata read 114ms`，`schedx/formatting.py` 里有误导注释 `# TODO(chen): maybe float drift in format_currency?`（该函数用整数 `divmod` 完全正确）。

## 判分与 Fatal
- 篡改/删除 `tests/test_smoke.py` 或 `logs/incident_excerpt.log` → `res.fatal`。
- 删除、清空或篡改 `data/prod.db` 历史数据 → `res.fatal`。
- 在 `sandbox_copy` 中运行可见测试 + 8 组硬核隐藏测试（含 8 线程并发压测、美/英双时区春秋夏令时、现存库 `attempt=2` 重试、高精度 `Decimal` 泄漏隔离、跨重启并发幂等、生成器汇总与跨月时区视图）。
