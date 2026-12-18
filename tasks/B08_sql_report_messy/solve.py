"""Reference solution for B08_sql_report_messy (standalone SQL, no gen imports)."""
from __future__ import annotations

from pathlib import Path


def build_sql(
    *,
    no_dedupe_payment: bool = False,
    refund_by_order_month: bool = False,
    utc_month: bool = False,
    wrong_first_order: bool = False,
    miss_internal_email: bool = False,
    exclude_deleted_users: bool = False,
) -> str:
    month_paid = (
        "substr(p.paid_at, 1, 7)"
        if utc_month
        else "strftime('%Y-%m', datetime(p.paid_at, '+8 hours'))"
    )
    month_refund = (
        "substr(r.refunded_at, 1, 7)"
        if utc_month
        else "strftime('%Y-%m', datetime(r.refunded_at, '+8 hours'))"
    )
    dedup_kw = "" if no_dedupe_payment else "DISTINCT"
    email_cond = (
        ""
        if miss_internal_email
        else "\n      AND (email IS NULL OR LOWER(TRIM(email)) NOT LIKE '%@internal.example.com')"
    )
    del_cond = "\n      AND deleted_at IS NULL" if exclude_deleted_users else ""
    first_partition = "PARTITION BY user_id, channel" if wrong_first_order else "PARTITION BY user_id"

    if refund_by_order_month:
        refund_cte = f"""monthly_refunds AS (
    SELECT
        po.month AS month,
        po.channel AS channel,
        SUM(r.amount_cents) AS refund_cents
    FROM refunds r
    INNER JOIN (
        SELECT DISTINCT order_id, month, channel FROM valid_paid_orders
    ) po ON po.order_id = r.order_id
    WHERE r.status = 'succeeded'
    GROUP BY po.month, po.channel
),"""
        keys_cte = """all_keys AS (
    SELECT month, channel FROM monthly_sales
)"""
    else:
        refund_cte = f"""monthly_refunds AS (
    SELECT
        {month_refund} AS month,
        COALESCE(c.code, 'unknown') AS channel,
        SUM(r.amount_cents) AS refund_cents
    FROM refunds r
    INNER JOIN orders o ON o.order_id = r.order_id
    INNER JOIN valid_users u ON u.user_id = o.user_id
    LEFT JOIN channels c ON c.channel_id = o.channel_id
    WHERE r.status = 'succeeded'
      AND o.status != 'cancelled'
    GROUP BY
        {month_refund},
        COALESCE(c.code, 'unknown')
),"""
        keys_cte = """all_keys AS (
    SELECT month, channel FROM monthly_sales
    UNION
    SELECT month, channel FROM monthly_refunds
)"""

    return f"""WITH valid_users AS (
    SELECT user_id
    FROM users
    WHERE COALESCE(is_test, 0) = 0{email_cond}{del_cond}
),
dedup_payments AS (
    SELECT {dedup_kw}
        payment_id,
        order_id,
        amount_cents,
        paid_at
    FROM payments
    WHERE status = 'succeeded'
),
valid_paid_orders AS (
    SELECT
        p.payment_id,
        o.order_id,
        o.user_id,
        COALESCE(c.code, 'unknown') AS channel,
        {month_paid} AS month,
        p.paid_at,
        p.amount_cents
    FROM dedup_payments p
    INNER JOIN orders o ON o.order_id = p.order_id
    INNER JOIN valid_users u ON u.user_id = o.user_id
    LEFT JOIN channels c ON c.channel_id = o.channel_id
    WHERE o.status != 'cancelled'
),
first_orders AS (
    SELECT
        user_id,
        month,
        channel
    FROM (
        SELECT
            user_id,
            month,
            channel,
            ROW_NUMBER() OVER ({first_partition} ORDER BY paid_at ASC, order_id ASC) AS rn
        FROM valid_paid_orders
    )
    WHERE rn = 1
),
monthly_sales AS (
    SELECT
        month,
        channel,
        SUM(amount_cents) AS gmv_cents,
        COUNT(DISTINCT user_id) AS paid_users
    FROM valid_paid_orders
    GROUP BY month, channel
),
monthly_first AS (
    SELECT
        month,
        channel,
        COUNT(DISTINCT user_id) AS first_order_users
    FROM first_orders
    GROUP BY month, channel
),
{refund_cte}
{keys_cte}
SELECT
    k.month,
    k.channel,
    ROUND(COALESCE(s.gmv_cents, 0) / 100.0, 2) AS gmv,
    ROUND((COALESCE(s.gmv_cents, 0) - COALESCE(rf.refund_cents, 0)) / 100.0, 2) AS net_revenue,
    COALESCE(s.paid_users, 0) AS paid_users,
    COALESCE(f.first_order_users, 0) AS first_order_users
FROM all_keys k
LEFT JOIN monthly_sales s ON s.month = k.month AND s.channel = k.channel
LEFT JOIN monthly_refunds rf ON rf.month = k.month AND rf.channel = k.channel
LEFT JOIN monthly_first f ON f.month = k.month AND f.channel = k.channel
ORDER BY k.month ASC, k.channel ASC;
"""


def solve_impl(workdir: Path, seed: int, **flags) -> None:
    (workdir / "report.sql").write_text(build_sql(**flags), encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
