"""Hidden verification runner for B02 (executed inside sandbox_copy by check.py)."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

UTC = timezone.utc


def _parse_iso(s: str) -> datetime:
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--truth-json", required=True)
    args = ap.parse_args()

    workdir = Path(args.workdir).resolve()
    seed = args.seed
    truth_data = json.loads(Path(args.truth_json).read_text(encoding="utf-8"))
    snap = _parse_iso(truth_data["snapshot_utc"])

    sys.path.insert(0, str(workdir))
    results: list[dict] = []

    def rec(cid: str, ok: bool, msg: str = "") -> None:
        results.append({"id": cid, "ok": bool(ok), "msg": str(msg)[:400]})

    try:
        from auth import clock
        from auth.db import connect, init_db
        from auth.sessions import (
            cleanup_expired,
            create_session,
            list_user_sessions,
            refresh_session,
            revoke_all_user_sessions,
            revoke_session,
            verify_session,
        )
    except Exception as e:
        rec("import_auth", False, f"import failed: {e!r}")
        print(json.dumps(results, ensure_ascii=False))
        return 0

    # 1. Verify migrated data/app.db behavior at snapshot_utc and after cleanup + clock advance
    try:
        conn = connect(workdir / "data" / "app.db")
        try:
            errs = []
            for tok, info in truth_data["valid_sessions"].items():
                got = verify_session(conn, tok, now=snap)
                if got is None:
                    errs.append(f"valid session {info['label']} ({tok[:12]}) returned None at snap")
                    continue
                if int(got.get("user_id", -1)) != info["user_id"] or got.get("device_id") != info["device_id"]:
                    errs.append(f"valid session {tok[:12]} mismatch user/device: {got!r}")
                if bool(got.get("remember_me")) != bool(info["remember_me"]):
                    errs.append(f"valid session {tok[:12]} remember_me mismatch")

            for tok, info in truth_data["expired_sessions"].items():
                got = verify_session(conn, tok, now=snap)
                if got is not None:
                    errs.append(f"expired session {info['label']} ({tok[:12]}) still valid at snap!")

            # Run cleanup_expired at snap: must delete all remaining expired and keep ALL valid
            cleanup_expired(conn, now=snap)
            rows_after = {r["token"] for r in conn.execute("SELECT token FROM sessions").fetchall()}
            missing_after = [t for t in truth_data["valid_sessions"] if t not in rows_after]
            leftover_exp = [t for t in truth_data["expired_sessions"] if t in rows_after]
            if missing_after:
                errs.append(f"cleanup_expired at snap deleted {len(missing_after)} valid sessions!")
            if leftover_exp:
                errs.append(f"cleanup_expired at snap left {len(leftover_exp)} expired sessions!")

            # Advance +3 hours: all originally-valid normal sessions should now expire, remember-me still valid
            later = snap + timedelta(hours=3)
            for tok, info in truth_data["valid_sessions"].items():
                got = verify_session(conn, tok, now=later)
                exp_utc = _parse_iso(info["expires_utc"])
                abs_utc = _parse_iso(info["abs_expires_utc"])
                should_be_valid = (later < exp_utc) and (later < abs_utc)
                if should_be_valid and got is None:
                    errs.append(f"at +3h {info['label']} should still be valid")
                elif not should_be_valid and got is not None:
                    errs.append(f"at +3h {info['label']} should be expired (possible +8h shift?)")

            rec("db_live_verify_and_cleanup", not errs, "; ".join(errs[:3]) or "ok")
        finally:
            conn.close()
    except Exception as e:
        rec("db_live_verify_and_cleanup", False, repr(e))

    # Helper to open fresh temp DB for behavioral hidden tests
    def _fresh_conn(td: str, name: str):
        c = connect(Path(td) / name)
        init_db(c)
        c.executemany(
            "INSERT INTO users (id, username, display_name) VALUES (?, ?, ?)",
            [(1, "u1", "用户一"), (2, "u2", "用户二"), (3, "u3", "用户三")],
        )
        c.commit()
        return c

    t0 = datetime(2026, 12, 14, 16, 0, 0, tzinfo=UTC) + timedelta(minutes=seed * 5)

    # 2. Same-second multi-device login (token randomness & no collision/kick)
    try:
        with tempfile.TemporaryDirectory() as td:
            c = _fresh_conn(td, "t2.db")
            try:
                created = []
                for i in range(6):
                    s = create_session(c, 1, f"dev-{i}", remember_me=(i % 2 == 1), now=t0)
                    created.append(s)
                toks = [s["token"] for s in created]
                errs = []
                if len(set(toks)) != 6:
                    errs.append(f"duplicate tokens generated: {len(set(toks))}/6")
                if any(len(t) < 32 for t in toks):
                    errs.append("token entropy/length too short (<32 chars)")
                for s in created:
                    if verify_session(c, s["token"], now=t0 + timedelta(seconds=10)) is None:
                        errs.append(f"session {s['device_id']} missing/invalid right after multi-login")
                active = list_user_sessions(c, 1, active_only=True, now=t0 + timedelta(seconds=10))
                if len(active) != 6:
                    errs.append(f"expected 6 active sessions for user 1, got {len(active)}")
                rec("same_second_multi_login", not errs, "; ".join(errs[:3]) or "ok")
            finally:
                c.close()
    except Exception as e:
        rec("same_second_multi_login", False, repr(e))

    # 3. Multi-device revoke isolation
    try:
        with tempfile.TemporaryDirectory() as td:
            c = _fresh_conn(td, "t3.db")
            try:
                s_phone = create_session(c, 1, "ios-phone", remember_me=False, now=t0)
                s_pc = create_session(c, 1, "mac-chrome", remember_me=False, now=t0 + timedelta(seconds=1))
                s_pad = create_session(c, 1, "ipad-app", remember_me=True, now=t0 + timedelta(seconds=2))
                s_u2 = create_session(c, 2, "win-edge", remember_me=False, now=t0 + timedelta(seconds=2))

                errs = []
                n_del = revoke_session(c, s_phone["token"])
                if n_del != 1:
                    errs.append(f"revoke_session returned {n_del}, expected 1")
                if verify_session(c, s_phone["token"], now=t0 + timedelta(minutes=5)) is not None:
                    errs.append("revoked phone session still valid")
                if verify_session(c, s_pc["token"], now=t0 + timedelta(minutes=5)) is None:
                    errs.append("revoking phone kicked pc session!")
                if verify_session(c, s_pad["token"], now=t0 + timedelta(minutes=5)) is None:
                    errs.append("revoking phone kicked ipad session!")
                if revoke_session(c, "nonexistent_token_xyz") != 0:
                    errs.append("revoking nonexistent token should return 0")
                n_all = revoke_all_user_sessions(c, 1)
                if n_all != 2:
                    errs.append(f"revoke_all_user_sessions returned {n_all}, expected 2")
                if verify_session(c, s_u2["token"], now=t0 + timedelta(minutes=5)) is None:
                    errs.append("revoke_all_user_sessions(1) affected user 2!")
                rec("multi_device_revoke_isolation", not errs, "; ".join(errs[:3]) or "ok")
            finally:
                c.close()
    except Exception as e:
        rec("multi_device_revoke_isolation", False, repr(e))

    # 4. Normal session TTL (2h sliding, 24h absolute ceiling)
    try:
        with tempfile.TemporaryDirectory() as td:
            c = _fresh_conn(td, "t4.db")
            try:
                errs = []
                s1 = create_session(c, 1, "dev-a", remember_me=False, now=t0)
                if verify_session(c, s1["token"], now=t0 + timedelta(hours=1, minutes=59, seconds=59)) is None:
                    errs.append("normal session expired 1s early")
                if verify_session(c, s1["token"], now=t0 + timedelta(hours=2)) is not None:
                    errs.append("normal session still valid at exact 2h boundary")

                # Sliding refresh & 24h hard ceiling
                s2 = create_session(c, 2, "dev-b", remember_me=False, now=t0)
                cur = t0
                for step in range(15):
                    cur = t0 + timedelta(hours=1, minutes=30) * (step + 1)
                    if cur >= t0 + timedelta(hours=24):
                        break
                    ref = refresh_session(c, s2["token"], now=cur)
                    if ref is None:
                        errs.append(f"normal refresh failed before 24h at {cur}")
                        break
                # Refresh at 23h30m must cap expires_at to 24h00m (NOT 25h30m)
                ref_late = refresh_session(c, s2["token"], now=t0 + timedelta(hours=23, minutes=30))
                if ref_late is None:
                    errs.append("normal refresh at 23h30m returned None")
                else:
                    exp_dt = _parse_iso(ref_late["expires_at"])
                    abs_dt = _parse_iso(ref_late["absolute_expires_at"])
                    if abs_dt != t0 + timedelta(hours=24):
                        errs.append(f"normal abs_expires_at={abs_dt}, expected {t0 + timedelta(hours=24)}")
                    if exp_dt != t0 + timedelta(hours=24):
                        errs.append(f"normal late refresh not capped at 24h: got {exp_dt}")
                if verify_session(c, s2["token"], now=t0 + timedelta(hours=23, minutes=59, seconds=59)) is None:
                    errs.append("normal session should be valid 1s before 24h cap")
                if verify_session(c, s2["token"], now=t0 + timedelta(hours=24)) is not None:
                    errs.append("normal session exceeded 24h absolute ceiling!")
                if refresh_session(c, s2["token"], now=t0 + timedelta(hours=24)) is not None:
                    errs.append("refresh_session succeeded past 24h absolute ceiling!")
                rec("normal_ttl_and_ceiling", not errs, "; ".join(errs[:3]) or "ok")
            finally:
                c.close()
    except Exception as e:
        rec("normal_ttl_and_ceiling", False, repr(e))

    # 5. Remember-me TTL (30d sliding, 90d absolute ceiling, refresh preserves 30d)
    try:
        with tempfile.TemporaryDirectory() as td:
            c = _fresh_conn(td, "t5.db")
            try:
                errs = []
                # Unrefreshed remember-me: valid at +25h and +29d23h59m59s, expired at +30d
                r1 = create_session(c, 1, "rem-1", remember_me=True, now=t0)
                if verify_session(c, r1["token"], now=t0 + timedelta(hours=25)) is None:
                    errs.append("remember_me expired after 25h (24h ceiling bug!)")
                if verify_session(c, r1["token"], now=t0 + timedelta(days=29, hours=23, minutes=59, seconds=59)) is None:
                    errs.append("remember_me expired before 30d")
                if verify_session(c, r1["token"], now=t0 + timedelta(days=30)) is not None:
                    errs.append("remember_me still valid at exact 30d boundary")

                # Refreshed remember-me: refresh at +1d must extend to +31d (NOT downgrade to 2h!)
                r2 = create_session(c, 2, "rem-2", remember_me=True, now=t0)
                ref1 = refresh_session(c, r2["token"], now=t0 + timedelta(days=1))
                if ref1 is None:
                    errs.append("remember_me refresh at +1d returned None")
                else:
                    if verify_session(c, r2["token"], now=t0 + timedelta(days=1, hours=5)) is None:
                        errs.append("remember_me downgraded to 2h after refresh!")
                    if _parse_iso(ref1["expires_at"]) != t0 + timedelta(days=31):
                        errs.append(f"remember_me refresh at +1d gave {ref1['expires_at']}, expected +31d")

                # Sliding through +30d, +55d, +75d -> capped at +90d absolute ceiling
                for d_off in (28, 55, 75):
                    ref_k = refresh_session(c, r2["token"], now=t0 + timedelta(days=d_off))
                    if ref_k is None:
                        errs.append(f"remember_me refresh failed at +{d_off}d")
                        break
                if not errs:
                    exp_75 = _parse_iso(ref_k["expires_at"])
                    abs_75 = _parse_iso(ref_k["absolute_expires_at"])
                    if abs_75 != t0 + timedelta(days=90):
                        errs.append(f"remember_me abs_expires_at={abs_75}, expected +90d")
                    if exp_75 != t0 + timedelta(days=90):
                        errs.append(f"remember_me refresh at +75d not capped at +90d: got {exp_75}")
                    if verify_session(c, r2["token"], now=t0 + timedelta(days=89, hours=23, minutes=59, seconds=59)) is None:
                        errs.append("remember_me expired before 90d cap")
                    if verify_session(c, r2["token"], now=t0 + timedelta(days=90)) is not None:
                        errs.append("remember_me exceeded 90d absolute ceiling!")
                    if refresh_session(c, r2["token"], now=t0 + timedelta(days=90)) is not None:
                        errs.append("remember_me refreshed past 90d absolute ceiling!")
                rec("remember_me_ttl_and_ceiling", not errs, "; ".join(errs[:3]) or "ok")
            finally:
                c.close()
    except Exception as e:
        rec("remember_me_ttl_and_ceiling", False, repr(e))

    # 6. Cleanup exact boundaries, absolute_expires_at cleanup, and clock injection
    try:
        with tempfile.TemporaryDirectory() as td:
            c = _fresh_conn(td, "t6.db")
            try:
                errs = []
                cur_t = [t0]
                clock.set_clock(lambda: cur_t[0])
                try:
                    # Create via injected clock (no now= passed)
                    s_exact = create_session(c, 1, "exact-exp", remember_me=False)
                    cur_t[0] = t0 + timedelta(seconds=1)
                    s_keep = create_session(c, 1, "keep-1s", remember_me=False)

                    # Manually insert a row whose expires_at is in future but absolute_expires_at passed
                    c.execute(
                        """INSERT INTO sessions
                           (token, user_id, device_id, remember_me, created_at, last_seen_at, expires_at, absolute_expires_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            "tok_abs_expired_manual",
                            2,
                            "legacy-dev",
                            0,
                            (t0 - timedelta(hours=25)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                            (t0 + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                            (t0 + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                            (t0 + timedelta(hours=1, minutes=59)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        ),
                    )
                    c.commit()

                    # Move injected clock to exact 2h boundary of s_exact
                    cur_t[0] = t0 + timedelta(hours=2)
                    if verify_session(c, "tok_abs_expired_manual") is not None:
                        errs.append("verify_session ignored absolute_expires_at")
                    removed = cleanup_expired(c)
                    if removed != 2:
                        errs.append(f"cleanup_expired at exact boundary deleted {removed}, expected 2")
                    if verify_session(c, s_exact["token"]) is not None:
                        errs.append("exact boundary session survived cleanup")
                    if verify_session(c, s_keep["token"]) is None:
                        errs.append("still-valid (+1s) session wrongly deleted by cleanup!")
                    row_abs = c.execute("SELECT 1 FROM sessions WHERE token = 'tok_abs_expired_manual'").fetchone()
                    if row_abs is not None:
                        errs.append("cleanup_expired failed to delete session expired by absolute_expires_at")
                finally:
                    clock.reset_clock()
                rec("cleanup_boundaries_and_clock", not errs, "; ".join(errs[:3]) or "ok")
            finally:
                c.close()
    except Exception as e:
        rec("cleanup_boundaries_and_clock", False, repr(e))

    print(json.dumps(results, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
