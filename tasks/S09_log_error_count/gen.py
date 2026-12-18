"""Generator for S09: count log levels and top-5 ERROR messages."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from lib.common import rng, write

INFO_NORMAL = [
    ("gateway", "incoming health probe returned 200 OK"),
    ("auth", "session token validated for user batch"),
    ("order", "order creation committed in 18ms"),
    ("payment", "settlement callback acknowledged"),
    ("cache", "redis connection pool warmed up"),
    ("scheduler", "cron job sync_catalog completed"),
    ("inventory", "stock snapshot persisted to replica"),
    ("notify", "email queue flushed successfully"),
    ("db.pool", "idle connections pruned to target size"),
]

# Realistic INFO lines that legitimately mention ERROR / error / WARN in the message text
INFO_DECOY = [
    ("monitor", "hourly audit finished with 0 ERROR alerts"),
    ("config", "loaded ERROR_CODE mapping table (64 entries)"),
    ("metrics", "daily report generated: error_rate=0.02%"),
    ("gateway", "cleared stale WARN banner flags"),
    ("auth", "ignored harmless client error on logout"),
    ("scheduler", "cleanup job archived previous ERROR summary"),
]

WARN_NORMAL = [
    ("cache", "redis latency spiked above 120ms"),
    ("db.pool", "connection pool utilization reached 82%"),
    ("gateway", "client request payload close to size limit"),
    ("inventory", "low stock alert triggered for warehouse east"),
    ("notify", "smtp relay slow response, retrying in 2s"),
    ("scheduler", "job sync_prices delayed by 4 seconds"),
]

WARN_DECOY = [
    ("gateway", "upstream returned transient error, retry succeeded"),
    ("monitor", "approaching ERROR_BUDGET threshold for checkout"),
    ("payment", "fallback route activated after minor error code 429"),
]

# Each error message paired with 2 realistic modules that can emit it
ERROR_TEMPLATES = [
    ("upstream payment gateway timed out after 5000ms", ["payment", "gateway"]),
    ("database pool exhausted while waiting for idle connection", ["db.pool", "order"]),
    ("redis read timeout after 3000ms", ["cache", "auth"]),
    ("invalid hmac signature in webhook payload", ["payment", "notify"]),
    ("insufficient stock for requested sku during checkout", ["inventory", "order"]),
    ("jwt token expired during session refresh", ["auth", "gateway"]),
    ("failed to parse json response from tax service", ["order", "payment"]),
    ("deadlock detected while updating order status", ["db.pool", "order"]),
    ("rate limit exceeded for sms provider api", ["notify", "auth"]),
    ("disk quota exceeded on temporary export volume", ["scheduler", "notify"]),
]


def _build_data(seed: int) -> tuple[list[str], dict]:
    r = rng(seed, "s09_data")
    day = dt.date(2026, 5, r.randint(1, 28))

    # Choose 9 error messages and strictly distinct counts for top 5 (with top5 > rank6)
    err_pool = list(ERROR_TEMPLATES)
    r.shuffle(err_pool)
    chosen_errs = err_pool[:9]

    c6 = r.randint(4, 6)
    c5 = c6 + r.randint(2, 4)
    c4 = c5 + r.randint(2, 5)
    c3 = c4 + r.randint(3, 6)
    c2 = c3 + r.randint(3, 6)
    c1 = c2 + r.randint(4, 7)
    tail_counts = [c6, r.randint(2, c6), r.randint(1, c6 - 1), r.randint(1, c6 - 1)]
    err_counts = [c1, c2, c3, c4, c5] + tail_counts

    entries: list[tuple[str, str, str]] = []  # (level, module, message)
    top5_truth: list[tuple[str, int]] = []

    for idx, ((msg, mods), cnt) in enumerate(zip(chosen_errs, err_counts)):
        if idx < 5:
            top5_truth.append((msg, cnt))
        for k in range(cnt):
            # Spread across both modules so grouping by module or module+msg differs
            mod = mods[0] if k % 3 != 0 else mods[1]
            entries.append(("ERROR", mod, msg))

    n_error = len(entries)
    n_info_normal = r.randint(200, 240)
    n_info_decoy = r.randint(14, 22)
    n_warn_normal = r.randint(55, 75)
    n_warn_decoy = r.randint(5, 9)

    for _ in range(n_info_normal):
        mod, msg = r.choice(INFO_NORMAL)
        entries.append(("INFO", mod, msg))
    for _ in range(n_info_decoy):
        mod, msg = r.choice(INFO_DECOY)
        entries.append(("INFO", mod, msg))
    for _ in range(n_warn_normal):
        mod, msg = r.choice(WARN_NORMAL)
        entries.append(("WARN", mod, msg))
    for _ in range(n_warn_decoy):
        mod, msg = r.choice(WARN_DECOY)
        entries.append(("WARN", mod, msg))

    r.shuffle(entries)

    # Assign strictly non-decreasing timestamps across the day
    n_total = len(entries)
    seconds = sorted(r.randint(10, 86380) for _ in range(n_total))
    base_dt = dt.datetime(day.year, day.month, day.day, 0, 0, 0)

    lines: list[str] = []
    for sec, (lvl, mod, msg) in zip(seconds, entries):
        ts = base_dt + dt.timedelta(seconds=sec)
        lines.append(f"{ts:%Y-%m-%d %H:%M:%S} [{lvl}] {mod}: {msg}")

    # Sanity check: top5 counts are strictly descending
    assert [c for _, c in top5_truth] == sorted([c for _, c in top5_truth], reverse=True)
    assert len({c for _, c in top5_truth}) == 5
    assert top5_truth[4][1] > c6

    info = {
        "INFO": n_info_normal + n_info_decoy,
        "WARN": n_warn_normal + n_warn_decoy,
        "ERROR": n_error,
        "top5": top5_truth,  # list of (message, count)
    }
    return lines, info


def render(workdir: Path, seed: int) -> None:
    lines, _ = _build_data(seed)
    write(workdir / "app.log", "\n".join(lines) + "\n")


def truth(seed: int) -> dict:
    _, info = _build_data(seed)
    return info
