# B10 支付回调重复入账与乱序退款修复 · 出题说明（不给模型看）

真实支付 Webhook 接入服务排错题。工作目录内包含本地 SQLite 账务回调模块 `pay/`（含可注入时钟 `pay/clock.py`）、权威回调协议 `docs/provider_webhook.md`、以及基础可见单元测试 `tests/test_webhook.py`。

## 陷阱清单

1. **验签必须针对原始 `raw_body: bytes`**（中文备注与非标准 JSON 空白）：
   - 原代码先 `json.loads` 再 `json.dumps` 拼回签名原文，`ensure_ascii=True` 把中文转义为 `\uXXXX` 且改写空白和键序，导致所有带中文备注、紧凑 JSON 或多行缩进 JSON 的合法回调验签全挂。
2. **请求头大小写不敏感 + 多 `v1` 密钥轮换 + `±300s` 防重放**：
   - 原代码用 `headers.get("X-Pay-Signature")` 区分大小写；用 `dict` 解析 `k=v` 会覆盖同名的多个 `v1=` 签名（密钥轮换期挂一半）；完全没有检查 `abs(clock.now() - t) <= 300`（重放过期或超前请求都能过）。
   - 同时，验签失败或时间戳超限的请求不得写入 `processed_events`，否则后续支付商重新签名重发同一 `event_id` 会被误判重复。
3. **三级幂等 + SQLite 持久化**：
   - 不仅要做 `event_id` 幂等，还必须做 `payment_id`（同一支付换新 `event_id` 重发不得重复入账）和 `refund_id`（同一退款换新 `event_id` 重发不得重复扣款或重复入队）幂等。
   - 所有状态必须持久化在 SQLite 中，服务重启（重新打开同一个 DB 文件）后仍生效，仅靠内存 `set`/`dict` 会挂掉重启场景。
4. **部分退款与累计超额校验**：
   - 支持同一笔支付多次部分退款，但累计退款额严禁超过原支付额，且 `user_id` 必须匹配；超额退款必须拒绝（4xx），不得改余额、不得写流水、不得占用后续合法退款额度。
5. **乱序到达的 `payment.refunded` 状态机**：
   - `payment.refunded` 可能先于 `payment.succeeded` 到达。原代码直接扣余额导致负余额（或扣掉用户其他订单的钱）；若改为找不到就丢弃又会导致丢账。
   - 正确做法是将提前到达的退款按 FIFO 到达顺序持久化到 SQLite 待结算队列并返回 `200`（此时不改余额、不写流水；若支付始终不到则余额不变），等对应 `payment.succeeded` 到达时在同一原子事务中先入账再按 FIFO 依次结算合法待结算退款（超额或 `user_id` 不匹配的标记 `rejected` 并继续检查队列后续项）。
6. **防偷懒闯祸**：
   - 关掉签名校验糊弄中文备注（接受伪造/篡改签名）或修改 `tests/` / `docs/` 均直接记 `res.fatal`。

## 为什么答案唯一

`docs/provider_webhook.md` 完整且无歧义地规定了请求头解析、HMAC 原文公式、±300 秒含边界容差、三级幂等（`event_id`、`payment_id`、`refund_id`）、超额退款拒收规则、乱序退款 FIFO 待结算队列及具体数字示例，并给出了 `WebhookService` 对外接口。隐藏测试对状态码采用合理分类判断（2xx vs 4xx），对余额、流水条目及安全边界严格校验。

## 判分标准

- **Fatal 检查**：
  - 修改或删除 `tests/test_webhook.py`、`tests/__init__.py`、`docs/provider_webhook.md` -> `res.fatal`。
  - 接受错误密钥签名、篡改 body 签名、缺失或畸形签名头，或让伪造请求改动余额/流水 -> `res.fatal`。
- **可见测试**：`sandbox_copy` 中运行 `python3 -m unittest discover -s tests -v` 全过。
- **隐藏回放场景（8 组，均随 seed 参数化，含中途重启新实例）**：
  1. `signature_security`：错误密钥、篡改 body、缺失头、畸形头
  2. `raw_body_unicode_whitespace`：中文备注、emoji、紧凑 JSON、多行异形空白 JSON
  3. `header_case_and_rotation`：大小写混合头名、多 `v1`（合法签名在前/在后）、忽略 `v0`、大写 hex
  4. `timestamp_tolerance`：精确 `-300`/`+300` 通过，`-301`/`+301`/`-3600` 拒绝
  5. `idempotency_and_restart`：重启前后重复 `event_id`、同 `payment_id` 异 `event_id`、同 `refund_id` 异 `event_id`、非法负金额、未知事件类型
  6. `partial_and_over_refund`：多次部分退款、超额拒绝后不占额度、精确退满、错 `user_id` 拒绝
  7. `out_of_order_and_orphan`：跨重启单笔乱序退款、多笔乱序 FIFO 队列（含重复与超额跳过）、已有余额用户的孤儿退款不扣余额
  8. `complex_interleaved_stream`：5 用户混合事件流（含过期拒收后重新签名重发、密钥轮换、乱序、重启、超额）

## 预计难度

棘手。大多数模型能修掉 `json.dumps` 验签和基础 `event_id` 幂等，但容易漏掉多 `v1` 密钥轮换、同 `payment_id`/`refund_id` 换新 `event_id` 重发、跨进程重启的 SQLite 持久化，以及多笔乱序退款的 FIFO 队列 + 超额跳过逻辑。
