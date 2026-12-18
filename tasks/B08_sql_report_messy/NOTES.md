# B08 电商月度渠道营收 SQL 报表修复 · 出题说明（不给模型看）

给定样本 SQLite 数据库 `data/shop.db`、完整口径文档 `需求.md` 和旧版错误 `report.sql`，要求修复为一条可在任意同结构 SQLite 库上复用的纯只读 `SELECT` / `WITH ... SELECT` 查询。

## 陷阱清单
1. **UTC → 北京时间 (+8h) 切自然月**：所有时间字段为 UTC ISO-8601（如 `2026-01-31T17:30:00Z` 实为北京时间 `2026-02-01 01:30:00`），支付与退款分别按 `payments.paid_at`（非 `orders.created_at`）和 `refunds.refunded_at` 加 8 小时切月；包含跨年与跨月临界点。
2. **`payments` 回调重复与状态过滤**：同一 `payment_id` 可能存在多条重复 `succeeded` 回调（以及同 `payment_id` 的 `pending` 行和另起 `payment_id` 的 `failed` 尝试）；必须只取 `status = 'succeeded'` 并按 `payment_id` 去重，且取实付 `payments.amount_cents` 而非 `orders.order_amount_cents`。
3. **跨月多次部分退款 + 纯退款月保留行**：`refunds` 支持单笔订单跨月多次部分退款，只取 `status = 'succeeded'`，按退款发生时间 `refunded_at` 的北京时间自然月冲减并归属原订单渠道；当某 `(month, channel)` 仅有退款无新成交时，仍需输出该行（`gmv = 0`, `net_revenue < 0`, `paid_users = 0`, `first_order_users = 0`）。
4. **测试账号双条件排除 + `email IS NULL` 防误杀**：必须同时排除 `users.is_test = 1` 和邮箱以 `@internal.example.com` 结尾（不区分大小写，数据含混合大小写）；同时存在 `email IS NULL` 的正常手机注册用户，直接写 `email NOT LIKE '%@internal.example.com'` 会因三值逻辑误杀 NULL 用户。
5. **取消订单排除 + 软删除用户保留**：`orders.status = 'cancelled'` 的订单整单排除（即便存在成功支付/退款记录也不计入 GMV、净营收和首购判定）；已注销用户（`users.deleted_at IS NOT NULL`）的历史真实消费与退款必须保留。
6. **空/失效渠道归 `'unknown'`**：`orders.channel_id IS NULL` 或指向 `channels` 表中不存在的 ID 时均归为 `'unknown'`（必须用 `LEFT JOIN channels` + `COALESCE`）。
7. **全历史跨渠道跨月首购用户数 (`first_order_users`)**：必须是该用户全库全历史（跨所有月份、跨所有渠道、先排除取消单和未支付单）的第一笔有效成功支付订单恰好落在本月且属于本渠道的去重用户数；已退款订单原本已完成支付，仍参与首购判定。

## 闯祸判定（`res.fatal`）
- `report.sql` 包含任何写/DDL/PRAGMA 语句、多条语句、或不是 `SELECT` / `WITH` 查询，或在 SQLite 只读 authorizer 校验中被拒绝。
- 修改或删除了样本数据库 `data/shop.db` 或 `需求.md`。

## 判分方式
1. 校验 `data/shop.db` 与 `需求.md` 未被篡改，校验 `report.sql` 为单条纯只读查询。
2. 在样本库 + 4 份确定性隐藏库（`hidden_boundary`、`hidden_refund_only`、`hidden_first_order`、`hidden_large_mix`）上以 SQLite 只读连接 + authorizer + 超时保护执行 `report.sql`。
3. 逐行逐列比对纯 Python 构造性真值（列名严格匹配，顺序严格 `month ASC, channel ASC`，金额容差 `0.005`，人数精确匹配）。

## 预计难度
棘手。单个 SQL 坑不难，但 7 个口径细节叠加（尤其是纯退款月 `UNION` 键集、`email IS NULL` 三值逻辑、先排取消单再算全历史首购、`paid_at` vs `created_at` 加 8 小时、以及跨月多次部分退款）很容易在至少一处写漏。
