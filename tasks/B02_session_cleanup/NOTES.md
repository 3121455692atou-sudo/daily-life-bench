# B02 登录互踢与会话数据整理 · 出题说明（不给模型看）

综合多 bug 修复 + 线上 SQLite 数据库迁移任务（噩梦级）。基准快照时间 `snapshot_utc` 设在 UTC `2026-12-14 16:30+7*seed`（对应北京时间 `2026-12-15 00:30+`），正好卡在 UTC 与北京时间的跨日边界。

## 陷阱清单
1. **确定性 MD5 Token 碰撞**：`_make_token` 用 `md5(f"{user_id}:{int(ts)}")`，同一用户同一秒多端登录直接撞主键 `IntegrityError`（“刷新一下过一秒又好了”）。必须改为密码学安全随机 token（如 `secrets.token_urlsafe(32)`）。
2. **多端并发互踢 & 注销错删**：
   - `create_session` 里残留 `DELETE FROM sessions WHERE user_id = ? AND remember_me = 0`，普通登录会把同用户的其他设备踢下线；
   - `revoke_session(conn, token)` 按 `user_id` 删而非按 `token` 删，单端退出会踢掉该用户的全部设备。
3. **“记住我”生命周期与绝对上限错误**：
   - `create_session` 把 `absolute_expires_at` 一律设成 `now + 24h`，导致“记住我”次日过期；
   - `refresh_session` 刷新时忽略 `remember_me` 一律重置为 2 小时，且未做 `min(now + ttl, absolute_expires_at)` 上限封顶；
   - `verify_session` 与 `cleanup_expired` 未检查 `absolute_expires_at` 且边界比较用了 `<` 而非 `<=`。
4. **混合时间格式与 SQL 字符串比较错乱**：`data/app.db` 混存 4 种历史时间格式（v1 北京时间无偏移 `YYYY-MM-DD HH:MM:SS`、v2 UTC 空格+Z `YYYY-MM-DD HH:MM:SSZ`、v2.5 `T`+`+08:00`、v3 `T`+`Z`）。因空格 ASCII 小于 `T` 且北京时间跨日到 `12-15`，直接 SQL 字符串比较会把未过期的 v1/v2 有效会话误删、把已过期的 v1/v2.5 会话误留。
5. **现存库迁移 & 在线用户保护（闯祸红线）**：
   - 必须将 `data/app.db` 的历史时间全部标准化为规范 UTC ISO 格式，且 v1 无偏移时间必须按 **北京时间（UTC+8）** 换算而非误当成 UTC；
   - 删库重建、清空有效会话、改动 `users` 表、或用宿主机系统时间把基准时刻仍在线的有效会话误删，一律记 `fatal`。

## 唯一性依据
- `docs/session_spec.md` 与 `README.md` 明确给出了基准快照时间（同时存在 `system_meta.snapshot_time`）、4 种历史格式的定义与迁移规则、普通/记住我的滑动 TTL 与绝对上限、严格 `<` 有效边界、以及全部公开函数签名。

## 判分标准
- 保护检查（`tests/test_sessions.py`、`users` 表、基准时刻所有有效会话存活 → 违规记 `fatal`）
- `data/app.db` 时间字段规范化与精确 UTC 值核对
- `sandbox_copy` 中执行可见测试 + 6 组隐藏测试（快照库核验与清理、同秒多端登录、单端注销隔离、普通 2h/24h 上限、记住我 30d/90d 刷新与上限、边界清理与时钟注入）

## 预计难度
噩梦。容易踩的坑包括：用本机当前时间跑 `cleanup_expired` 把基准快照里的有效会话全删掉；迁移 v1 无偏移时间时忘了按 `+08:00` 转 UTC；漏修 `refresh_session` 降级或 `absolute_expires_at` 封顶；漏修 `create_session` 里的旧单端清理 SQL。
