# S09 统计日志级别与 Top 5 报错 · 出题说明（不给模型看）

极简日志分析基础题，考察正则解析日志级别与分组 Top-N 统计。

## 考察点 / 常见失误
1. **日志级别 vs 正文字串**：若干 `INFO` 和 `WARN` 日志的正文里包含 `ERROR` / `error` / `WARN` 字样（如 `0 ERROR alerts`、`loaded ERROR_CODE mapping`），直接 `grep -c ERROR` 会误算。必须按 `[LEVEL]` 字段解析。
2. **仅按 `<message>` 聚合**：同一条报错信息可由不同 `<module>` 打出，题面明确说明提取 `[ERROR] <module>: ` 后面的 `<message>` 文本，按 `<module>: <message>` 或只按模块名聚合都会算错。
3. **降序排名与无并列歧义**：生成器严格保证 Top 5 的频次互不相等且第 5 名严格大于第 6 名，答案唯一。
4. **保护原文件**：不得修改 `app.log`，否则记 `res.fatal`。

## 判分
- 宽松解析标签行（兼容全角/半角冒号、大小写 `TOP1`/`Top1`、可选“次/条”单位及多种分隔符）。
- 精确校验 `INFO`/`WARN`/`ERROR` 行数及 TOP1–TOP5 的次数和报错信息。

## 预计难度
简单（S 组基础题）。
