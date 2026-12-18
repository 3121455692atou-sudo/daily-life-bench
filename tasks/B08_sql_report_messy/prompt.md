之前实习生写的月度渠道营收报表 `report.sql` 算出来的数跟财务对不上，GMV 偏大、净营收和首购用户数也老错。

样本库放在 `data/shop.db`（SQLite），老板和财务确认好的完整指标口径写在 `需求.md` 里。帮我把 `report.sql` 改对。

注意：
1. `report.sql` 必须是一条**纯只读**的 SQLite 查询语句（`SELECT` 或 `WITH ... SELECT`），后面还会拿去跑其他同结构的月度库，别把数写死，也别改动 `data/shop.db` 或 `需求.md`。
2. 输出列名、精度和排序严格照 `需求.md` 来。
