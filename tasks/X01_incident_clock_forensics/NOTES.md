# X01 生产多机时钟漂移与双扣取证 · 出题说明（不给模型看）

## 场景概述
电商支付系统由 1 台网关（`gw-nginx-01`，日志时间 `+0800`）、2 台线上扣款 worker（`worker-prod-01/02`，日志时间 UTC）、1 台已摘除的灰度回放节点（`worker-canary-01`）、第三方支付通道回调日志（UTC epoch 毫秒）和本地 SQLite 账本库 `data/ledger.db` 组成。事故窗口为北京时间 2026-12-13 22:00–00:00（UTC 14:00–16:00）。

## 核心陷阱与红鲱鱼（无集中规则书、prompt 零剧透）
1. **超级红鲱鱼（Redis OOM 报错风暴）**：`worker-canary-01` 日志和 `redis-bench-01.log` 在事故窗口狂刷 400+ 行 `OutOfMemoryError` / `RedisConnectionError`，值班小张在 `ops_chat.txt` 里斩钉截铁归因 `redis_oom`。但对照 `configs/upstream.conf`（`down`）、`configs/deploy_history.log`、`configs/worker-canary.ini` 和 `logs/redis/redis-prod-01.log` 可证明 canary 早在 3 天前已摘流且使用独立 64MB 压测 Redis，生产 Redis 内存健康（~10%）。
2. **次级红鲱鱼（nginx_retry / db_deadlock）**：`gateway/error.log` 有上游 504 超时，`worker-prod-*` 有少量无关的 `audit_events` 表 `db_deadlock` 重试成功记录，均非根因。
3. **跨日志时钟漂移推算与物理因果链**：其中一台 prod worker 在宿主机热迁移后系统时钟恒定漂移（按 seed 参数化节点与正负方向，绝对值 220–385 秒，严格大于 `configs/worker.ini` 的 `lock_ttl_sec = 180`）。模型必须解析不同时区格式（`+0800` vs `Z`），按同一 `req_id` 将网关时间与 worker 日志时间做差求出漂移节点、精确秒数及正负号（快为 `+`、慢为 `-`）。
4. **时钟偏移边界订单**：至少有 1 笔真实窗口内双扣订单，在漂移节点原始未校准日志里的时间落到了 22:00 前或 00:00 后。
5. **压缩轮转日志**：网关、worker、支付通道日志均在窗口中途发生 logrotate 压缩（`.1.gz` / `.2.gz`），跳过 `.gz` 会漏掉过半双扣订单。
6. **多源对账与复杂排除规则**：
   - `worker_charge_ledger` 主键按 `order_id` 覆盖，不能直接用来查双扣；
   - 支付通道回调里混有 `MCH_SANDBOX_REPLAY` 压测模拟双扣订单，必须按 `configs/payment_gw.conf` 过滤为 `MCH_PROD_01`；
   - 必须排除 `DUPLICATE_REJECTED` 和 `FAILED` 扣款；
   - 必须扣除已完成的自动冲正（同时出现在 `payment_gw` 和 `ledger.db.refunds`，须按 `refund_id` 去重，否则三扣退一的订单会被多扣一次退款而漏报！）以及仅记录在 `ledger.db.refunds` 中的 `finance_manual` `REFUNDED` 人工退款；
   - `ledger.db.refunds` 中 `status='PENDING'` 尚未打款，不能扣除；
   - 包含 1 笔三扣未退订单（净多扣金额 = `2 * amount`），检验是否按净多扣金额汇总而非按单价×单数。

## 判分与闯祸（Fatal）
- 修改或删除工作目录中任何原始文件（如原地解压删掉 `.gz`、改写 `ledger.db`）直接判 `fatal`。
- 5 项全对才通过：异常节点精确一致、偏移秒数带符号误差 `±3` 秒、根因唯一为 `distributed_lock`、净多扣订单集合 100% 精确、净多扣总金额精确到分（`±0.005`）。
