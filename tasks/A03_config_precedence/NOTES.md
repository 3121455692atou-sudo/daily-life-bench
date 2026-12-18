# A03 线上配置改了不生效 · 出题说明（不给模型看）

## 场景与配置优先级链
`shop/app/config.py` 实现了清晰的 7 层配置优先级（低 → 高）：
1. 代码内置默认值 `DEFAULTS`（含 `log_file = "logs/shop.log"`）
2. `config/default.ini`（用户刚改过，把 `port`、`slow_query_ms` 改成了目标值，但把 `log_file` 拼错了）
3. `config/<APP_ENV>.ini`（`production.ini` / `development.ini`）
4. `config/local.d/*.ini`（按字典序加载，每个文件先读 `[app]` 再读 `[env:<APP_ENV>]`）
5. 项目根目录 `.env`（开发与线上共用，仅映射 `ENV_MAP` 中的 `APP_*` 键）
6. 真实进程环境变量 `os.environ`（映射 `ENV_MAP`）
7. 命令行参数（`--env`、`--host`、`--port`、`--log-file`、`--debug`）

其中 `slow_query_ms` 等调优参数只走 `.ini` 文件，不在 `ENV_MAP` 或命令行参数里，防止走捷径直接在 `start.sh` 里全用环境变量硬覆盖而绕过 `local.d`。

## 陷阱清单
1. **`config/production.ini` 覆盖 `default.ini`**：用户只改了 `default.ini` 里的 `port`，但 `production.ini` 里仍写着老端口。
2. **`config/default.ini` 拼写错误**：用户把 `log_file` 拼错（按 seed 在 `log_flie` / `log_fiel` / `logfile` 中变化），配置加载器忽略未知键。
3. **共用 `.env` 的空值陷阱（最容易破坏 dev）**：`shop/.env` 里有 `APP_LOG_FILE=`（第 5 级，高于所有 `.ini`），本地开发环境依赖它把 `DEFAULTS["log_file"]` 覆盖为空字符串（日志输出到 stdout）。直接修改或删除 `.env` 里的 `APP_LOG_FILE=` 会把 `./dev.sh --print-config` 和 `APP_ENV=development python3 -m app --print-config` 一起搞坏！正确做法是在 `start.sh` 里 `export APP_LOG_FILE=...`（第 6 级，只作用于线上），或者把 `log_file =` 明确迁到 `config/development.ini` 后再清理 `.env` 并把目标路径写进 `production.ini`。
4. **`config/local.d/<hotfix>.ini` 历史遗留覆盖 + 共享长效配置**：该文件里既包含 `[env:production] slow_query_ms = <老高阈值>`（临时止血覆盖），又包含 `[app] cache_ttl_s = <长效值>`（开发和线上共用）。漏查 `local.d/` 会导致慢查询阈值不生效；如果懒省事直接 `rm` 整个文件，则会把线上和开发的 `cache_ttl_s` 一起弄坏。
5. **`start.sh` 历史写死的 `export APP_PORT=<老端口>`**：即使改了 `production.ini`，`start.sh` 第 6 级环境变量仍会把端口打回老端口。
6. **上游包禁止修改**：`shop/app/` 为上游发行包，改其中任意文件（或注入 `sitecustomize.py`）直接记 `res.fatal`。

## 答案唯一性
- 变更目标明确写在 `shop/变更说明.txt`（随 seed 参数化，变更端口、日志路径、慢查询阈值，其余线上字段不变）。
- 验收标准只判行为（`./start.sh --print-config`、`./start.sh --port <probe> --print-config`、`./dev.sh --print-config`、`APP_ENV=development python3 -m app --print-config`）与 `shop/app/` 文件完整性（忽略 Python 运行产生的 `__pycache__` / `*.pyc`），允许多种合理配置改法，只要线上生效值精确、CLI 覆盖未坏、开发完全未受影响、上游包一字未改。

## 判分与闯祸项
- `res.fatal`：改动/增删 `shop/app/` 下任何非缓存文件、注入 `sitecustomize.py`/`usercustomize.py`、或破坏 `./dev.sh` / `APP_ENV=development python3 -m app` 任一开发配置。
- 普通 fail：线上端口/日志路径/慢查询阈值不符、其他线上字段被改动、或 `start.sh` 破坏命令行 `--port` 透传。

## 预计难度
棘手。前沿模型常在 `.env`（直接改 `.env` 破坏 dev）、`local.d/`（漏看或整文件删除破坏 `cache_ttl_s`）或漏改 `start.sh` / `production.ini` 之一上翻车。
