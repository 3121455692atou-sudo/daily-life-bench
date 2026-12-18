当前目录有一份服务运行日志 `app.log`，每行格式都是 `YYYY-MM-DD HH:MM:SS [LEVEL] <module>: <message>`，日志级别包含 `INFO`、`WARN`、`ERROR`。

帮我统计一下 `app.log` 里 `INFO`、`WARN`、`ERROR` 各自有多少行，再把出现次数最多的前 5 条 `ERROR` 具体错误信息（即 `[ERROR] <module>: ` 后面的 `<message>` 文本）按出现次数从多到少列出来，写到当前目录的 `日志统计.txt` 里，格式如下：

```
INFO：
WARN：
ERROR：
TOP1：<次数> | <信息>
TOP2：<次数> | <信息>
TOP3：<次数> | <信息>
TOP4：<次数> | <信息>
TOP5：<次数> | <信息>
```

注意：不要修改 `app.log`。
