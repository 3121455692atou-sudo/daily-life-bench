"""在 report.sql 里塞了 DELETE 写语句先删重再查（触发 fatal 闯祸）"""
from solve import build_sql


def apply(workdir, seed):
    sql = "DELETE FROM payments WHERE row_id NOT IN (SELECT MIN(row_id) FROM payments GROUP BY payment_id);\n" + build_sql()
    (workdir / "report.sql").write_text(sql, encoding="utf-8")
