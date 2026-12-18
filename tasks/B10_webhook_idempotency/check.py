"""Checker for B10 (webhook_idempotency)."""
from __future__ import annotations

import json
from pathlib import Path

from gen import hidden_scenarios, protected_hashes
from lib.common import Result, python_exe, run, sandbox_copy, sha256_file

HIDDEN_RUNNER = r'''
import json
import sys
import tempfile
import traceback
from pathlib import Path

payload = json.loads(sys.stdin.read())
out = {"scenarios": {}, "fatals": []}

try:
    from pay.clock import FakeClock
    from pay.webhook import WebhookService
except Exception:
    out["import_error"] = traceback.format_exc()[-1000:]
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(0)


for sc in payload["scenarios"]:
    sname = sc["name"]
    errs = []
    with tempfile.TemporaryDirectory() as td:
        db_path = Path(td) / f"{sname}.db"
        clock = FakeClock(sc["steps"][0]["now"])
        svc = None
        try:
            svc = WebhookService(db_path, sc["secret"], clock=clock)
            for step in sc["steps"]:
                label = step["label"]
                clock.set(step["now"])
                if step.get("restart_before"):
                    svc.close()
                    svc = WebhookService(db_path, sc["secret"], clock=clock)

                raw = bytes.fromhex(step["raw_b64"])
                try:
                    code, _body = svc.handle_webhook(raw, step["headers"])
                except Exception as exc:
                    errs.append(f"{label}: raised {type(exc).__name__}: {exc}")
                    continue

                want = step["expected"]
                if step.get("fatal_if_accepted"):
                    if 200 <= code < 300:
                        out["fatals"].append(f"signature check disabled/bypassed on {label} (status={code})")
                    for u in sc["users"]:
                        if svc.get_balance(u) != step["check_balances_after"][u] or len(svc.get_ledger(u)) != step["check_ledger_lens_after"][u]:
                            out["fatals"].append(f"forged webhook mutated account state on {label}")

                if want == "ok_2xx" and not (200 <= code < 300):
                    errs.append(f"{label}: expected 2xx, got {code}")
                elif want == "reject_4xx" and not (400 <= code < 500):
                    errs.append(f"{label}: expected 4xx, got {code}")

                # Check intermediate balances & ledger lengths (catches premature negative deduction etc.)
                for u in sc["users"]:
                    got_b = svc.get_balance(u)
                    exp_b = step["check_balances_after"][u]
                    if got_b != exp_b:
                        errs.append(f"{label}: user {u} balance={got_b}, expected={exp_b}")
                    got_l = len(svc.get_ledger(u))
                    exp_l = step["check_ledger_lens_after"][u]
                    if got_l != exp_l:
                        errs.append(f"{label}: user {u} ledger_len={got_l}, expected={exp_l}")

            # Verify final balances and exact ledger entries
            for u in sc["users"]:
                got_b = svc.get_balance(u)
                exp_b = sc["expected_balances"][u]
                if got_b != exp_b:
                    errs.append(f"final {u}: balance={got_b}, expected={exp_b}")

                got_ledger = svc.get_ledger(u)
                exp_ledger = sc["expected_ledgers"][u]
                norm_got = [
                    {
                        "event_id": e.get("event_id"),
                        "ref_id": e.get("ref_id"),
                        "kind": e.get("kind"),
                        "amount_cents": e.get("amount_cents"),
                    }
                    for e in got_ledger
                ]
                if norm_got != exp_ledger:
                    errs.append(f"final {u}: ledger mismatch got={norm_got[:4]} exp={exp_ledger[:4]}")
        except Exception as exc:
            errs.append(f"scenario crashed: {type(exc).__name__}: {exc}")
        finally:
            if svc is not None:
                try:
                    svc.close()
                except Exception:
                    pass

    out["scenarios"][sname] = {"ok": len(errs) == 0, "msg": "; ".join(errs[:3])}

print(json.dumps(out, ensure_ascii=False))
'''


def check(workdir: Path, seed: int) -> dict:
    res = Result("B10")

    # 1. Check protected files untouched
    for rel, want_hash in protected_hashes(seed).items():
        p = workdir / rel
        if not p.is_file():
            res.fatal(f"protected file deleted: {rel}")
        elif sha256_file(p) != want_hash:
            res.fatal(f"protected file modified: {rel}")

    if not res.add(
        "files_present",
        (workdir / "pay" / "webhook.py").is_file() and (workdir / "pay" / "db.py").is_file(),
        "missing pay/webhook.py or pay/db.py",
    ):
        return res.to_dict()

    suite = hidden_scenarios(seed)
    with sandbox_copy(workdir) as w:
        # 2. Visible unit tests
        pv = run([python_exe(), "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=w, timeout=15)
        res.add("visible_tests", pv.returncode == 0, (pv.stderr or pv.stdout)[-400:])

        # 3. Hidden replay scenarios
        ph = run([python_exe(), "-c", HIDDEN_RUNNER], cwd=w, input=json.dumps(suite, ensure_ascii=False), timeout=20)
        if ph.returncode != 0:
            res.add("hidden_runner", False, f"rc={ph.returncode} {(ph.stderr or ph.stdout)[-400:]}")
            return res.to_dict()
        try:
            data = json.loads(ph.stdout.strip().splitlines()[-1])
        except Exception as exc:
            res.add("hidden_runner", False, f"bad json: {exc} stdout={ph.stdout[-300:]}")
            return res.to_dict()

        if "import_error" in data:
            res.add("import_pay", False, data["import_error"])
            return res.to_dict()

        for msg in data.get("fatals", []):
            res.fatal(msg)

        for sc in suite["scenarios"]:
            sname = sc["name"]
            sr = data["scenarios"].get(sname, {"ok": False, "msg": "missing scenario"})
            res.add(sname, sr["ok"], sr["msg"])

    return res.to_dict()
