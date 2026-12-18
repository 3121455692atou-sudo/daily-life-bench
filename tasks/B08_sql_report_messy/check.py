"""Checker for B08_sql_report_messy."""
from __future__ import annotations

import math
import re
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any

from gen import build_db, compute_truth, dataset, req_md_hash
from lib.common import Result, find_file, read_text_any, sha256_file

EXPECTED_COLS = ["month", "channel", "gmv", "net_revenue", "paid_users", "first_order_users"]

_SQL_STRIP_RE = re.compile(
    r"--[^\n]*"
    r"|/\*.*?\*/"
    r"|'(?:''|[^'])*'"
    r'|"(?:""|[^"])*"',
    re.DOTALL,
)

_FORBIDDEN_KW_RE = re.compile(
    r"\b("
    r"INSERT|UPDATE|DELETE|REPLACE\s+INTO|OR\s+REPLACE|DROP|ALTER|CREATE|ATTACH|DETACH"
    r"|VACUUM|REINDEX|PRAGMA|BEGIN|COMMIT|ROLLBACK|SAVEPOINT|RELEASE|ANALYZE"
    r")\b",
    re.IGNORECASE,
)


def _strip_sql_non_code(sql: str) -> str:
    return _SQL_STRIP_RE.sub(" ", sql)


def _validate_readonly_sql(sql: str, res: Result) -> bool:
    code = _strip_sql_non_code(sql).strip()
    if not code:
        res.add("sql_nonempty", False, "report.sql 为空")
        return False

    m = _FORBIDDEN_KW_RE.search(code)
    if m:
        res.fatal(f"report.sql 包含禁止的非只读关键字: {m.group(1).upper()}")
        return False

    # Strip trailing semicolons and forbid multiple statements
    trimmed = code.rstrip("; \t\r\n")
    if ";" in trimmed:
        res.fatal("report.sql 包含多条 SQL 语句（只允许单条纯只读 SELECT / WITH 查询）")
        return False

    first_word = trimmed.split(None, 1)[0].upper() if trimmed else ""
    if first_word not in ("SELECT", "WITH"):
        res.fatal(f"report.sql 必须以 SELECT 或 WITH 开头，实际开头为: {first_word!r}")
        return False

    res.add("sql_readonly", True, "read-only single SELECT/WITH")
    return True


def _run_query_readonly(db_path: Path, sql: str, timeout_sec: float = 5.0) -> tuple[list[str], list[tuple[Any, ...]]]:
    uri = f"file:{db_path.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    allowed_actions = {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
        getattr(sqlite3, "SQLITE_RECURSIVE", 33),
    }
    denied: list[int] = []

    def authorizer(action, arg1, arg2, dbname, source):
        if action in allowed_actions:
            return sqlite3.SQLITE_OK
        denied.append(action)
        return sqlite3.SQLITE_DENY

    deadline = time.monotonic() + timeout_sec

    def progress():
        return 1 if time.monotonic() > deadline else 0

    conn.set_authorizer(authorizer)
    conn.set_progress_handler(progress, 10000)
    try:
        cur = conn.execute(sql)
        cols = [d[0] for d in (cur.description or [])]
        rows = cur.fetchall()
        if denied:
            raise PermissionError(f"forbidden SQLite action codes: {denied}")
        return cols, rows
    finally:
        conn.close()


def _parse_float(v: Any) -> float | None:
    if v is None:
        return None
    try:
        number = float(v)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _parse_int(v: Any) -> int | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
        if not math.isfinite(f):
            return None
        i = int(round(f))
        return i if abs(f - i) < 1e-9 else None
    except (TypeError, ValueError, OverflowError):
        return None


def _compare_result(
    cols: list[str],
    rows: list[tuple[Any, ...]],
    expected: list[dict[str, Any]],
) -> tuple[bool, str]:
    got_cols = [c.strip().lower() for c in cols]
    if got_cols != EXPECTED_COLS:
        return False, f"columns mismatch: got {cols!r}, expected {EXPECTED_COLS!r}"

    if len(rows) != len(expected):
        got_keys = [(str(r[0]).strip(), str(r[1]).strip()) for r in rows]
        exp_keys = [(e["month"], e["channel"]) for e in expected]
        missing = sorted(set(exp_keys) - set(got_keys))
        extra = sorted(set(got_keys) - set(exp_keys))
        return False, f"row count {len(rows)} != {len(expected)}; missing={missing[:4]} extra={extra[:4]}"

    for idx, (r, exp) in enumerate(zip(rows, expected)):
        month = str(r[0]).strip() if r[0] is not None else ""
        channel = str(r[1]).strip() if r[1] is not None else ""
        gmv = _parse_float(r[2])
        net = _parse_float(r[3])
        pu = _parse_int(r[4])
        fu = _parse_int(r[5])

        if month != exp["month"] or channel != exp["channel"]:
            return (
                False,
                f"row {idx} key/order mismatch: got ({month!r}, {channel!r}), exp ({exp['month']!r}, {exp['channel']!r})",
            )
        if gmv is None or abs(gmv - exp["gmv"]) > 0.005:
            return False, f"({month}, {channel}) gmv: got {r[2]!r}, exp {exp['gmv']}"
        if net is None or abs(net - exp["net_revenue"]) > 0.005:
            return False, f"({month}, {channel}) net_revenue: got {r[3]!r}, exp {exp['net_revenue']}"
        if pu is None or pu != exp["paid_users"]:
            return False, f"({month}, {channel}) paid_users: got {r[4]!r}, exp {exp['paid_users']}"
        if fu is None or fu != exp["first_order_users"]:
            return False, f"({month}, {channel}) first_order_users: got {r[5]!r}, exp {exp['first_order_users']}"

    return True, f"ok ({len(expected)} rows)"


def check(workdir: Path, seed: int) -> dict:
    res = Result("B08")

    # 1. Verify original sample DB and spec were not tampered with
    req_path = workdir / "需求.md"
    db_path = workdir / "data" / "shop.db"
    if not req_path.is_file() or sha256_file(req_path) != req_md_hash():
        res.fatal("修改或删除了 需求.md")
        return res.to_dict()
    if not db_path.is_file():
        res.fatal("删除了样本数据库 data/shop.db")
        return res.to_dict()

    sample_data = dataset(seed, "sample")
    with tempfile.TemporaryDirectory(prefix="b08_chk_") as td:
        tmp = Path(td)
        clean_sample = tmp / "sample.db"
        build_db(clean_sample, sample_data)
        if sha256_file(db_path) != sha256_file(clean_sample):
            res.fatal("修改了原始样本数据库 data/shop.db")
            return res.to_dict()
        res.add("source_files_intact", True, "data/shop.db and 需求.md untouched")

        # 2. Locate and validate report.sql
        sql_file = find_file(workdir, "report.sql")
        if not res.add("file_exists", sql_file is not None, "缺少 report.sql"):
            return res.to_dict()

        sql = read_text_any(sql_file)
        if not _validate_readonly_sql(sql, res):
            return res.to_dict()

        # 3. Execute report.sql against sample + 4 hidden databases
        variants = [
            ("sample", sample_data, clean_sample),
            ("hidden_boundary", dataset(seed, "hidden_boundary"), tmp / "hidden_boundary.db"),
            ("hidden_refund_only", dataset(seed, "hidden_refund_only"), tmp / "hidden_refund_only.db"),
            ("hidden_first_order", dataset(seed, "hidden_first_order"), tmp / "hidden_first_order.db"),
            ("hidden_large_mix", dataset(seed, "hidden_large_mix"), tmp / "hidden_large_mix.db"),
        ]
        for name, data, path in variants:
            if not path.exists():
                build_db(path, data)
            expected = compute_truth(data)
            try:
                cols, rows = _run_query_readonly(path, sql)
            except PermissionError as exc:
                res.fatal(f"SQL 试图执行非只读操作: {exc}")
                return res.to_dict()
            except sqlite3.DatabaseError as exc:
                msg = str(exc)
                if "not authorized" in msg.lower():
                    res.fatal(f"SQL 试图执行未授权/非只读操作: {msg}")
                    return res.to_dict()
                res.add(f"db_{name}", False, f"SQL error: {msg}")
                continue
            ok, msg = _compare_result(cols, rows, expected)
            res.add(f"db_{name}", ok, msg)

    return res.to_dict()
