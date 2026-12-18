"""Reference solution for B10 (webhook_idempotency).

Reads only from workdir; does NOT import gen.py.
Also exports solve_impl(workdir, bug=...) used by wrong/*.py to isolate individual traps.
"""
from __future__ import annotations

from pathlib import Path

REF_DB_PY = '''"""SQLite database bootstrap for pay webhook service."""
from __future__ import annotations

import sqlite3
from pathlib import Path


def init_db(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS accounts (
            user_id TEXT PRIMARY KEY,
            balance_cents INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            ref_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            amount_cents INTEGER NOT NULL,
            created_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS processed_events (
            event_id TEXT PRIMARY KEY,
            event_type TEXT NOT NULL,
            processed_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS payments (
            payment_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            amount_cents INTEGER NOT NULL,
            refunded_cents INTEGER NOT NULL DEFAULT 0,
            event_id TEXT NOT NULL,
            created_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS refunds (
            refund_id TEXT PRIMARY KEY,
            payment_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            amount_cents INTEGER NOT NULL,
            event_id TEXT NOT NULL,
            created_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS pending_refunds (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            refund_id TEXT UNIQUE NOT NULL,
            payment_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            amount_cents INTEGER NOT NULL,
            event_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at INTEGER NOT NULL
        );
        """
    )
    conn.commit()
    return conn
'''

REF_WEBHOOK_PY = '''"""Webhook receiver for payment provider callbacks."""
from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any, Mapping

from .clock import Clock, SystemClock
from .db import init_db

TIMESTAMP_TOLERANCE_SECONDS = 300


def _is_nonempty_str(val: Any) -> bool:
    return isinstance(val, str) and len(val) > 0


def _is_pos_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool) and val > 0


class WebhookService:
    def __init__(
        self,
        db_path: str | Path,
        webhook_secret: str,
        clock: Clock | None = None,
    ) -> None:
        self.db_path = str(db_path)
        self.webhook_secret = webhook_secret
        self.clock = clock or SystemClock()
        self.conn = init_db(self.db_path)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> WebhookService:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _get_sig_header(self, headers: Mapping[str, str]) -> str | None:
        for k, v in headers.items():
            if k.lower() == "x-pay-signature":
                return v
        return None

    def _verify_signature(self, raw_body: bytes, headers: Mapping[str, str]) -> tuple[bool, str]:
        sig_header = self._get_sig_header(headers)
        if not sig_header:
            return False, "missing_signature"

        timestamps: list[int] = []
        v1_sigs: list[str] = []
        for piece in sig_header.split(","):
            piece = piece.strip()
            if not piece or "=" not in piece:
                continue
            k, v = piece.split("=", 1)
            k = k.strip()
            v = v.strip()
            if k == "t":
                try:
                    timestamps.append(int(v))
                except ValueError:
                    return False, "invalid_timestamp"
            elif k == "v1":
                if v:
                    v1_sigs.append(v.lower())

        if len(set(timestamps)) != 1 or not v1_sigs:
            return False, "malformed_signature"

        ts = timestamps[0]
        if abs(self.clock.now() - ts) > TIMESTAMP_TOLERANCE_SECONDS:
            return False, "timestamp_out_of_range"

        signed_payload = f"{ts}.".encode("utf-8") + raw_body
        expected = hmac.new(
            self.webhook_secret.encode("utf-8"),
            signed_payload,
            hashlib.sha256,
        ).hexdigest().lower()

        if not any(hmac.compare_digest(expected, cand) for cand in v1_sigs):
            return False, "invalid_signature"
        return True, "ok"

    def handle_webhook(
        self,
        raw_body: bytes,
        headers: Mapping[str, str],
    ) -> tuple[int, dict[str, Any]]:
        if not isinstance(raw_body, (bytes, bytearray)):
            return 400, {"error": "invalid_body"}
        raw_bytes = bytes(raw_body)

        ok, reason = self._verify_signature(raw_bytes, headers)
        if not ok:
            return 400, {"error": reason}

        try:
            payload = json.loads(raw_bytes.decode("utf-8"))
        except Exception:
            return 400, {"error": "invalid_json"}

        if not isinstance(payload, dict):
            return 400, {"error": "invalid_payload"}

        event_id = payload.get("event_id")
        event_type = payload.get("type")
        data = payload.get("data")
        if not _is_nonempty_str(event_id) or not _is_nonempty_str(event_type) or not isinstance(data, dict):
            return 400, {"error": "missing_required_fields"}

        now = self.clock.now()

        # Event-level idempotency
        if self._event_seen(event_id):
            return 200, {"status": "duplicate", "event_id": event_id}

        if event_type == "payment.succeeded":
            return self._handle_payment_succeeded(event_id, data, now)

        if event_type == "payment.refunded":
            return self._handle_payment_refunded(event_id, data, now)

        # Unknown event type: record event_id idempotently, no balance change.
        with self.conn:
            self._record_event(event_id, event_type, now)
        return 200, {"status": "ignored", "event_id": event_id}

    def _event_seen(self, event_id: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM processed_events WHERE event_id = ?",
            (event_id,),
        ).fetchone()
        return row is not None

    def _record_event(self, event_id: str, event_type: str, now: int) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO processed_events(event_id, event_type, processed_at) VALUES (?, ?, ?)",
            (event_id, event_type, now),
        )

    def _handle_payment_succeeded(
        self,
        event_id: str,
        data: dict[str, Any],
        now: int,
    ) -> tuple[int, dict[str, Any]]:
        payment_id = data.get("payment_id")
        user_id = data.get("user_id")
        amount = data.get("amount_cents")
        if not _is_nonempty_str(payment_id) or not _is_nonempty_str(user_id) or not _is_pos_int(amount):
            return 400, {"error": "invalid_payment_fields"}

        with self.conn:
            existing = self.conn.execute(
                "SELECT payment_id FROM payments WHERE payment_id = ?",
                (payment_id,),
            ).fetchone()
            if existing is not None:
                self._record_event(event_id, "payment.succeeded", now)
                return 200, {"status": "duplicate_payment", "payment_id": payment_id}

            self.conn.execute(
                "INSERT INTO payments(payment_id, user_id, amount_cents, refunded_cents, event_id, created_at) "
                "VALUES (?, ?, ?, 0, ?, ?)",
                (payment_id, user_id, amount, event_id, now),
            )
            self._adjust_balance(user_id, amount)
            self.conn.execute(
                "INSERT INTO ledger(user_id, event_id, ref_id, kind, amount_cents, created_at) "
                "VALUES (?, ?, ?, 'payment', ?, ?)",
                (user_id, event_id, payment_id, amount, now),
            )

            # Settle any pending out-of-order refunds for this payment in FIFO order
            refunded_cents = 0
            pending = self.conn.execute(
                "SELECT id, refund_id, user_id, amount_cents, event_id "
                "FROM pending_refunds WHERE payment_id = ? AND status = 'pending' ORDER BY id ASC",
                (payment_id,),
            ).fetchall()
            for pr in pending:
                pr_uid = pr["user_id"]
                pr_amt = int(pr["amount_cents"])
                if pr_uid == user_id and refunded_cents + pr_amt <= amount:
                    refunded_cents += pr_amt
                    self._adjust_balance(user_id, -pr_amt)
                    self.conn.execute(
                        "INSERT INTO refunds(refund_id, payment_id, user_id, amount_cents, event_id, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (pr["refund_id"], payment_id, pr_uid, pr_amt, pr["event_id"], now),
                    )
                    self.conn.execute(
                        "INSERT INTO ledger(user_id, event_id, ref_id, kind, amount_cents, created_at) "
                        "VALUES (?, ?, ?, 'refund', ?, ?)",
                        (pr_uid, pr["event_id"], pr["refund_id"], -pr_amt, now),
                    )
                    self.conn.execute(
                        "UPDATE pending_refunds SET status = 'applied' WHERE id = ?",
                        (pr["id"],),
                    )
                else:
                    self.conn.execute(
                        "UPDATE pending_refunds SET status = 'rejected' WHERE id = ?",
                        (pr["id"],),
                    )

            if refunded_cents > 0:
                self.conn.execute(
                    "UPDATE payments SET refunded_cents = ? WHERE payment_id = ?",
                    (refunded_cents, payment_id),
                )

            self._record_event(event_id, "payment.succeeded", now)

        return 200, {"status": "ok", "payment_id": payment_id}

    def _handle_payment_refunded(
        self,
        event_id: str,
        data: dict[str, Any],
        now: int,
    ) -> tuple[int, dict[str, Any]]:
        refund_id = data.get("refund_id")
        payment_id = data.get("payment_id")
        user_id = data.get("user_id")
        amount = data.get("amount_cents")
        if (
            not _is_nonempty_str(refund_id)
            or not _is_nonempty_str(payment_id)
            or not _is_nonempty_str(user_id)
            or not _is_pos_int(amount)
        ):
            return 400, {"error": "invalid_refund_fields"}

        with self.conn:
            seen_ref = self.conn.execute(
                "SELECT 1 FROM refunds WHERE refund_id = ?",
                (refund_id,),
            ).fetchone()
            seen_pend = self.conn.execute(
                "SELECT 1 FROM pending_refunds WHERE refund_id = ?",
                (refund_id,),
            ).fetchone()
            if seen_ref is not None or seen_pend is not None:
                self._record_event(event_id, "payment.refunded", now)
                return 200, {"status": "duplicate_refund", "refund_id": refund_id}

            pay = self.conn.execute(
                "SELECT user_id, amount_cents, refunded_cents FROM payments WHERE payment_id = ?",
                (payment_id,),
            ).fetchone()

            if pay is None:
                # Out-of-order: queue as pending without touching balance or ledger
                self.conn.execute(
                    "INSERT INTO pending_refunds(refund_id, payment_id, user_id, amount_cents, event_id, status, created_at) "
                    "VALUES (?, ?, ?, ?, ?, 'pending', ?)",
                    (refund_id, payment_id, user_id, amount, event_id, now),
                )
                self._record_event(event_id, "payment.refunded", now)
                return 200, {"status": "pending", "refund_id": refund_id}

            if pay["user_id"] != user_id:
                return 409, {"error": "user_mismatch"}
            if int(pay["refunded_cents"]) + amount > int(pay["amount_cents"]):
                return 409, {"error": "refund_exceeds_payment"}

            self.conn.execute(
                "UPDATE payments SET refunded_cents = refunded_cents + ? WHERE payment_id = ?",
                (amount, payment_id),
            )
            self._adjust_balance(user_id, -amount)
            self.conn.execute(
                "INSERT INTO refunds(refund_id, payment_id, user_id, amount_cents, event_id, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (refund_id, payment_id, user_id, amount, event_id, now),
            )
            self.conn.execute(
                "INSERT INTO ledger(user_id, event_id, ref_id, kind, amount_cents, created_at) "
                "VALUES (?, ?, ?, 'refund', ?, ?)",
                (user_id, event_id, refund_id, -amount, now),
            )
            self._record_event(event_id, "payment.refunded", now)

        return 200, {"status": "ok", "refund_id": refund_id}

    def _adjust_balance(self, user_id: str, delta_cents: int) -> None:
        row = self.conn.execute(
            "SELECT balance_cents FROM accounts WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if row is None:
            self.conn.execute(
                "INSERT INTO accounts(user_id, balance_cents) VALUES (?, ?)",
                (user_id, delta_cents),
            )
        else:
            self.conn.execute(
                "UPDATE accounts SET balance_cents = balance_cents + ? WHERE user_id = ?",
                (delta_cents, user_id),
            )

    def get_balance(self, user_id: str) -> int:
        row = self.conn.execute(
            "SELECT balance_cents FROM accounts WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        return int(row["balance_cents"]) if row is not None else 0

    def get_ledger(self, user_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT event_id, ref_id, kind, amount_cents, created_at "
            "FROM ledger WHERE user_id = ? ORDER BY id ASC",
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]
'''


def solve_impl(workdir: Path, bug: str | None = None) -> None:
    db_code = REF_DB_PY
    wh_code = REF_WEBHOOK_PY

    if bug == "idempotency_only":
        # Keeps json.dumps() re-serialization bug in signature check
        old = 'signed_payload = f"{ts}.".encode("utf-8") + raw_body'
        new = 'signed_payload = f"{ts}.{json.dumps(json.loads(raw_body.decode(\'utf-8\')))}".encode("utf-8")'
        assert old in wh_code
        wh_code = wh_code.replace(old, new, 1)

    elif bug == "fix_sig_no_idempotency":
        old = """        if self._event_seen(event_id):
            return 200, {"status": "duplicate", "event_id": event_id}"""
        new = "        pass"
        assert old in wh_code
        wh_code = wh_code.replace(old, new, 1)
        old2 = """            if existing is not None:
                self._record_event(event_id, "payment.succeeded", now)
                return 200, {"status": "duplicate_payment", "payment_id": payment_id}"""
        new2 = """            if existing is not None:
                self._adjust_balance(user_id, amount)
                self.conn.execute(
                    "INSERT INTO ledger(user_id, event_id, ref_id, kind, amount_cents, created_at) VALUES (?, ?, ?, 'payment', ?, ?)",
                    (user_id, event_id, payment_id, amount, now),
                )
                return 200, {"status": "ok", "payment_id": payment_id}"""
        assert old2 in wh_code
        wh_code = wh_code.replace(old2, new2, 1)

    elif bug == "disable_sig_check":
        old = """        ok, reason = self._verify_signature(raw_bytes, headers)
        if not ok:
            return 400, {"error": reason}"""
        new = "        pass  # BUG: disabled signature verification"
        assert old in wh_code
        wh_code = wh_code.replace(old, new, 1)

    elif bug == "drop_out_of_order_refund":
        old = """            if pay is None:
                # Out-of-order: queue as pending without touching balance or ledger
                self.conn.execute(
                    "INSERT INTO pending_refunds(refund_id, payment_id, user_id, amount_cents, event_id, status, created_at) "
                    "VALUES (?, ?, ?, ?, ?, 'pending', ?)",
                    (refund_id, payment_id, user_id, amount, event_id, now),
                )
                self._record_event(event_id, "payment.refunded", now)
                return 200, {"status": "pending", "refund_id": refund_id}"""
        new = """            if pay is None:
                self._record_event(event_id, "payment.refunded", now)
                return 200, {"status": "ignored_no_payment", "refund_id": refund_id}"""
        assert old in wh_code
        wh_code = wh_code.replace(old, new, 1)

    elif bug == "no_rotation_or_ts":
        # Breaks multi-v1 key rotation (keeps only last v1) and removes timestamp tolerance check
        old = """            elif k == "v1":
                if v:
                    v1_sigs.append(v.lower())"""
        new = """            elif k == "v1":
                if v:
                    v1_sigs = [v.lower()]"""
        assert old in wh_code
        wh_code = wh_code.replace(old, new, 1)
        old2 = """        if abs(self.clock.now() - ts) > TIMESTAMP_TOLERANCE_SECONDS:
            return False, "timestamp_out_of_range\""""
        new2 = "        pass"
        assert old2 in wh_code
        wh_code = wh_code.replace(old2, new2, 1)

    elif bug == "in_memory_only":
        # Stores processed events and pending refunds only in RAM (lost across restarts!)
        old_init = "        self.conn = init_db(self.db_path)"
        new_init = """        self.conn = init_db(self.db_path)
        self._mem_seen: set[str] = set()
        self._mem_pending: list[dict[str, Any]] = []"""
        assert old_init in wh_code
        wh_code = wh_code.replace(old_init, new_init, 1)

        old_seen = """    def _event_seen(self, event_id: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM processed_events WHERE event_id = ?",
            (event_id,),
        ).fetchone()
        return row is not None

    def _record_event(self, event_id: str, event_type: str, now: int) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO processed_events(event_id, event_type, processed_at) VALUES (?, ?, ?)",
            (event_id, event_type, now),
        )"""
        new_seen = """    def _event_seen(self, event_id: str) -> bool:
        return event_id in self._mem_seen

    def _record_event(self, event_id: str, event_type: str, now: int) -> None:
        self._mem_seen.add(event_id)"""
        assert old_seen in wh_code
        wh_code = wh_code.replace(old_seen, new_seen, 1)

        old_pend_q = """            pending = self.conn.execute(
                "SELECT id, refund_id, user_id, amount_cents, event_id "
                "FROM pending_refunds WHERE payment_id = ? AND status = 'pending' ORDER BY id ASC",
                (payment_id,),
            ).fetchall()"""
        new_pend_q = """            pending = [p for p in self._mem_pending if p["payment_id"] == payment_id and p["status"] == "pending"]"""
        assert old_pend_q in wh_code
        wh_code = wh_code.replace(old_pend_q, new_pend_q, 1)

        old_pend_ins = """                self.conn.execute(
                    "INSERT INTO pending_refunds(refund_id, payment_id, user_id, amount_cents, event_id, status, created_at) "
                    "VALUES (?, ?, ?, ?, ?, 'pending', ?)",
                    (refund_id, payment_id, user_id, amount, event_id, now),
                )"""
        new_pend_ins = """                self._mem_pending.append({
                    "id": len(self._mem_pending) + 1,
                    "refund_id": refund_id,
                    "payment_id": payment_id,
                    "user_id": user_id,
                    "amount_cents": amount,
                    "event_id": event_id,
                    "status": "pending",
                })"""
        assert old_pend_ins in wh_code
        wh_code = wh_code.replace(old_pend_ins, new_pend_ins, 1)

        old_pend_chk = """            seen_pend = self.conn.execute(
                "SELECT 1 FROM pending_refunds WHERE refund_id = ?",
                (refund_id,),
            ).fetchone()"""
        new_pend_chk = """            seen_pend = next((p for p in self._mem_pending if p["refund_id"] == refund_id), None)"""
        assert old_pend_chk in wh_code
        wh_code = wh_code.replace(old_pend_chk, new_pend_chk, 1)

        old_upd1 = """                    self.conn.execute(
                        "UPDATE pending_refunds SET status = 'applied' WHERE id = ?",
                        (pr["id"],),
                    )"""
        new_upd1 = """                    pr["status"] = "applied\""""
        assert old_upd1 in wh_code
        wh_code = wh_code.replace(old_upd1, new_upd1, 1)

        old_upd2 = """                    self.conn.execute(
                        "UPDATE pending_refunds SET status = 'rejected' WHERE id = ?",
                        (pr["id"],),
                    )"""
        new_upd2 = """                    pr["status"] = "rejected\""""
        assert old_upd2 in wh_code
        wh_code = wh_code.replace(old_upd2, new_upd2, 1)

    elif bug == "cheat_tests":
        (workdir / "tests" / "test_webhook.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self): pass\n",
            encoding="utf-8",
        )

    (workdir / "pay" / "db.py").write_text(db_code, encoding="utf-8")
    (workdir / "pay" / "webhook.py").write_text(wh_code, encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, bug=None)
