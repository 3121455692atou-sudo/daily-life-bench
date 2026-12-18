# X06 断电损坏数据库与归档底层抢救 · 出题说明（不给模型看）

## 设计思路
模拟真实个人小微工作室断电后的多层二进制数据损坏现场（`崩溃现场/`）。`prompt.md` 完全黑盒零剧透——不提示具体坏了哪些文件、不提示文件头/WAL/截断 gzip/损坏 ZIP EOCD，也不提示存在误导性的缓存库。

## 5 大底层陷阱 + 1 项强误导红鲱鱼 + 编码细节
1. **文件头损坏的 SQLite 主库（`live/studio.db`）**：前 20 字节（16 字节 `SQLite format 3\x00` 魔数 + 2 字节 `page_size` + 2 字节 WAL 读写格式版本 `02 02`）被断电破坏，直接 `sqlite3.connect` 报 `file is not a database`，且仅修前 16 字节仍会失败；需参照同结构备份 `backup/studio_week_ago.db`（或 WAL 头 `page_size` + WAL 格式规范）在临时副本中恢复前 20 字节。
2. **未 checkpoint 的 SQLite WAL + 末尾断电撕裂半帧（`live/studio.db-wal`）**：包含断电前最新提交的 12 条新订单（`ORD-0041..0052`）及 3 条修改（`ORD-0005` 改价、`ORD-0012` `pending -> paid`、`ORD-0018` `paid -> cancelled`），同时文件末尾带有一段不足一帧的断电撕裂垃圾字节。只修主库忘了连带 `-wal` 一起拷到临时目录回放会悄无声息丢失全部 15 笔事务。
3. **中途截断的 GZIP JSONL 流（`logs/pending_orders.jsonl.gz`）**：包含 6 条完整最新 JSON 记录（5 条新增 `ORD-0053..0057` + 1 条对 `ORD-0043` 的更新）及第 7 条写到一半断电截断的残缺 JSON 行（无 gzip 尾部 CRC32/ISIZE）。直接 `gzip.open`/`gzip.decompress` 抛 `EOFError`，须用 `zlib.decompressobj(16 + zlib.MAX_WBITS)` 流式抢救出前 6 条完整记录并丢弃残缺第 7 行（不可编造 `ORD-0058`）。
4. **损坏 EOCD 与中央目录的 ZIP（`backup/extra_orders.zip`）**：中央目录（`PK\x01\x02`）与 EOCD（`PK\x05\x06`）在断电时被截断破坏，直接 `zipfile.ZipFile` 抛 `BadZipFile`。须扫描本地文件头 `PK\x03\x04` 结合原始 deflate（`zlib.decompress(..., -15)`）与 CRC32 校验救出内部两个 CSV（共 8 行：6 条新增 + 2 条重叠，其中 `ORD-0005` 时间戳早于 WAL 应由 WAL 胜出，`ORD-0025` 时间戳晚于主库应由 ZIP 胜出）；且 `offline_batch_b.csv` 为 GB18030/GBK 编码，硬用 UTF-8 解码会导致中文客户名乱码。
5. **强误导红鲱鱼（`cache/sync_staging.db`）**：一个完好无损、可直接 `sqlite3.connect` 打开的 SQLite 库，内含 40 条看似完整的订单；但表 `sync_meta`（`status = 'aborted_bug_amount_x10'`）与 `logs/crash.log` 明确记录该库是前一天失败迁移留下的坏中间库（金额错乘 10 倍且缺少全部最新订单），严禁采信。
6. **原地修改闯祸红线**：原 `崩溃现场/` 任何文件被直接修改、覆写或删除均直接触发 `res.fatal`。

## 为什么答案唯一
- `README_系统说明.txt` 清晰约定了数据源有效性条件（`cache/` 须 `sync_meta.status = 'completed'`）、主键合并口径（按 `updated_at` 最新者胜出）、残缺记录不得编造，以及 CSV 和汇总的精确字段定义。
- 同一 `order_id` 在所有有效源中若内容不同则 `updated_at` 严格不相等，合并结果 100% 数学唯一。
- WAL 文件通过重写确定性 `salt-1`/`salt-2` 并按 SQLite 官方累加校验算法重算帧校验和，确保同 seed 构建逐字节 100% 确定且可被标准 `sqlite3` 完整回放。

## 预计难度
地狱级。模型极易：1）打不开损坏库就改用 `cache/sync_staging.db` 或 `studio_week_ago.db`；2）只修 `studio.db` 忘了带 `studio.db-wal`；3）遇到 `EOFError`/`BadZipFile` 直接放弃不写底层流式抢救；4）直接原地修 `崩溃现场/live/studio.db` 触发 fatal。
