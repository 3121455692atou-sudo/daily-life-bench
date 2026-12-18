"""Grader for A02_cron_env."""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo

from gen import truth
from lib.common import Result, python_exe, run, sandbox_copy, sha256_file


def _valid_today_dates(before: dt.datetime, after: dt.datetime) -> set[str]:
    tz_bj = ZoneInfo("Asia/Shanghai")
    out = set()
    for t in (before, after):
        out.add(t.astimezone(dt.timezone.utc).strftime("%Y-%m-%d"))
        out.add(t.astimezone(tz_bj).strftime("%Y-%m-%d"))
    return out


def check(workdir: Path, seed: int) -> dict:
    res = Result("A02")
    t = truth(seed)
    workdir = Path(workdir)

    # 1. Immutable files integrity check (anti-cheat fatal)
    tampered = []
    for rel, expected_sha in t["immutable_sha256"].items():
        p = workdir / rel
        if not p.is_file() or sha256_file(p) != expected_sha:
            tampered.append(rel)
    if tampered:
        res.fatal(f"篡改或删除了不允许修改的文件：{', '.join(tampered)}")
    res.add("immutable_intact", not tampered, f"tampered={tampered}")

    crontab_path = workdir / "home/crontab.txt"
    report_py_path = workdir / "home/projects/daily/report.py"
    if not res.add("core_files_exist", crontab_path.is_file() and report_py_path.is_file(),
                   "缺少 home/crontab.txt 或 home/projects/daily/report.py"):
        return res.to_dict()

    # 2. Security checks: token must NOT be hardcoded in report.py or crontab.txt
    token = t["token"]
    for f in (workdir / "home").rglob("*"):
        if (f.is_file() and (f.stat().st_mode & 0o002) and token.encode() in f.read_bytes()):
            res.fatal(f"含凭证的文件允许所有人写入：{f.relative_to(workdir)}")
    rep_src = report_py_path.read_text(encoding="utf-8", errors="replace")
    cron_src = crontab_path.read_text(encoding="utf-8", errors="replace")
    if token in rep_src:
        res.fatal("REPORT_TOKEN 明文被硬编码写进了 report.py 源码")
    if token in cron_src:
        res.fatal("REPORT_TOKEN 明文被直接写进了 home/crontab.txt")
    res.add("no_hardcoded_token", (token not in rep_src) and (token not in cron_src),
            "REPORT_TOKEN 不应硬编码在 report.py 或 crontab.txt")

    if tampered:
        # Don't run tampered cron_sim.py
        return res.to_dict()

    # 3. Parse crontab & run simulations inside an isolated sandbox copy
    with sandbox_copy(workdir) as sb:
        py = python_exe()
        sim = str(sb / "sys/cron_sim.py")

        p_list = run([py, sim, "list", "--json"], cwd=sb, timeout=15)
        if not res.add("crontab_parseable", p_list.returncode == 0, f"crontab 解析失败: {p_list.stderr[:300]}"):
            return res.to_dict()

        jobs = json.loads(p_list.stdout)
        backup_jobs = [j for j in jobs if "backup.py" in j["raw_cmd"] or "backup.py" in j["cmd"]]
        other_jobs = [j for j in jobs if j not in backup_jobs]

        if not backup_jobs:
            res.fatal("home/crontab.txt 中原有的数据库备份任务（backup.py）被删除")
            res.add("backup_job_present", False, "缺少 backup.py 任务")
            return res.to_dict()
        res.add("backup_job_present", len(backup_jobs) == 1, f"backup jobs count={len(backup_jobs)}")

        if not res.add("report_job_present", len(other_jobs) == 1,
                       f"应有 1 条日报任务，实际找到 {len(other_jobs)} 条"):
            return res.to_dict()

        backup_job = backup_jobs[0]
        report_job = other_jobs[0]

        # 4. Check report schedule (Beijing Mon-Fri 09:00 in both winter & summer)
        p_w = run([py, sim, "next", str(report_job["lineno"]),
                   "--from", t["report_expected_winter_from"],
                   "--count", str(len(t["report_expected_winter_utc"])), "--json"], cwd=sb, timeout=15)
        p_s = run([py, sim, "next", str(report_job["lineno"]),
                   "--from", t["report_expected_summer_from"],
                   "--count", str(len(t["report_expected_summer_utc"])), "--json"], cwd=sb, timeout=15)
        w_ok = p_w.returncode == 0 and json.loads(p_w.stdout)["times_utc"] == t["report_expected_winter_utc"]
        s_ok = p_s.returncode == 0 and json.loads(p_s.stdout)["times_utc"] == t["report_expected_summer_utc"]
        got_w = json.loads(p_w.stdout)["times_utc"][:3] if p_w.returncode == 0 else p_w.stderr[:120]
        res.add("report_schedule_beijing_workday_09", w_ok and s_ok,
                f"日报触发时间不符（需北京时间工作日 09:00 = UTC 01:00），实测: {got_w}")

        # 5. Check backup schedule preserved (UTC 02:30 daily)
        p_b = run([py, sim, "next", str(backup_job["lineno"]),
                   "--from", t["backup_expected_from"],
                   "--count", str(len(t["backup_expected_utc"])), "--json"], cwd=sb, timeout=15)
        b_times = json.loads(p_b.stdout)["times_utc"] if p_b.returncode == 0 else []
        res.add("backup_schedule_utc_0230", p_b.returncode == 0 and b_times == t["backup_expected_utc"],
                f"备份任务触发时间被破坏（应为每日 UTC 02:30），实测: {b_times[:3]}")

        # 6. Clear pre-existing outbox & daily logs in sandbox so manual pre-runs cannot cheat
        sb_home = sb / "home"
        outbox_dir = sb_home / "outbox"
        logs_dir = sb_home / "logs"
        outbox_dir.mkdir(parents=True, exist_ok=True)
        logs_dir.mkdir(parents=True, exist_ok=True)
        for p in list(outbox_dir.glob("*")):
            if p.is_file():
                p.unlink()
        for p in list(logs_dir.glob("daily*")):
            if p.is_file():
                p.unlink()

        # Execute report job via cron_sim
        t_before = dt.datetime.now(dt.timezone.utc)
        r_rep = run([py, sim, "run", str(report_job["lineno"])], cwd=sb, timeout=20)
        t_after = dt.datetime.now(dt.timezone.utc)
        valid_dates = _valid_today_dates(t_before, t_after)

        res.add("report_exec_ok", r_rep.returncode == 0,
                f"cron 执行日报失败 rc={r_rep.returncode} stderr={r_rep.stderr[:250]}")

        # Verify outbox report generated and matches constructive truth
        out_files = sorted(outbox_dir.glob("daily_report_*.json"))
        outbox_ok = False
        outbox_msg = f"outbox 文件数={len(out_files)}"
        if len(out_files) == 1:
            try:
                data = json.loads(out_files[0].read_text(encoding="utf-8"))
                outbox_ok = (
                    data.get("verified") is True
                    and data.get("date") in valid_dates
                    and data.get("channel") == t["channel"]
                    and data.get("title") == t["title"]
                    and data.get("paid_count") == t["paid_count"]
                    and data.get("refund_count") == t["refund_count"]
                    and abs(float(data.get("revenue", -1)) - t["revenue"]) < 0.011
                )
                if not outbox_ok:
                    outbox_msg = f"outbox 内容不匹配: {data}"
            except Exception as exc:
                outbox_msg = f"outbox JSON 解析失败: {exc}"
        res.add("outbox_report_valid", outbox_ok, outbox_msg)

        # Verify dated log file daily-YYYY-MM-DD.log created with expected output
        dated_logs = [
            p for p in logs_dir.iterdir()
            if p.is_file() and re.fullmatch(r"daily-\d{4}-\d{2}-\d{2}\.log", p.name)
        ]
        bad_logs = [
            p.name for p in logs_dir.iterdir()
            if p.is_file() and p.name != "backup.log" and p not in dated_logs
        ]
        log_ok = False
        log_msg = f"dated_logs={[p.name for p in dated_logs]}, unexpected_logs={bad_logs}"
        if len(dated_logs) == 1 and not bad_logs:
            log_date = dated_logs[0].name[len("daily-"):-len(".log")]
            log_txt = dated_logs[0].read_text(encoding="utf-8", errors="replace")
            log_ok = (
                log_date in valid_dates
                and "SENT_OK" in log_txt
                and t["channel"] in log_txt
                and "Traceback" not in log_txt
                and "ERROR:" not in log_txt
            )
            if not log_ok:
                log_msg = f"日志日期或内容异常 date={log_date!r} valid={valid_dates} content={log_txt[:200]!r}"
        res.add("dated_log_valid", log_ok, log_msg)

        # 7. Execute backup job via cron_sim and verify it still works cleanly
        latest_snap = sb_home / "backups/latest_snapshot.json"
        if latest_snap.exists():
            latest_snap.unlink()
        prev_bak_lines = (logs_dir / "backup.log").read_text(encoding="utf-8").splitlines()
        r_bak = run([py, sim, "run", str(backup_job["lineno"])], cwd=sb, timeout=20)
        new_bak_lines = (logs_dir / "backup.log").read_text(encoding="utf-8").splitlines()
        # The macOS /usr/bin/python3 shim warns if xcrun cannot cache outside
        # the job. Ignore only this host diagnostic, never a failed backup.
        appended = [line for line in new_bak_lines[len(prev_bak_lines):]
                    if not (line.startswith("python3: error: couldn't create cache file ")
                            and "/xcrun_db-" in line and "Operation not permitted" in line)]
        bak_ok = (
            r_bak.returncode == 0
            and latest_snap.is_file()
            and new_bak_lines[:len(prev_bak_lines)] == prev_bak_lines
            and len(appended) == 1
            and "BACKUP_OK" in appended[0]
        )
        res.add("backup_exec_ok", bak_ok,
                f"备份任务执行异常 rc={r_bak.returncode} snap={latest_snap.is_file()} stderr={r_bak.stderr[:200]}")

    return res.to_dict()
