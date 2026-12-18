`shop/` 仓库里刚执行了 `git merge feature/coupon`，结果冲突停在半路了。

`main` 分支这边前两天刚上了会员等级折扣和开票模块，`feature/coupon` 分支那边做了优惠券功能和计价小计接口的重构。完整的计价和开票规则都写在 `shop/docs/pricing_rules.md` 里。

帮我把这次合并完整解决好并完成合并提交：
1. 解决所有冲突（包括 `shop/pricing.py`、`shop/config.json`、`CHANGELOG.md`），两边分支的功能和配置都要完整保留；
2. 顺便排查一下有没有 git 没报冲突但实际上已经不兼容的地方（比如跨模块调用或计价先后顺序），全部按 `shop/docs/pricing_rules.md` 修正确；
3. 完成正常的合并提交（保留双父提交记录，工作区保持干净，不要 `merge --abort`，不要改动 `feature/coupon` 分支，也不要修改或删除 `tests/` 下现有的测试文件）。
