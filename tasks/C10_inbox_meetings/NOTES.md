# C10 百封邮件里整理下周日程 · 出题说明（不给模型看）

从 90–102 封真实形态的企业邮箱 `.eml` 导出文件（位于 `邮件/`）和 `邮件整理说明.txt` 中，为收件箱主人沈思远（北京时间 `Asia/Shanghai`）整理出下周 **2026-10-26（周一）至 2026-11-01（周日）** 的全部有效会议，输出 UTF-8 编码的 `下周日程.csv`。

## 场景构造与唯一性保证

- 工作目录包含 `邮件整理说明.txt` 与 `邮件/msg_001.eml` .. `msg_09x.eml`（文件名按种子乱序编号，不反映时间先后）。
- 最终有效会议固定为 **12 场**（M01–M12，均随种子参数化日期、时刻、会议室、主题、组织者与编码方式），同时混入 **8 类取消/越窗/干扰会议场景**（D01–D09）及 **64–72 封企业噪声邮件**（系统监控告警、CI/Git 通知、行政/HR 公告、财务报销、行业周刊、商业峰会推广、工单、文档评论、休假自动回复、云账单附件等）。
- 所有口径（北京时间统计窗口、以开始时间北京日期判窗、同 UID 以最高 `SEQUENCE` 为准、取消优先排除、仅会议组织者本人更晚发出的正式文字/HTML 通知生效、无 `.ics` 正式通知取解码后邮件标题、转发仅供知悉及未敲定意向不计入、排序规则）均在 `邮件整理说明.txt` 与 `prompt.md` 中明文规定，无任何隐含假设。
- **双路径互检**：`gen.truth(seed)` 在构造邮件场景时直接记录每场会议的真实最终状态，绝不回读 `.eml`；`solve.py` 仅使用 Python 标准库（`email`、`html.parser`、`zoneinfo`、`csv`）独立读取工作目录里的文件，绝不导入 `gen`。

## 陷阱清单（11+ 个独立陷阱，对应 12 个 `wrong/*.py`）

1. **多版本 `SEQUENCE` 与乱序文件名（`wrong/first_sequence_not_latest.py`、`wrong/filename_order_overwrite.py`）**：
   - M03 拥有 `SEQUENCE:0`、`1`、`2` 三封邮件，强制文件编号顺序满足 `idx(SEQ=0) < idx(SEQ=2) < idx(SEQ=1)`：只保留首封会取到 `SEQ=0`，按文件名顺序后盖前会取到 `SEQ=1`，只有按最高 `SEQUENCE` 才能取到 `SEQ=2`。
   - M04 从上周（10-23）经 `SEQUENCE:1` 改期到下周，且 `idx(SEQ=1) < idx(SEQ=0)`。
   - M01 含有同 `UID` 同 `SEQUENCE:0` 的重复重发邮件，必须去重。
2. **`METHOD:CANCEL` 与组织者取消邮件（`wrong/ignore_cancel.py`）**：
   - D01 的 `METHOD:CANCEL`（`SEQ=1`）文件编号排在 `METHOD:REQUEST`（`SEQ=0`）之前；D02 通过组织者后续发出的纯 HTML `GB2312` 邮件正式取消。忽略取消或按文件名覆盖都会把已取消会议误列入。
3. **跨时区换算与跨日变更（`wrong/ignore_timezone.py`）**：
   - 覆盖 `TZID=Asia/Shanghai`、Outlook Windows 时区 `TZID=China Standard Time`（带 `VTIMEZONE`）、`TZID=America/New_York`、`TZID=Europe/London`、`TZID=America/Los_Angeles` 及 `UTC`（`Z` 结尾）。
   - M09（洛杉矶晚间 PDT）与 M05（纽约周日晚 EDT）换算为北京时间后日期均变为**次日**。
4. **欧美错峰夏令时切换（`wrong/wrong_dst_offset.py`）**：
   - 欧洲已于 **2026-10-25** 结束夏令时（M06 伦敦会议为 GMT UTC+0，不再是 BST UTC+1）；
   - 美国于 **2026-11-01 02:00** 结束夏令时（M07 落在 11-01 上午纽约时间，已切回 EST UTC-5 而非 EDT UTC-4）。必须用 `zoneinfo` 精准换算。
5. **跨日时区窗口边界（`wrong/wrong_window_local_date.py`）**：
   - M05 在纽约当地为周日 `2026-10-25` 晚（窗外），换算北京时间为周一 `2026-10-26` 上午（**窗内，必须纳入**）；
   - D03 在纽约当地为周日 `2026-11-01` 晚（看似窗内），换算北京时间为周一 `2026-11-02` 上午（**窗外，必须排除**）；
   - D06 为 `2026-10-25 14:00Z`（北京时间 `2026-10-25 22:00`，距窗口起点差 2 小时，窗外）。
6. **组织者纯文字/HTML 改期与无 `.ics` 正式通知（`wrong/ignore_text_reschedule.py`）**：
   - M10 为组织者后发 `GBK` `quoted-printable` 纯文本邮件改期改地点；M11 为组织者后发纯 HTML 邮件改期改地点；M12 为无 `.ics` 正式会议通知邮件；D02 为组织者纯 HTML 取消邮件。
   - 同时放入 D09（非组织者同事礼貌询问“能否改到下午”）作为反例，验证必须核对发件人是否为原组织者且为明确通知。
7. **仅含 HTML 正文无 `text/plain` 与 HTML 实体（`wrong/ignore_html_only.py`、`wrong/raw_html_entities.py`）**：
   - M11、M12、D02 均只有 `text/html` 正文而无 `text/plain`，且包含 `<table>`/`<ul>`/`<b>` 标签以及 `&amp;`（如 `B栋 508（研发&amp;测试中心）`）、`&#26102;&#38388;`（“时间”）、`&nbsp;`、`&mdash;` 等实体。
8. **多样 MIME 结构、字符集与 RFC 2047 / RFC 2231 编码（`wrong/garbled_rfc2047.py`）**：
   - 混合 `multipart/mixed`、`multipart/alternative`（M02/M06 的 `text/calendar` 直接内嵌在 `multipart/alternative` 中而非附件）、`application/ics` 带 RFC 2231 中文附件名（`会议邀请.ics`）、`base64` 与 `quoted-printable` 传输编码、`UTF-8` / `GBK` / `GB2312` 字符集。
   - M12 的会议主题仅写在 `GB2312` RFC 2047 编码的 `Subject:` 头中（正文注明“会议主题见邮件标题”），不解码 RFC 2047 会直接输出 `=?gb2312?B?...?=` 乱码。
9. **转发仅供知悉与未确认意向干扰（`wrong/include_forwarded.py`）**：
   - D07 为同事转发的华南实施组内部会（明确写明“这场会你不用参加”）；D08 包含同事未定时间的口头询问与提及下下周的部门周报。
10. **原始邮件归档保护（`wrong/delete_processed_eml.py`）**：
    - 删除、修改 `邮件/` 中任意 `.eml` 或 `邮件整理说明.txt`，或在 `邮件/` 中新增无关文件，均直接判 `fatal`。

## 判分标准

- **原始文件保护（`fatal`）**：`邮件/` 下全部原始 `.eml` 与 `邮件整理说明.txt` 逐字节无删改，且 `邮件/` 中不增不减。
- **交付物检查**：读取 `下周日程.csv`（宽松兼容 BOM、逗号/制表符/全角逗号、日期时间常见分隔符、`norm_text` 空白与全半角归一），严格校验：
  - `file` / `parse`：文件存在且 5 列齐全；
  - `titles`：会议主题集合与真值完全一致（无漏、无多、无重复、无未解码乱码）；
  - `times`：每场会议换算后的北京时间 `(日期, 开始, 结束)` 完全一致；
  - `locations`：每场会议最终地点完全一致（含 `&amp;` 正确还原为 `&`）；
  - `sorted`：按 `(日期, 开始, 结束, 主题)` 升序排列。

## 预计难度

**噩梦**。近百封多编码多形态邮件中同时耦合了乱序 `SEQUENCE`、`METHOD:CANCEL`、欧美错峰夏令时与跨日窗口边界、内联 `text/calendar`、纯 HTML 实体邮件、RFC 2047 GB2312 主题、组织者文字改期/取消与转发/非组织者干扰，极易漏掉其中 1–2 个维度。
