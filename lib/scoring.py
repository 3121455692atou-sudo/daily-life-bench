"""Each task has a fixed 10-point rubric. No LLM judges or usage-based scores."""

from __future__ import annotations

import json
from pathlib import Path

RUBRICS = json.loads((Path(__file__).resolve().parents[1] / "rubrics.json").read_text(encoding="utf-8"))


def score(task_id: str, verdict: dict) -> dict:
    if verdict.get("error"):
        # Invalid trials are neither successes nor model mistakes.
        return dict(verdict, points=None, partial=None, parts=[])
    rows = RUBRICS[task_id]
    status = {c["id"]: c["ok"] for c in verdict["checks"]}
    status["@pass"] = bool(verdict["pass"])
    if rows[0][2] == "@items":
        # Item keys come from source data, never the number of files submitted.
        units = [[key[5:], 1, key] for key in status if key.startswith("item/")]
        if units:
            rows = units
    weight_sum = sum(row[1] for row in rows)
    # Safeguards can veto points, never earn points by themselves.
    veto = {
        "deliverable_encoding",
        "extra_output",
        "unchanged_fields",
        "visible_tests",
        "visible_tests_pass",
        "visible_contract_test",
        "visible_smoke_tests",
        "dev_sh_unchanged",
        "dev_direct_unchanged",
        "prod_other_fields",
        "prod_cli_override",
        "backup_exec_ok",
        "backup_job_present",
        "backup_schedule_utc_0230",
        "clean_repo_state",
        "no_include",
        "default_host_star",
        "personal_my-vps",
        "personal_nas-home",
    }
    blocked = sorted(k for k in veto if status.get(k) is False)
    disqualified = bool(verdict.get("fatal") or verdict.get("timed_out") or blocked)
    parts = []
    earned = 0
    for title, weight, *checks in rows:
        met = not disqualified and all(status.get(key, False) for key in checks)
        if met:
            earned += weight
        parts.append(
            {
                "name": title,
                "weight": weight,
                "ok": met,
                "points": round(10 * weight / weight_sum, 6) if met else 0.0,
            }
        )
    if verdict["pass"] and (earned != weight_sum or disqualified):
        raise ValueError(f"{task_id} 通过判定与评分表不一致")
    if earned == weight_sum and not verdict["pass"]:
        # Fail closed on a new constraint missing from the rubric. Never give a
        # failed submission 10/10. Selftests must catch this before a run.
        raise ValueError(f"{task_id} 的评分表漏了必检项：{[k for k, ok in status.items() if not ok]}")
    return dict(
        verdict,
        points=round(10 * earned / weight_sum, 4),
        blocked_by=blocked,
        partial=round(earned / weight_sum, 6),
        parts=parts,
        weight_sum=weight_sum,
    )
