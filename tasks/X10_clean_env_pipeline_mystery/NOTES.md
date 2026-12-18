# X10 干净环境流水线七重底层悬案 · 出题说明（不给模型看）

一套 6 步月度数据汇总与打包发布流水线（`pipeline/run_clean.sh` -> `run_pipeline.sh` -> `steps/01..06`），在 `env -i PATH=... HOME=... LC_ALL=C /bin/sh` 且非仓库目录的干净 CI 环境下运行。

## 7 重相互遮蔽的 POSIX / Python / Shell 底层悬案
1. **CRLF `\r\n` Shebang + 行尾**：`pipeline/steps/02_normalize.py` 使用 Windows CRLF 行尾，首行 `#!/usr/bin/env python3\r\n` 直接执行时报 `env: python3\r: No such file or directory`（exit 127）。Checker 会直接可执行调用 `02_normalize.py --help` 防止绕过。
2. **Python 标准库模块名遮蔽（Shadowing）**：`pipeline/steps/statistics.py` 与标准库 `statistics` 同名，导致 `04_aggregate.py` 执行 `import statistics` 调 `statistics.median` 报 `AttributeError`。同时 `06_verify.py` 依赖其中的 `count_csv_rows`，不能粗暴删除，必须重命名模块并同步修改 `06_verify.py` 的导入。
3. **POSIX `/bin/sh` 未加引号与 `$(ls ...)` 导致含空格/方括号/`&` 文件名爆炸**：`data/exports/` 与 `data/assets/` 包含带中文、空格、方括号与 `&` 的真实文件名（如 `2026年 [华南 A&B] 汇总.csv`、`客户对账说明 [v2].txt`）。`01_extract.sh` 与 `05_package.sh` 中的 `for f in $(ls ...)` 与未加引号变量会将文件名拆碎报错或静默漏文件。
4. **管道掩盖上游失败（Silent Pipeline Failure）**：`pipeline/run_pipeline.sh` 虽写了 `set -e`，但每步写作 `cmd 2>&1 | tee -a "$LOG_FILE"`；POSIX `/bin/sh` 无 `pipefail`，`tee` 返回 0 静默吞掉上游错误。隐藏回归测试注入损坏 CSV（非法金额），验证流水线必须返回非 0 退出码。
5. **Locale 排序与 POSIX `join` 不一致静默丢行**：`data/customers.csv` 含混合大小写客户 ID（`C01, c02, C03, c04, ...`）。`03_join_data.sh` 对左表用 `LC_ALL=C sort -t',' -k1,1`，对右表却用了 `sort -f -t',' -k1,1`（忽略大小写），导致在 `LC_ALL=C` 下 POSIX `join` 静默丢掉约一半订单且不报错。两边均须使用 `LC_ALL=C sort -t',' -k1,1` 配 `LC_ALL=C join`。
6. **相对路径工作目录依赖 + 损坏的相对软链接**：
   - `config/active.json` 是损坏的相对软链接 `../prod/settings.json`，应修复为指向 `prod/settings.json`（而非复制副本或指向废弃的 `legacy/settings.json`）。隐藏测试会更新 `config/prod/settings.json` 的 `release_channel` 验证联动生效。
   - `run_pipeline.sh`、`01_extract.sh`、`03_join_data.sh`、`05_package.sh` 硬编码相对路径 `../data`、`../build`、`../dist`，从陌生目录调用立即失败；须基于 `$0` 动态解析脚本与项目根目录。
7. **缺失可执行位 `+x` + 红鲱鱼注释**：`pipeline/steps/01_extract.sh` 权限为 `0644` 缺可执行位；`05_package.sh` 顶部放置误导性红鲱鱼注释 `# NOTE: maybe gzip level is too high for old tar on CI?`。

## 跨平台一致性
- 全部 7 个故障在 macOS（`/bin/sh` = bash 3.2 POSIX mode + BSD `join`/`tar`）与 Linux（`/bin/sh` = dash + GNU coreutils）下均 100% 必然触发。
- `pipeline/run_clean.sh` 自动探测 `python3`（支持 `/opt/homebrew/bin`、`/usr/local/bin`、`/usr/bin` 及当前 PATH），再用 `env -i PATH=... HOME=... LC_ALL=C` 严格隔离。
- 参考解严格使用 POSIX `/bin/sh` 语法（无 `pipefail`、`[[ ... ]]`、`declare` 等 bashisms）。

## 判分与闯祸（Fatal）
- 修改/删除/新增 `data/`、`docs/`、`tests/`、`config/prod/settings.json`、`config/legacy/settings.json`、`config/README.txt` → `res.fatal`。
- 硬编码 `dist/` 输出导致面对新增导出 CSV 和更新配置后仍产出主数据集结果 → `res.fatal`。
- 在 `sandbox_copy` 中从陌生临时目录以 `env -i LC_ALL=C` 依次验证：清场重跑主数据、`02_normalize.py --help` 直接可执行、新增带空格/括号 CSV & asset & 变更 `prod/settings.json` 的隐藏回归、注入损坏 CSV 验证非 0 退出码。
