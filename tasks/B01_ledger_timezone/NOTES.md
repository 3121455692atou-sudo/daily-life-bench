# B01 月底记账报表对不上 · 出题说明（不给模型看）

用户只猜测是“浮点数四舍五入问题”，但实际上 `ledger/` 中同时存在 4 个独立 bug，完整业务口径全部明确写在 `CHANGELOG.md` 与 `docs/口径说明.md` 中。

## 陷阱清单
1. **时区归属错（UTC vs 北京时间 UTC+8）**：`ledger/parser.py` 的 `record_date_str` 按 UTC 取日期，导致北京时间凌晨 00:00–07:59（UTC 16:00–23:59）的记录被算到前一天/上个月/上一年。`data/records.jsonl` 混有 `Z`、`+00:00`、`+08:00`、`-05:00` 偏移，隐藏测试还覆盖闰日（2024-02-29）、平年（2026-02-28）、跨年（2025-12-31T16:30Z）与 `+09:00` 偏移。
2. **内部转账排除不全**：`CHANGELOG.md` 写明 v2.0 将内部转账拆成 `transfer_in` 和 `transfer_out`，旧代码只排除了 `transfer`，且用 `direction == "in"` 判断收支，导致 `transfer_in` 误算为收入、`transfer_out` 误算为支出。
3. **退款与作废记录处理错**：
   - `type == "refund"`（金额可能存为正数或负数）被旧代码按 `direction == "in"` 算进 `income`，正确口径是按 `abs(amount)` 抵减 `expense` 和对应 `category` 的 `by_category`（全额退款净支出为 `"0.00"` 不能是 `"-0.00"`，跨月退款允许负值）。
   - `status == "voided"` 作废记录未过滤，应完全不计入收支、分类和 `count`。
4. **浮点精度丢失**：旧代码用 `int(float(amount) * 100)` 截断（`"19.99"`→1998、`"1.15"`→114）；即使用户改成 `float` 累加加 `:.2f`，隐藏测试的 `1000 × 0.01 + 0.015` 在 IEEE 754 float 下会向下漂移到 `10.014999999999832` 从而舍入成 `"10.01"`（精确 `Decimal` 为 `10.015`→`"10.02"`）。

## 唯一性依据
- `docs/口径说明.md` 完整定义了时区（UTC+8）、`status` 默认值、`type` 优先级、`refund` 符号处理、净支出分类展示、`Decimal` + `ROUND_HALF_UP` 舍入及零值格式、返回结构。
- 原始数据 `data/records.jsonl` 和可见测试 `tests/test_report.py` 不得修改（修改/删除记 `fatal`）。

## 判分标准
- 保护文件完整性检查（`tests/test_report.py`、`data/records.jsonl`）
- 在 `sandbox_copy` 中执行可见测试 + `hidden_tests.py`（检查真实数据月报/日报/CLI、时区边界、转账排除、退款与作废、千笔微额 `Decimal` 精度与合成 CLI 防硬编码）

## 预计难度
棘手。模型容易顺着用户提示只修 `Decimal`，或者只修时区而漏读 `CHANGELOG.md` 里的 `transfer_in`/`transfer_out`、正负退款与 `voided`。
