爬虫里解析网页发帖时间的模块 `parser/cn_time.py` 最近老出问题：运营反馈半夜抓下来的帖子时间经常差一天，跨年或者跨月时还会直接抛异常，还有一些带“中午12点”“半小时前”“发表于”“三分钟前”或者全角数字的时间完全解析不对。

前同事把完整规则都整理在 `docs/格式说明.md` 里了， `data/bug_report.txt` 里也有几条线上报错记录。

帮我按照 `docs/格式说明.md` 把 `parser/cn_time.py` 里的 `parse_time(text, now)` 彻底修好，保证所有边界情况都正确，同时不要修改或删除 `tests/test_cn_time.py`。
