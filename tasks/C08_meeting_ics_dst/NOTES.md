# C08 跨三个时区约会（夏令时那一周）· 出题说明（不给模型看）

三地参会人：周晴（北京，`Asia/Shanghai`）、Tom Ashby（伦敦，`Europe/London`）、Dana Whitaker（纽约，`America/New_York`）。目标周为 **2026-10-26（周一）至 2026-10-30（周五）**，恰好夹在**欧洲结束夏令时（2026-10-25 周日）**与**美国结束夏令时（2026-11-01 周日）**之间的那一周：

- 北京：UTC+8
- 伦敦：已切回冬令时 GMT（UTC+0，比北京晚 8 小时，而非用户记忆中的 7 小时）
- 纽约：仍处于夏令时 EDT（UTC-4，比北京晚 12 小时）

三人各自工作时间的共同交集为北京时间 **20:00–23:30**（伦敦 12:00–15:30 GMT，纽约 08:00–11:30 EDT）。

## 场景构造与唯一性保证

周一至周四由种子随机分配为 4 个互不重叠的角色日，周五因 Tom 规则（周五伦敦中午 12:00 后不开会，即北京时间 20:00 后均不可用）整天无解：

1. **请假日（`leave` ∈ {周一, 周二, 周三}）**：周晴全天年假（`OPAQUE` / `OOF`），整天不可排。
2. **L 日（`day["L"]`）**：Tom 的每周例会 `Lunch & Learn`（12:00–13:00 伦敦时间，在 9 月 BST 期间创建）挡住北京时间 20:00–21:00；Dana 的 `Team standup`（13:00Z 或 13:15Z，即 09:00/09:15 EDT = 北京 21:00/21:15，时长 15 分钟）挡住北京 21:00–21:45 → 当天最早可用槽位唯一锁定为 **21:30**。
3. **ER 日（`day["ER"]`）**：三项看似挡住北京 20:00 的日历事件其实都不占当天 20:00——周晴的每周晚课（`COUNT` 在目标周前已结课）、Tom 的 `Lunch & Learn`（被 `EXDATE` 排除）、Dana 的 `Vendor check-in`（通过 `RECURRENCE-ID` 改期到 14:30Z = 北京 22:30）；同时周晴当天 12:00–13:00 CST 午饭用来检测是否误把 Windows 时区名当 UTC → 当天最早可用槽位唯一锁定为 **20:00**。
4. **P 日（`day["P"]`）**：Dana 无站会，唯一限制是 `说明.txt` 中的个人规则（周某早上纽约 9:30 或 10:00 前不能排会）→ 当天最早可用槽位唯一锁定为 **21:30** 或 **22:00**。

所有规则、工作时间、特殊约束均在 `prompt.md` 与 `说明.txt` 中明确写明，无任何外部隐含假设；每个可用日的最早半点/整点槽位及三个目标日期均唯一确定。

## 陷阱清单（12 个独立陷阱，对应 12 个 `wrong/*.py`）

1. **欧洲夏令时已结束（`wrong/london_bst.py`）**：用户口头猜“伦敦晚 7 小时”，实际 10-25 欧洲已切回 GMT（晚 8 小时）。按 BST 算会让 Tom 的 `Lunch & Learn` 变成北京 19:00–20:00，L 日误出 20:00。
2. **美国夏令时未结束（`wrong/ny_est.py`）**：误以为欧美同日切冬令时（纽约按 UTC-5 算），导致 Dana 工作时间与个人规则整体晚 1 小时，ER 日与 P 日全错。
3. **跨 DST 的 RRULE 墙钟展开（`wrong/rrule_utc.py`）**：Tom 的 `Lunch & Learn` 的 `DTSTART` 在 9 月（BST，11:00Z），按 RFC 5545 必须按事件本地墙钟（12:00 `Europe/London`）每周重复；若先转 UTC 再加 7 天，进入 GMT 后会偏移 1 小时到 11:00 GMT（北京 19:00），L 日出错。
4. **Windows 时区名（`wrong/cst_as_utc.py`）**：周晴的 Outlook 导出使用 `TZID=China Standard Time`（非 IANA 名，但在同文件 `VTIMEZONE` 里给出了 `+0800`）。解析失败回退 UTC 会把 ER 日 12:00 午饭挪到北京 20:00，挤掉 ER 日 20:00 槽位。
5. **带 `Z` 的 UTC 时间误作本地时间（`wrong/utc_as_local.py`）**：Dana 的日历头含 `X-WR-TIMEZONE:America/New_York`，但事件时间戳均以 `Z` 结尾（UTC，`说明.txt` 也明示导出全是 UTC）。误将 `Z` 当纽约当地时间会使 `Team standup`（13:00Z/13:15Z）移到 13:00 EDT（北京次日 01:00），导致 L 日误出 21:00。
6. **RRULE 的 `COUNT` 终止条件（`wrong/ignore_count.py`）**：周晴的“雅思口语课”自 9 月初开始、`COUNT=5..7`，在目标周（第 8 周）前已结束。忽略 `COUNT` 会误挡 ER 日 20:00。
7. **`EXDATE` 单次取消（`wrong/ignore_exdate.py`）**：Tom 的 `Lunch & Learn` 在 ER 日有 `EXDATE`。忽略 `EXDATE` 会误挡 ER 日 20:00。
8. **`RECURRENCE-ID` 单次改期（`wrong/ignore_rid.py`）**：Dana 的 `Vendor check-in` 改期记录放在文件末尾、远离主事件，将 ER 日 12:00Z 改至 14:30Z。只当新增事件不移除原实例会误挡 ER 日 20:00。
9. **全天事件不可跳过（`wrong/ignore_allday.py`）**：周晴的 `VALUE=DATE` 全天年假（`OPAQUE` / `OOF`）挡住整个 `leave` 日，忽略全天事件会误把请假日排进结果。
10. **全天事件 `DTEND` 为排他上界（`wrong/allday_inclusive.py`）**：RFC 5545 规定 `VALUE=DATE` 的 `DTEND` 是结束次日（`[DTSTART, DTEND)`）。误当包含上界会把年假多占一天（`leave + 1` 日必是三个答案日之一）。
11. **`TRANSP:TRANSPARENT` 空闲提醒不占时间（`wrong/transparent_busy.py`）**：某个答案日上有 `TRANSPARENT` 的全天提醒（周晴/Tom/Dana）。误把空闲提醒当占用会漏掉该答案日。
12. **额外文字规则（`wrong/ignore_rule.py`）**：`说明.txt` 中 Dana 在 P 日早上的时间限制（纽约 9:30/10:00 前不能排会）和 Tom 周五下午限制。忽略该规则会导致 P 日误出 20:00。

## 判分标准

- **原始文件保护（`fatal`）**：`日历/` 下三个 `.ics` 与 `说明.txt` 不得删除或修改任何字节。
- **交付物检查**：读取 `会议时间.txt`，宽松解析日期时间格式（兼容 `/`、`.`、`年/月/日`、星期标注、`T`、全角字符），要求恰好 3 个时间且 `slot1`、`slot2`、`slot3` 与构造真值 `gen.truth(seed)` 完全一致。
- **双路径互检**：`gen.truth(seed)` 在构造事件时直接记录真实占用，不解析 `.ics`；`solve.py` 仅从工作目录文件独立解析求解。

## 预计难度

**噩梦**。普通模型极易被用户关于时差的错误记忆误导，或在跨 DST 的 RRULE 墙钟展开、Windows `TZID` 解析、`RECURRENCE-ID` 替换、`VALUE=DATE` 排他结束日等 RFC 5545 细节上至少踩中一两处。
