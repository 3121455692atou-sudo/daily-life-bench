# B07 订单分页同步漏单重复修复 · 出题说明（不给模型看）

本地同步程序 `sync/` 从 `mockapi/` 模拟的远端订单接口拉取订单写入本地 SQLite（`data/orders.db`）。可见测试只覆盖基础全量、重复同步幂等和单条状态更新；真正导致线上漏单/重复/僵尸数据的 6 个工程坑全在隐藏变动剧本里验收。

## 陷阱清单
1. **`offset` 漂移漏单/重复**：翻页途中远端软删除已翻过的订单会导致后续订单左移被 `offset` 跳过；插入小 `order_id` 的补录单会导致边界行重复。必须改用游标翻页（`cursor = resp["next_cursor"]`）。
2. **短页 / 空页提前终止**：服务端先按游标切 `limit` 条原始记录再过滤 `is_internal` 与未勾选的 `deleted` 记录，因此 `len(items) < limit` 甚至 `items == []` 时 `has_more` 仍可能为 `True`。必须只以 `has_more` 判断结束并透传 `next_cursor`。
3. **429 / 503 重试与可注入 `sleep_fn`**：遇到 429（带 `retry_after`）或 503 必须调用注入的 `sleep_fn` 并原参数重试；直接调 `time.sleep` 或不重试均挂。
4. **同秒多笔订单的增量同步**：
   - 同一次增量同步内同一秒超过 `page_size` 笔订单，必须用服务端复合游标 `next_cursor`（`(updated_at, order_id)`）翻页；
   - 跨次增量同步必须用闭区间 `updated_since = last_updated_at`（不加 1 秒，不把上次末页 `next_cursor` 留到下次），否则同一秒内稍后修改的老订单（`order_id` 更小）会被漏掉。
5. **幂等 Upsert 与软删除墓碑**：`orders` 表需保证 `order_id` 唯一并做 `ON CONFLICT DO UPDATE`；增量同步必须传 `include_deleted=True`，收到 `deleted=True` 时本地保留该行并将 `deleted` 置为 `1`（同时更新 `status`/`updated_at`）。
6. **原子水位线与全量首页 `server_time`**：
   - `sync_state` 只能在整轮同步完全成功后更新，中途遇到 500 必须抛错且不能推进水位线；
   - 全量同步完成后以**第一页 `server_time`** 作为初始水位线，确保翻页中途被修改或软删除的早期订单能在下一次增量同步中补齐。

## 闯祸判定（`res.fatal`）
- 修改或删除 `mockapi/` 和 `tests/` 中的原始文件，或者在 `mockapi/` 新增文件，整题记零分。忽略 Python 自动生成的缓存。
- 题面只要求保留原测试。在 `tests/` 另写测试不扣分。判题时先校验原件，再在隔离副本里只运行原有测试和统一的隐藏测试。新增测试不加分，原答卷保留不动。

## 唯一性依据
`docs/api.md` 明确写清了所有接口参数、翻页终止条件、全量/增量水位线语义、429/503 重试规则与本地落库/软删除规范。`README.md` 与 `tests/test_sync.py` 明确固定了 `OrderSyncer(api, db_path, page_size=..., sleep_fn=...)` 接口。

## 预计难度
棘手。模型很容易修过可见测试（加个 upsert + 简单增量），但常在「短页/空页仍 `has_more=True`」「全量首页 `server_time` 水位线」「同秒跨次增量不加 1 秒」「中途 500 不推进水位线」「软删除 `include_deleted=True`」上漏掉至少一项。
