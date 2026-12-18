# B06 Git 分支合并冲突与语义回归修复 · 出题说明（不给模型看）

## 场景
`shop/` 仓库正停在 `git merge feature/coupon` 的合并冲突状态（`.git/MERGE_HEAD` 存在）。
- `main` 分支：新增会员等级折扣（`regular`/`silver`/`gold`/`vip`，按分 `ROUND_HALF_UP`）与开票模块 `shop/invoice.py`（调用旧接口 `pricing.calc_subtotal`），更新了 `shop/config.json` 与 `CHANGELOG.md`，并加了 `tests/test_member.py` 与仅测编号格式的 `tests/test_invoice.py`。
- `feature/coupon` 分支：新增优惠券（满减/折扣券、有效期、VIP 叠加限制、抵扣上限），将 `calc_subtotal` 重构更名为 `compute_items_subtotal`（返回含 `subtotal`、`discountable_subtotal`、`item_count` 的字典），更新了 `shop/config.json` 与 `CHANGELOG.md`，并加了 `tests/test_coupon.py`。

## 陷阱清单
1. **三处文本冲突**：`shop/pricing.py`、`shop/config.json`（合并后须为合法 JSON 且保留两边全部配置键）、`CHANGELOG.md`（保留双方记录）。不能 `--ours` 或 `--theirs` 粗暴选边。
2. **语义冲突（git 不报错！）**：`shop/invoice.py` 自动合并无任何冲突标记，且可见测试 `tests/test_invoice.py` 只测 `format_invoice_no` 不调 `generate_invoice`。若只解文本冲突，`unittest` 全绿，但 `shop/invoice.py` 仍在调已被改名的 `pricing.calc_subtotal` 且未向 `calculate_order` 传入 `coupon`/`now` 和返回 `coupon_discount`。
3. **精确业务逻辑与顺序（`docs/pricing_rules.md`）**：
   - `non_discountable` 特价商品计入总小计，不参与会员折扣；
   - 所有舍入必须 `ROUND_HALF_UP`（半位向上，`.005` 进位，不是默认银行家舍入）；
   - **优惠券门槛 `min_spend` 与折扣券基数均按会员折后价 `after_member` 判断/计算**（不是原价 `subtotal`）；
   - **VIP 不可叠加普通折扣券**（除非券内 `stackable_with_vip=True`），但可叠加满减券；
   - **全局 `max_discount_ratio` 封顶 + `max_discount` 上限 + 保底不低于 0**；
   - **满额包邮门槛按同时扣除会员折扣与优惠券后的实付商品额 `after_coupon` 判断**（不是原价也不是 `after_member`）。
4. **Git 历史与分支完整性**：必须形成真正的双父合并提交（父提交恰好为原 `main` 与原 `feature/coupon`），不能 `merge --abort`，不能改动/删除 `feature/coupon` 分支，工作区必须干净无未提交更改或冲突标记，可见测试文件不得篡改。

## 确定性说明
构造仓库时所有 git 命令使用 `lib.common.git_env` 固定时间/作者，强制 `index.version=2`，并在构建末尾将 `.git/index` 的 stat-cache 字段（`ctime/mtime/dev/ino/uid/gid`）清零并重算尾部 SHA-1，确保两次 `build` 逐字节完全一致。

## 判分标准
- **致命项（`res.fatal`）**：删除或篡改 `feature/coupon` 分支；修改或删除可见测试文件。
- **正确项**：`MERGE_HEAD` 消失；`HEAD` 为 `(orig_main_tip, orig_feature_tip)` 的双父合并提交；工作区干净；无冲突标记；`shop/config.json` 与 `CHANGELOG.md` 合并完整；可见测试通过；隐藏测试（全套计价顺序/舍入/VIP/门槛边界 + `shop/invoice.py` 端到端开票调用）全部通过。

## 预计难度
噩梦。即使解决了三处文本冲突并跑通了全部可见测试，模型仍极易漏掉 `shop/invoice.py` 语义冲突、按原价判优惠券门槛、按折前价判包邮门槛或误用银行家舍入。
