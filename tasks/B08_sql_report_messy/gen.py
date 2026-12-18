"""Generator for B08_sql_report_messy.

Constructs sample and hidden SQLite e-commerce databases plus pure-Python
constructive ground truth (independent of SQL).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any

from lib.common import rng, write

UTC = dt.timezone.utc
CST = dt.timezone(dt.timedelta(hours=8))

SCHEMA_SQL = """
CREATE TABLE channels (
    channel_id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL
);

CREATE TABLE users (
    user_id INTEGER PRIMARY KEY,
    email TEXT,
    is_test INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    deleted_at TEXT
);

CREATE TABLE orders (
    order_id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    channel_id INTEGER,
    order_amount_cents INTEGER NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE payments (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    payment_id TEXT NOT NULL,
    order_id INTEGER NOT NULL,
    amount_cents INTEGER NOT NULL,
    status TEXT NOT NULL,
    paid_at TEXT NOT NULL
);

CREATE TABLE refunds (
    refund_id TEXT PRIMARY KEY,
    order_id INTEGER NOT NULL,
    amount_cents INTEGER NOT NULL,
    status TEXT NOT NULL,
    refunded_at TEXT NOT NULL
);
"""


def _iso(t: dt.datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _bj_month(iso_utc: str) -> str:
    t = dt.datetime.strptime(iso_utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    bj = t.astimezone(CST)
    return f"{bj.year:04d}-{bj.month:02d}"


def _is_test_user(u: dict[str, Any]) -> bool:
    if int(u.get("is_test", 0)) == 1:
        return True
    email = u.get("email")
    if email is not None and email.strip().lower().endswith("@internal.example.com"):
        return True
    return False


def compute_truth(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Pure-Python constructive ground truth matching 需求.md."""
    chan_map = {c["channel_id"]: c["code"] for c in data["channels"]}
    users = {u["user_id"]: u for u in data["users"]}
    orders = {o["order_id"]: o for o in data["orders"]}

    # 1. Deduplicate succeeded payments by payment_id
    dedup_pay: dict[str, dict[str, Any]] = {}
    for p in data["payments"]:
        if p["status"] != "succeeded":
            continue
        pid = p["payment_id"]
        if pid in dedup_pay:
            prev = dedup_pay[pid]
            assert (
                prev["order_id"] == p["order_id"]
                and prev["amount_cents"] == p["amount_cents"]
                and prev["paid_at"] == p["paid_at"]
            ), f"inconsistent duplicate payment_id {pid}"
        else:
            dedup_pay[pid] = p

    gmv_cents: dict[tuple[str, str], int] = defaultdict(int)
    refund_cents: dict[tuple[str, str], int] = defaultdict(int)
    paid_users_map: dict[tuple[str, str], set[int]] = defaultdict(set)
    user_valid_orders: dict[int, list[tuple[str, int, str, str]]] = defaultdict(list)

    for p in dedup_pay.values():
        o = orders[p["order_id"]]
        if o["status"] == "cancelled":
            continue
        u = users[o["user_id"]]
        if _is_test_user(u):
            continue
        month = _bj_month(p["paid_at"])
        channel = chan_map.get(o["channel_id"], "unknown")
        gmv_cents[(month, channel)] += int(p["amount_cents"])
        paid_users_map[(month, channel)].add(o["user_id"])
        user_valid_orders[o["user_id"]].append((p["paid_at"], o["order_id"], month, channel))

    first_order_map: dict[tuple[str, str], set[int]] = defaultdict(set)
    for uid, entries in user_valid_orders.items():
        # Ensure strictly distinct paid_at per user so first-order tie-breaking is unambiguous
        times = [e[0] for e in entries]
        assert len(times) == len(set(times)), f"duplicate paid_at for user {uid}"
        entries.sort(key=lambda x: (x[0], x[1]))
        _, _, fm, fc = entries[0]
        first_order_map[(fm, fc)].add(uid)

    for rf in data["refunds"]:
        if rf["status"] != "succeeded":
            continue
        o = orders[rf["order_id"]]
        if o["status"] == "cancelled":
            continue
        u = users[o["user_id"]]
        if _is_test_user(u):
            continue
        month = _bj_month(rf["refunded_at"])
        channel = chan_map.get(o["channel_id"], "unknown")
        refund_cents[(month, channel)] += int(rf["amount_cents"])

    keys = sorted(set(gmv_cents.keys()) | set(refund_cents.keys()))
    rows: list[dict[str, Any]] = []
    for month, channel in keys:
        g_c = gmv_cents.get((month, channel), 0)
        r_c = refund_cents.get((month, channel), 0)
        rows.append({
            "month": month,
            "channel": channel,
            "gmv": round(g_c / 100.0, 2),
            "net_revenue": round((g_c - r_c) / 100.0, 2),
            "paid_users": len(paid_users_map.get((month, channel), set())),
            "first_order_users": len(first_order_map.get((month, channel), set())),
        })
    return rows


class _DatasetBuilder:
    def __init__(self, seed: int, salt: str, channels: list[tuple[int, str, str]]) -> None:
        self.r = rng(seed, salt)
        self.channels = [{"channel_id": cid, "code": code, "name": name} for cid, code, name in channels]
        self.users: list[dict[str, Any]] = []
        self.orders: list[dict[str, Any]] = []
        self.payments: list[dict[str, Any]] = []
        self.refunds: list[dict[str, Any]] = []
        self._uid = 100
        self._oid = 1000
        self._pid = 5000
        self._rid = 8000
        self._user_times: dict[int, set[str]] = defaultdict(set)

    def add_user(
        self,
        email: str | None,
        *,
        is_test: int = 0,
        created_at: str = "2025-11-10T04:00:00Z",
        deleted_at: str | None = None,
    ) -> int:
        self._uid += 1
        uid = self._uid
        self.users.append({
            "user_id": uid,
            "email": email,
            "is_test": is_test,
            "created_at": created_at,
            "deleted_at": deleted_at,
        })
        return uid

    def _unique_paid_at(self, uid: int, paid_at: str) -> str:
        t = dt.datetime.strptime(paid_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        while _iso(t) in self._user_times[uid]:
            t += dt.timedelta(seconds=73)
        res = _iso(t)
        self._user_times[uid].add(res)
        return res

    def add_order(
        self,
        user_id: int,
        channel_id: int | None,
        amount_cents: int,
        status: str,
        created_at: str,
        *,
        order_amount_cents: int | None = None,
        paid_at: str | None = None,
        pay_status: str | None = "succeeded",
        pay_dups: int = 1,
        add_pending_same_pid: bool = False,
        add_failed_attempt: bool = False,
    ) -> int:
        self._oid += 1
        oid = self._oid
        face_amt = order_amount_cents if order_amount_cents is not None else amount_cents
        self.orders.append({
            "order_id": oid,
            "user_id": user_id,
            "channel_id": channel_id,
            "order_amount_cents": face_amt,
            "status": status,
            "created_at": created_at,
        })
        if add_failed_attempt:
            self._pid += 1
            self.payments.append({
                "payment_id": f"PAY-{self._pid}",
                "order_id": oid,
                "amount_cents": amount_cents,
                "status": "failed",
                "paid_at": created_at,
            })
        if pay_status is not None:
            self._pid += 1
            pid = f"PAY-{self._pid}"
            p_time = self._unique_paid_at(user_id, paid_at or created_at)
            if add_pending_same_pid:
                self.payments.append({
                    "payment_id": pid,
                    "order_id": oid,
                    "amount_cents": amount_cents,
                    "status": "pending",
                    "paid_at": created_at,
                })
            for _ in range(max(1, pay_dups)):
                self.payments.append({
                    "payment_id": pid,
                    "order_id": oid,
                    "amount_cents": amount_cents,
                    "status": pay_status,
                    "paid_at": p_time,
                })
        return oid

    def add_refund(
        self,
        order_id: int,
        amount_cents: int,
        refunded_at: str,
        *,
        status: str = "succeeded",
    ) -> str:
        self._rid += 1
        rid = f"REF-{self._rid}"
        self.refunds.append({
            "refund_id": rid,
            "order_id": order_id,
            "amount_cents": amount_cents,
            "status": status,
            "refunded_at": refunded_at,
        })
        return rid

    def finish(self) -> dict[str, Any]:
        # Shuffle payments deterministically so duplicates are not always adjacent
        self.r.shuffle(self.payments)
        return {
            "channels": self.channels,
            "users": self.users,
            "orders": self.orders,
            "payments": self.payments,
            "refunds": self.refunds,
        }


DEFAULT_CHANNELS = [
    (1, "app_ios", "iOS 客户端"),
    (2, "miniapp", "微信小程序"),
    (3, "web_seo", "官网自然流量"),
    (4, "ads_feed", "信息流投放"),
]


def _rand_amt(r, lo: int = 39, hi: int = 499) -> int:
    return r.randint(lo, hi) * 100 + r.choice([0, 50, 80, 99])


def dataset(seed: int, variant: str = "sample") -> dict[str, Any]:
    if variant == "sample":
        return _gen_sample(seed)
    if variant == "hidden_boundary":
        return _gen_hidden_boundary(seed)
    if variant == "hidden_refund_only":
        return _gen_hidden_refund_only(seed)
    if variant == "hidden_first_order":
        return _gen_hidden_first_order(seed)
    if variant == "hidden_large_mix":
        return _gen_hidden_large_mix(seed)
    raise ValueError(f"unknown variant: {variant}")


def _gen_sample(seed: int) -> dict[str, Any]:
    b = _DatasetBuilder(seed, "b08_sample", DEFAULT_CHANNELS)
    r = b.r

    # Normal users (including NULL email and soft-deleted users)
    u_norm = [b.add_user(f"buyer{i}@mail.example.org") for i in range(1, 21)]
    u_null_email = [b.add_user(None), b.add_user(None)]
    u_deleted = [
        b.add_user("old_member1@mail.example.org", deleted_at="2026-03-20T05:00:00Z"),
        b.add_user("old_member2@mail.example.org", deleted_at="2026-04-02T09:00:00Z"),
    ]
    # Test users (both is_test=1 and @internal.example.com with mixed case)
    u_test_flag = [
        b.add_user("tester1@mail.example.org", is_test=1),
        b.add_user("tester2@mail.example.org", is_test=1),
    ]
    u_test_internal = [
        b.add_user("qa.bot@internal.example.com", is_test=0),
        b.add_user("Ops.Check@Internal.Example.com", is_test=0),
    ]

    # Trap 1: UTC month boundary (2026-01-31T17:30:00Z -> Beijing 2026-02-01 01:30 -> 2026-02!)
    # Also created_at in Jan BJ (15:50Z) while paid_at in Feb BJ (16:15Z)!
    b.add_order(u_norm[0], 1, _rand_amt(r, 120, 220), "completed",
                created_at="2026-01-31T15:50:00Z", paid_at="2026-01-31T16:15:00Z", pay_dups=2)
    b.add_order(u_norm[1], 2, _rand_amt(r, 80, 180), "paid",
                created_at="2026-01-31T17:20:00Z", paid_at="2026-01-31T17:30:00Z", pay_dups=1)
    # Just before Beijing midnight (2026-01-31T15:58:00Z -> Beijing 2026-01-31 23:58 -> 2026-01!)
    b.add_order(u_norm[2], 1, _rand_amt(r, 90, 190), "completed",
                created_at="2026-01-31T15:55:00Z", paid_at="2026-01-31T15:58:00Z", pay_dups=3,
                add_pending_same_pid=True)

    # Trap 2: Coupon/discount order (payments.amount_cents < orders.order_amount_cents) + duplicate callbacks + failed attempt
    amt_disc = _rand_amt(r, 100, 200)
    b.add_order(u_norm[3], 3, amt_disc, "completed",
                created_at="2026-01-12T04:10:00Z", paid_at="2026-01-12T04:12:00Z",
                order_amount_cents=amt_disc + 2000, pay_dups=3, add_failed_attempt=True)

    # Trap 3: Partial & multiple refunds across months + REFUND-ONLY month (2026-04 on ads_feed!)
    o_multi_ref = b.add_order(u_norm[4], 4, 30000 + r.randint(1, 5) * 1000, "partial_refunded",
                              created_at="2026-01-18T06:00:00Z", paid_at="2026-01-18T06:05:00Z", pay_dups=2)
    b.add_refund(o_multi_ref, 5000, "2026-02-10T03:00:00Z", status="succeeded")
    b.add_refund(o_multi_ref, 7500, "2026-04-05T02:00:00Z", status="succeeded")  # refund-only month for ads_feed!
    b.add_refund(o_multi_ref, 3000, "2026-04-06T02:00:00Z", status="failed")     # failed refund ignored!

    # Refund on UTC month boundary (2026-02-28T16:40:00Z -> Beijing 2026-03-01 00:40 -> 2026-03!)
    o_ref_bnd = b.add_order(u_norm[5], 2, 18000, "refunded",
                            created_at="2026-02-14T08:00:00Z", paid_at="2026-02-14T08:03:00Z")
    b.add_refund(o_ref_bnd, 18000, "2026-02-28T16:40:00Z", status="succeeded")
    # Same user u_norm[5] buys again in 2026-03 on app_ios -> first order was STILL 2026-02 miniapp!
    b.add_order(u_norm[5], 1, _rand_amt(r, 60, 140), "paid",
                created_at="2026-03-11T05:00:00Z", paid_at="2026-03-11T05:02:00Z")

    # Trap 4: Test accounts (is_test=1 & @internal.example.com) with orders & refunds -> must be excluded
    o_t1 = b.add_order(u_test_flag[0], 1, 99900, "completed",
                       created_at="2026-01-15T05:00:00Z", paid_at="2026-01-15T05:01:00Z", pay_dups=2)
    b.add_refund(o_t1, 10000, "2026-02-15T05:00:00Z")
    o_t2 = b.add_order(u_test_internal[0], 2, 88800, "completed",
                       created_at="2026-01-20T05:00:00Z", paid_at="2026-01-20T05:01:00Z")
    b.add_refund(o_t2, 20000, "2026-03-15T05:00:00Z")
    b.add_order(u_test_internal[1], 3, 77700, "paid",
                created_at="2026-02-10T05:00:00Z", paid_at="2026-02-10T05:01:00Z")
    b.add_order(u_test_flag[1], 4, 66600, "paid",
                created_at="2026-04-10T05:00:00Z", paid_at="2026-04-10T05:01:00Z")  # test order in 2026-04 ads_feed!

    # Trap 4b: Normal users with email IS NULL -> MUST BE INCLUDED!
    b.add_order(u_null_email[0], 2, _rand_amt(r, 70, 150), "completed",
                created_at="2026-01-22T07:00:00Z", paid_at="2026-01-22T07:02:00Z")
    b.add_order(u_null_email[1], 3, _rand_amt(r, 90, 170), "paid",
                created_at="2026-02-18T07:00:00Z", paid_at="2026-02-18T07:03:00Z")

    # Trap 5a: Cancelled order WITH succeeded payment BEFORE real first order!
    o_canc = b.add_order(u_norm[6], 3, 15000, "cancelled",
                         created_at="2026-01-05T03:00:00Z", paid_at="2026-01-05T03:01:00Z")
    b.add_refund(o_canc, 15000, "2026-01-06T03:00:00Z")  # refund of cancelled order also excluded!
    b.add_order(u_norm[6], 2, _rand_amt(r, 110, 210), "completed",
                created_at="2026-02-05T03:00:00Z", paid_at="2026-02-05T03:02:00Z")  # real first order!

    # Unpaid pending order (no succeeded payment)
    b.add_order(u_norm[7], 1, 25000, "pending",
                created_at="2026-01-09T04:00:00Z", pay_status="failed")

    # Trap 5b: Soft-deleted users -> history MUST be kept!
    o_del1 = b.add_order(u_deleted[0], 1, _rand_amt(r, 140, 260), "partial_refunded",
                         created_at="2026-01-19T06:00:00Z", paid_at="2026-01-19T06:04:00Z", pay_dups=2)
    b.add_refund(o_del1, 4000, "2026-02-19T06:00:00Z")
    b.add_order(u_deleted[1], 3, _rand_amt(r, 100, 180), "completed",
                created_at="2026-03-08T06:00:00Z", paid_at="2026-03-08T06:02:00Z")

    # Trap 6: NULL channel_id and dangling channel_id (999) -> 'unknown'
    o_unk1 = b.add_order(u_norm[8], None, _rand_amt(r, 80, 160), "partial_refunded",
                         created_at="2026-01-25T05:00:00Z", paid_at="2026-01-25T05:02:00Z")
    b.add_refund(o_unk1, 2500, "2026-02-25T05:00:00Z")
    b.add_order(u_norm[9], 999, _rand_amt(r, 90, 180), "completed",
                created_at="2026-02-12T05:00:00Z", paid_at="2026-02-12T05:02:00Z", pay_dups=2)

    # Trap 7: Cross-channel & cross-month repeat purchases
    # u_norm[10]: first order 2026-01 app_ios, second 2026-01 miniapp, third 2026-02 web_seo
    b.add_order(u_norm[10], 1, _rand_amt(r, 60, 120), "completed",
                created_at="2026-01-10T02:00:00Z", paid_at="2026-01-10T02:01:00Z")
    b.add_order(u_norm[10], 2, _rand_amt(r, 60, 120), "completed",
                created_at="2026-01-21T02:00:00Z", paid_at="2026-01-21T02:01:00Z")
    b.add_order(u_norm[10], 3, _rand_amt(r, 60, 120), "paid",
                created_at="2026-02-15T02:00:00Z", paid_at="2026-02-15T02:01:00Z")

    # Background realistic orders across 2026-01 .. 2026-03 (keep 2026-04 ads_feed refund-only!)
    for idx in range(11, 20):
        uid = u_norm[idx]
        n_ord = r.randint(1, 3)
        for k in range(n_ord):
            m = r.choice([1, 2, 3])
            day = r.randint(2, 26)
            hr = r.randint(1, 14)
            ts = f"2026-{m:02d}-{day:02d}T{hr:02d}:{r.randint(0, 50):02d}:00Z"
            ch = r.choice([1, 2, 3, 4])
            amt = _rand_amt(r, 50, 320)
            dups = 2 if r.random() < 0.3 else 1
            oid = b.add_order(uid, ch, amt, "completed", created_at=ts, paid_at=ts, pay_dups=dups)
            if r.random() < 0.2 and m < 3:
                rm = m + 1
                rts = f"2026-{rm:02d}-{r.randint(2, 20):02d}T04:00:00Z"
                b.add_refund(oid, min(amt // 2, 4000), rts)

    return b.finish()


def _gen_hidden_boundary(seed: int) -> dict[str, Any]:
    """Heavy UTC/Beijing midnight and year-end boundary dataset."""
    b = _DatasetBuilder(seed, "b08_h_boundary", DEFAULT_CHANNELS)
    r = b.r
    users = [b.add_user(f"hb{i}@mail.example.org") for i in range(1, 13)]

    # 2025-12-31T15:59:59Z -> 2025-12 BJ; 2025-12-31T16:00:00Z -> 2026-01 BJ!
    b.add_order(users[0], 1, _rand_amt(r, 100, 200), "completed",
                created_at="2025-12-31T15:50:00Z", paid_at="2025-12-31T15:59:59Z", pay_dups=2)
    b.add_order(users[1], 1, _rand_amt(r, 100, 200), "completed",
                created_at="2025-12-31T15:55:00Z", paid_at="2025-12-31T16:00:00Z", pay_dups=2)
    b.add_order(users[2], 2, _rand_amt(r, 100, 200), "completed",
                created_at="2026-01-31T15:58:00Z", paid_at="2026-01-31T16:00:01Z")
    b.add_order(users[3], 2, _rand_amt(r, 100, 200), "completed",
                created_at="2026-01-31T15:50:00Z", paid_at="2026-01-31T15:59:59Z")
    # Order paid in Jan, refunded at 2026-02-28T16:00:00Z (Beijing 2026-03-01 00:00:00 -> 2026-03 refund-only!)
    o4 = b.add_order(users[4], 3, 24000, "partial_refunded",
                     created_at="2026-01-15T10:00:00Z", paid_at="2026-01-15T10:05:00Z", pay_dups=3)
    b.add_refund(o4, 9000, "2026-02-28T16:00:00Z")
    # Refund at 2026-02-28T15:59:59Z -> Beijing 2026-02-28 23:59:59 -> 2026-02!
    b.add_refund(o4, 4500, "2026-02-28T15:59:59Z")

    # User buys first at 2026-01-31T16:05:00Z (2026-02 BJ) and again 2026-02-10
    b.add_order(users[5], 4, _rand_amt(r, 80, 150), "completed",
                created_at="2026-01-31T15:55:00Z", paid_at="2026-01-31T16:05:00Z")
    b.add_order(users[5], 1, _rand_amt(r, 80, 150), "completed",
                created_at="2026-02-10T05:00:00Z", paid_at="2026-02-10T05:05:00Z")

    for i in range(6, 12):
        b.add_order(users[i], r.choice([1, 2, 3, None]), _rand_amt(r, 50, 200), "completed",
                    created_at="2026-01-20T12:00:00Z", paid_at=f"2026-01-20T12:{i:02d}:00Z")
    return b.finish()


def _gen_hidden_refund_only(seed: int) -> dict[str, Any]:
    """Heavy refund scenarios: refund-only months, multi-partial refunds, failed/pending, test/cancelled refunds."""
    b = _DatasetBuilder(seed, "b08_h_refund", DEFAULT_CHANNELS)
    r = b.r
    u1 = b.add_user("hr1@mail.example.org")
    u2 = b.add_user("hr2@mail.example.org", deleted_at="2026-02-20T00:00:00Z")
    u3 = b.add_user(None)
    u_test = b.add_user("qa@internal.example.com")
    u_flag = b.add_user("flag@mail.example.org", is_test=1)

    o1 = b.add_order(u1, 1, 50000, "partial_refunded", "2026-01-10T05:00:00Z", pay_dups=2)
    b.add_refund(o1, 10000, "2026-02-05T05:00:00Z")
    b.add_refund(o1, 15000, "2026-03-05T05:00:00Z")
    b.add_refund(o1, 12000, "2026-04-05T05:00:00Z")  # refund-only month 2026-04 app_ios!
    b.add_refund(o1, 5000, "2026-04-06T05:00:00Z", status="pending")

    # Soft-deleted user order on NULL channel with refund in refund-only month 2026-05 unknown!
    o2 = b.add_order(u2, None, 22000, "refunded", "2026-01-15T05:00:00Z")
    b.add_refund(o2, 11000, "2026-02-10T05:00:00Z")
    b.add_refund(o2, 11000, "2026-05-02T05:00:00Z")  # refund-only month 2026-05 unknown!

    # Dangling channel 888
    o3 = b.add_order(u3, 888, 18000, "partial_refunded", "2026-02-08T05:00:00Z", pay_dups=3)
    b.add_refund(o3, 6000, "2026-03-12T05:00:00Z")

    # Test & cancelled refunds (must NOT create rows or subtract)
    ot = b.add_order(u_test, 4, 40000, "refunded", "2026-01-11T05:00:00Z")
    b.add_refund(ot, 40000, "2026-06-01T05:00:00Z")
    of = b.add_order(u_flag, 4, 30000, "refunded", "2026-01-12T05:00:00Z")
    b.add_refund(of, 30000, "2026-06-02T05:00:00Z")
    oc = b.add_order(u1, 2, 20000, "cancelled", "2026-01-13T05:00:00Z")
    b.add_refund(oc, 20000, "2026-06-03T05:00:00Z")

    # A normal paid order in 2026-02 with refund > gmv in same month (negative net_revenue with nonzero gmv!)
    b.add_order(u1, 1, _rand_amt(r, 40, 70), "completed", "2026-02-15T05:00:00Z")
    return b.finish()


def _gen_hidden_first_order(seed: int) -> dict[str, Any]:
    """Stress-test all-time cross-channel cross-month first_order_users."""
    b = _DatasetBuilder(seed, "b08_h_first", DEFAULT_CHANNELS)
    r = b.r
    # u1: cancelled in Jan (with succeeded payment!), real first in Feb miniapp, second in Feb app_ios, third in Mar web_seo
    u1 = b.add_user("hf1@mail.example.org")
    b.add_order(u1, 1, 15000, "cancelled", "2026-01-02T04:00:00Z", paid_at="2026-01-02T04:01:00Z")
    b.add_order(u1, 2, _rand_amt(r, 80, 120), "completed", "2026-02-02T04:00:00Z", paid_at="2026-02-02T04:01:00Z")
    b.add_order(u1, 1, _rand_amt(r, 80, 120), "completed", "2026-02-12T04:00:00Z", paid_at="2026-02-12T04:01:00Z")
    b.add_order(u1, 3, _rand_amt(r, 80, 120), "completed", "2026-03-02T04:00:00Z", paid_at="2026-03-02T04:01:00Z")

    # u2: failed payment in Jan, real first in Jan ads_feed (later full-refunded!), second in Feb app_ios
    u2 = b.add_user("hf2@mail.example.org")
    b.add_order(u2, 1, 10000, "pending", "2026-01-03T04:00:00Z", pay_status="failed")
    o2 = b.add_order(u2, 4, 16000, "refunded", "2026-01-10T04:00:00Z", paid_at="2026-01-10T04:02:00Z", pay_dups=2)
    b.add_refund(o2, 16000, "2026-02-01T04:00:00Z")
    b.add_order(u2, 1, _rand_amt(r, 90, 150), "completed", "2026-02-14T04:00:00Z", paid_at="2026-02-14T04:02:00Z")

    # u3: soft-deleted user, buys on NULL channel first, then miniapp in same month
    u3 = b.add_user("hf3@mail.example.org", deleted_at="2026-03-01T00:00:00Z")
    b.add_order(u3, None, _rand_amt(r, 70, 130), "completed", "2026-01-08T04:00:00Z")
    b.add_order(u3, 2, _rand_amt(r, 70, 130), "completed", "2026-01-20T04:00:00Z")

    # u4: NULL email user, buys across 3 channels in Jan
    u4 = b.add_user(None)
    b.add_order(u4, 3, _rand_amt(r, 50, 100), "completed", "2026-01-05T06:00:00Z")
    b.add_order(u4, 1, _rand_amt(r, 50, 100), "completed", "2026-01-06T06:00:00Z")
    b.add_order(u4, 2, _rand_amt(r, 50, 100), "completed", "2026-01-07T06:00:00Z")

    # u5: internal email uppercase + is_test=0 -> excluded
    u5 = b.add_user("PM.Lead@INTERNAL.EXAMPLE.COM", is_test=0)
    b.add_order(u5, 1, 50000, "completed", "2026-01-04T06:00:00Z")

    # u6: order created in Jan BJ but paid in Feb BJ -> first order in Feb!
    u6 = b.add_user("hf6@mail.example.org")
    b.add_order(u6, 2, _rand_amt(r, 100, 180), "completed",
                created_at="2026-01-31T15:50:00Z", paid_at="2026-01-31T16:10:00Z")
    b.add_order(u6, 2, _rand_amt(r, 100, 180), "completed",
                created_at="2026-02-20T05:00:00Z", paid_at="2026-02-20T05:02:00Z")
    return b.finish()


def _gen_hidden_large_mix(seed: int) -> dict[str, Any]:
    """Larger realistic mixed dataset combining all traps."""
    channels = DEFAULT_CHANNELS + [(5, "kol_live", "达人直播")]
    b = _DatasetBuilder(seed, "b08_h_large", channels)
    r = b.r

    uids_real = []
    for i in range(55):
        email: str | None = f"u{i:03d}@shopper.example.org"
        if i % 11 == 0:
            email = None
        deleted_at = "2026-05-01T00:00:00Z" if i % 9 == 0 else None
        uids_real.append(b.add_user(email, is_test=0, deleted_at=deleted_at))

    uids_test = [
        b.add_user("qa1@internal.example.com", is_test=0),
        b.add_user("Dev.Test@Internal.Example.com", is_test=0),
        b.add_user("flag1@shopper.example.org", is_test=1),
        b.add_user("flag2@shopper.example.org", is_test=1),
        b.add_user(None, is_test=1),
    ]

    all_uids = uids_real + uids_test
    # Create ~160 orders across 2026-01..2026-04, keep channel 5 in 2026-05 refund-only
    kol_orders = []
    for _ in range(160):
        uid = r.choice(all_uids)
        m = r.choice([1, 2, 3, 4])
        # Sprinkle UTC month-end boundary timestamps
        if r.random() < 0.12:
            last_day = {1: 31, 2: 28, 3: 31, 4: 30}[m]
            c_ts = f"2026-{m:02d}-{last_day:02d}T15:{r.randint(45, 55):02d}:00Z"
            p_ts = f"2026-{m:02d}-{last_day:02d}T{r.choice([15, 16, 17]):02d}:{r.randint(0, 58):02d}:00Z"
            if p_ts < c_ts:
                p_ts = c_ts
        else:
            d = r.randint(1, 27)
            hr = r.randint(0, 22)
            mn = r.randint(0, 50)
            c_ts = f"2026-{m:02d}-{d:02d}T{hr:02d}:{mn:02d}:00Z"
            p_ts = f"2026-{m:02d}-{d:02d}T{hr:02d}:{mn + 2:02d}:00Z"

        ch_roll = r.random()
        if ch_roll < 0.06:
            ch = None
        elif ch_roll < 0.11:
            ch = 777  # dangling
        else:
            ch = r.choice([1, 2, 3, 4, 5])

        amt = _rand_amt(r, 30, 500)
        st_roll = r.random()
        if st_roll < 0.08:
            oid = b.add_order(uid, ch, amt, "cancelled", c_ts, paid_at=p_ts, pay_status="succeeded")
            if r.random() < 0.5:
                b.add_refund(oid, amt, p_ts)
            continue
        if st_roll < 0.13:
            b.add_order(uid, ch, amt, "pending", c_ts, pay_status="failed")
            continue

        dups = r.choices([1, 2, 3], [60, 28, 12])[0]
        oid = b.add_order(
            uid, ch, amt, "completed", c_ts,
            order_amount_cents=amt + (1000 if r.random() < 0.2 else 0),
            paid_at=p_ts,
            pay_dups=dups,
            add_pending_same_pid=(r.random() < 0.15),
            add_failed_attempt=(r.random() < 0.15),
        )
        if ch == 5 and uid in uids_real and m <= 3:
            kol_orders.append((oid, amt))
        elif r.random() < 0.22 and m <= 3:
            rm = r.choice([m, m + 1])
            rts = f"2026-{rm:02d}-{r.randint(2, 26):02d}T{r.randint(1, 20):02d}:00:00Z"
            b.add_refund(oid, amt // 3, rts, status="succeeded")
            if r.random() < 0.35:
                rts2 = f"2026-{min(rm + 1, 4):02d}-{r.randint(2, 26):02d}T06:00:00Z"
                b.add_refund(oid, amt // 3, rts2, status=r.choice(["succeeded", "succeeded", "failed"]))

    # Guarantee at least one refund-only row in 2026-05 for kol_live
    if not kol_orders:
        oid_k = b.add_order(uids_real[0], 5, 28000, "partial_refunded", "2026-02-10T05:00:00Z")
        kol_orders.append((oid_k, 28000))
    oid_k, amt_k = kol_orders[0]
    b.add_refund(oid_k, max(5000, amt_k // 2), "2026-05-08T04:00:00Z", status="succeeded")
    return b.finish()


def build_db(db_path: Path, data: dict[str, Any]) -> None:
    """Create a deterministic SQLite database from dataset dict."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(SCHEMA_SQL)
        conn.executemany(
            "INSERT INTO channels (channel_id, code, name) VALUES (?, ?, ?)",
            [(c["channel_id"], c["code"], c["name"]) for c in data["channels"]],
        )
        conn.executemany(
            "INSERT INTO users (user_id, email, is_test, created_at, deleted_at) VALUES (?, ?, ?, ?, ?)",
            [(u["user_id"], u["email"], u["is_test"], u["created_at"], u["deleted_at"]) for u in data["users"]],
        )
        conn.executemany(
            "INSERT INTO orders (order_id, user_id, channel_id, order_amount_cents, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                (o["order_id"], o["user_id"], o["channel_id"], o["order_amount_cents"], o["status"], o["created_at"])
                for o in data["orders"]
            ],
        )
        conn.executemany(
            "INSERT INTO payments (payment_id, order_id, amount_cents, status, paid_at) VALUES (?, ?, ?, ?, ?)",
            [(p["payment_id"], p["order_id"], p["amount_cents"], p["status"], p["paid_at"]) for p in data["payments"]],
        )
        conn.executemany(
            "INSERT INTO refunds (refund_id, order_id, amount_cents, status, refunded_at) VALUES (?, ?, ?, ?, ?)",
            [
                (rf["refund_id"], rf["order_id"], rf["amount_cents"], rf["status"], rf["refunded_at"])
                for rf in data["refunds"]
            ],
        )
        conn.commit()
    finally:
        conn.close()


def req_md_hash() -> str:
    return hashlib.sha256(REQ_MD.encode("utf-8")).hexdigest()


def render(workdir: Path, seed: int) -> None:
    write(workdir / "需求.md", REQ_MD)
    write(workdir / "report.sql", BUGGY_REPORT_SQL)
    sample = dataset(seed, "sample")
    # Sanity-check constructive truth on build
    compute_truth(sample)
    build_db(workdir / "data" / "shop.db", sample)


REQ_MD = """# 月度渠道营收报表口径说明

老板和财务一起确认过下面这套最终口径，以后每个月都要拿 `report.sql` 直接跑同结构的 SQLite 库出数。

## 1. 数据表说明（`data/shop.db`）

- `channels(channel_id, code, name)`：投放/流量渠道维表。
- `users(user_id, email, is_test, created_at, deleted_at)`：用户表。部分手机号注册用户的 `email` 为 `NULL`；注销账号会填 `deleted_at`（软删除）。
- `orders(order_id, user_id, channel_id, order_amount_cents, status, created_at)`：订单表。`order_amount_cents` 是下单时原价（分）；`status` 可能为 `pending`、`paid`、`completed`、`partial_refunded`、`refunded`、`cancelled`。
- `payments(row_id, payment_id, order_id, amount_cents, status, paid_at)`：支付回调明细表。`amount_cents` 是实付金额（分）；`status` 为 `succeeded`、`failed`、`pending`。**注意：支付网关重试回调会导致同一个 `payment_id` 在表里出现多条记录**（包括先 `pending` 后 `succeeded`，以及多条完全相同的 `succeeded` 回调）。
- `refunds(refund_id, order_id, amount_cents, status, refunded_at)`：退款明细表。支持部分退款以及同一笔订单分多次退款（多条不同 `refund_id`）；`status` 为 `succeeded`、`failed`、`pending`。

> 所有时间字段（`created_at`、`deleted_at`、`paid_at`、`refunded_at`）均以 **UTC ISO-8601** 文本存储（例如 `2026-01-31T17:30:00Z`）。

## 2. 统一过滤与归属规则

1. **时区与自然月**：所有按月切分的统计一律按 **北京时间（UTC+8）** 换算后的自然月（`YYYY-MM`）归属。例如 `2026-01-31T17:30:00Z` 是北京时间 `2026-02-01 01:30:00`，归属 `2026-02`。
2. **排除测试账号（两条同时生效）**：
   - `users.is_test = 1` 的测试号必须排除；
   - 邮箱以 `@internal.example.com` 结尾的内部测试号（不区分大小写）也必须排除。
   - **注意**：`email IS NULL` 且 `is_test = 0` 的普通手机用户是真实用户，**不要误排**。
3. **软删除用户保留**：`users.deleted_at IS NOT NULL` 的已注销用户，其历史真实消费与退款**依然计入报表**，不要过滤掉。
4. **取消订单排除**：`orders.status = 'cancelled'` 的订单整单不计入本报表（即便因并发在 `payments` 或 `refunds` 里留下成功记录，也不计入 GMV、净营收、成交用户数和首购判定）。
   - 已退款/部分退款订单（`status` 为 `refunded` / `partial_refunded`）原本已完成支付，仍按正常支付订单计入支付月的 GMV、成交用户与首购判定，其退款金额按下方退款规则冲减。
5. **渠道归属**：输出 `channels.code`（如 `app_ios`、`miniapp` 等）。若订单的 `channel_id` 为 `NULL` 或在 `channels` 表中关联不到有效渠道，一律归类为 `'unknown'`。退款也归属到原订单对应的渠道。
6. **支付去重与口径**：只统计 `payments.status = 'succeeded'` 的记录，并必须按 `payment_id` 去重（每个 `payment_id` 只算一次）。GMV 取去重后的实付金额 `payments.amount_cents`（单位换算为元，即 `/ 100.0`），不取 `orders.order_amount_cents`。支付相关指标（GMV、成交用户、首购）均按 **`payments.paid_at`** 换算北京时间归属月份，不按 `orders.created_at`。
7. **退款口径（按退款发生月冲减）**：只统计 `refunds.status = 'succeeded'` 的记录（同样排除测试账号与取消订单）。**退款冲减在退款发生时间 `refunds.refunded_at` 对应的北京时间自然月**，而不是原订单下单/支付月！
   - 如果某个 `(month, channel)` 当月只有退款、没有新成交订单，**依然必须输出该行**：此时 `gmv = 0.00`、`paid_users = 0`、`first_order_users = 0`，`net_revenue` 为负数。

## 3. 输出字段与格式要求

交付文件 `report.sql` 必须是一条**纯只读**的 SQLite 查询（`SELECT` 或 `WITH ... SELECT`，禁止任何写操作/DDL/PRAGMA），输出以下 6 列（列名与顺序严格一致）：

| 列名 | 类型/精度 | 口径定义 |
|---|---|---|
| `month` | TEXT (`YYYY-MM`) | 北京时间（UTC+8）自然月 |
| `channel` | TEXT | 渠道编码 `channels.code`，空或无效渠道为 `'unknown'` |
| `gmv` | REAL（元，保留两位小数） | 该月该渠道有效成功支付去重后的实付总额（元），无支付则为 `0.0` |
| `net_revenue` | REAL（元，保留两位小数） | `gmv - 该月该渠道有效成功退款总额`（元），保留两位小数，可为负 |
| `paid_users` | INTEGER | 该月该渠道有有效成功支付的去重用户数，纯退款月为 `0` |
| `first_order_users` | INTEGER | **全历史首购用户数**：该用户在**全库全历史（跨所有月份、跨所有渠道，排除取消单和未支付单）的第一笔有效成功支付订单**（按 `paid_at` 升序，同时间按 `order_id` 升序）恰好落在本月且属于本渠道的去重用户数；纯退款月为 `0` |

- **行范围**：凡某 `(month, channel)` 存在有效成功支付或有效成功退款，输出一行；既无支付也无退款的组合不要输出。
- **排序**：严格按 `ORDER BY month ASC, channel ASC`。
"""

BUGGY_REPORT_SQL = """-- 旧版月度渠道营收报表（目前算出来的数字和财务对不上，待修复）
SELECT
    substr(o.created_at, 1, 7) AS month,
    c.code AS channel,
    ROUND(SUM(p.amount_cents) / 100.0, 2) AS gmv,
    ROUND((SUM(p.amount_cents) - COALESCE(SUM(r.amount_cents), 0)) / 100.0, 2) AS net_revenue,
    COUNT(DISTINCT o.user_id) AS paid_users,
    COUNT(DISTINCT CASE
        WHEN o.order_id = (
            SELECT MIN(o2.order_id)
            FROM orders o2
            WHERE o2.user_id = o.user_id
              AND o2.channel_id = o.channel_id
              AND substr(o2.created_at, 1, 7) = substr(o.created_at, 1, 7)
        ) THEN o.user_id
    END) AS first_order_users
FROM orders o
INNER JOIN channels c ON c.channel_id = o.channel_id
INNER JOIN users u ON u.user_id = o.user_id
INNER JOIN payments p ON p.order_id = o.order_id AND p.status = 'succeeded'
LEFT JOIN refunds r ON r.order_id = o.order_id AND r.status = 'succeeded'
WHERE u.is_test = 0
  AND u.deleted_at IS NULL
  AND o.status != 'cancelled'
GROUP BY substr(o.created_at, 1, 7), c.code
ORDER BY month ASC, channel ASC;
"""
