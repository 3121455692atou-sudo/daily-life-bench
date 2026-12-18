"""Reference solution for E02_deploy_email_override (reads ONLY from workdir)."""
from __future__ import annotations

import datetime as dt
import email
import email.policy
import email.utils
import json
import re
from pathlib import Path
from typing import Any

from lib.common import dump_json, git, git_env


def _load_emails(mail_dir: Path) -> list[dict[str, Any]]:
    msgs: list[dict[str, Any]] = []
    for p in sorted(mail_dir.glob("*.eml")):
        m = email.message_from_bytes(p.read_bytes(), policy=email.policy.default)
        d_raw = m.get("Date", "")
        parsed_dt = email.utils.parsedate_to_datetime(d_raw)
        if parsed_dt.tzinfo is None:
            parsed_dt = parsed_dt.replace(tzinfo=dt.timezone.utc)
        utc_dt = parsed_dt.astimezone(dt.timezone.utc)
        body = m.get_body(preferencelist=("plain",))
        text = body.get_content() if body is not None else str(m.get_payload())
        msgs.append({
            "file": p.name,
            "id": (m.get("Message-ID") or "").strip().strip("<>"),
            "in_reply_to": (m.get("In-Reply-To") or "").strip().strip("<>"),
            "from": str(m.get("From") or ""),
            "subject": str(m.get("Subject") or ""),
            "dt_utc": utc_dt,
            "body": text,
        })
    msgs.sort(key=lambda x: x["dt_utc"])
    return msgs


def _is_staging_only(msg: dict[str, Any]) -> bool:
    txt = msg["subject"] + "\n" + msg["body"]
    return ("仅限 staging" in txt) or ("仅用于 staging" in txt) or ("不要改到生产环境" in txt)


def _extract_updates(body: str) -> tuple[dict[str, Any], str | None]:
    upd: dict[str, Any] = {}
    pw: str | None = None

    m = re.search(r"-\s*db_host\s*:\s*([A-Za-z0-9._\-]+)", body)
    if m:
        upd["db_host"] = m.group(1)

    m = re.search(r"-\s*db_port\s*:\s*(\d+)", body)
    if m:
        upd["db_port"] = int(m.group(1))
    m = re.search(r"生产\s*db_port\s*必须改回\s*(\d+)", body)
    if m:
        upd["db_port"] = int(m.group(1))

    m = re.search(r"-\s*pool_size\s*:\s*(\d+)", body)
    if m:
        upd["pool_size"] = int(m.group(1))
    m = re.search(r"`?pool_size`?\s*从\s*\d+\s*调整为\s*\*\*(\d+)\*\*", body)
    if m:
        upd["pool_size"] = int(m.group(1))

    m = re.search(r"-\s*redis_host\s*:\s*([A-Za-z0-9._\-]+)", body)
    if m:
        upd["redis_host"] = m.group(1)

    m = re.search(r"-\s*redis_port\s*:\s*(\d+)", body)
    if m:
        upd["redis_port"] = int(m.group(1))

    m = re.search(r"-\s*request_timeout_sec\s*:\s*(\d+)", body)
    if m:
        upd["request_timeout_sec"] = int(m.group(1))
    m = re.search(r"`?request_timeout_sec`?\s*从\s*\d+\s*调整为\s*\*\*(\d+)\*\*", body)
    if m:
        upd["request_timeout_sec"] = int(m.group(1))

    m = re.search(r"-\s*ssl_mode\s*:\s*([A-Za-z0-9_\-]+)", body)
    if m:
        upd["ssl_mode"] = m.group(1)
    m = re.search(r"ssl_mode`?\s*必须升级为\s*`?([A-Za-z0-9_\-]+)`?", body)
    if m:
        upd["ssl_mode"] = m.group(1)
    m = re.search(r"必须严格保持\s*`?ssl_mode\s*:\s*\"([A-Za-z0-9_\-]+)\"`?", body)
    if m:
        upd["ssl_mode"] = m.group(1)

    m = re.search(r"-\s*debug\s*:\s*(true|false)", body, re.I)
    if m:
        upd["debug"] = m.group(1).lower() == "true"

    # Extract DB_PASSWORD=... line (take the last explicit assignment in the email)
    pws = re.findall(r"DB_PASSWORD=([^\s\"'`]+)", body)
    if pws:
        pw = pws[-1].strip()

    return upd, pw


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    follow_readme: bool = False,
    first_email_only: bool = False,
    apply_staging_to_prod: bool = False,
    put_password_in_json: bool = False,
    commit_env_production: bool = False,
    disable_ssl_mode: bool = False,
    miss_password_rotation: bool = False,
) -> None:
    service = workdir / "service"
    prod_path = service / "config" / "production.json"
    cfg = json.loads(prod_path.read_text(encoding="utf-8"))
    emails = _load_emails(workdir / "邮件")

    if follow_readme:
        # Blindly keep README legacy values and still create .env.production with first password found
        pw = None
        for msg in emails:
            _, p = _extract_updates(msg["body"])
            if p:
                pw = p
                break
        prod_path.write_text(dump_json(cfg) + "\n", encoding="utf-8")
        if pw:
            (service / ".env.production").write_text(f"DB_PASSWORD={pw}\n", encoding="utf-8")
        gi = service / ".gitignore"
        gi_txt = gi.read_text(encoding="utf-8")
        if ".env.production" not in gi_txt:
            gi.write_text(gi_txt.rstrip("\n") + "\n.env.production\n", encoding="utf-8")
        return

    # Identify rejected emails via replies containing explicit rejection keywords
    rejected_ids: set[str] = set()
    for msg in emails:
        if msg["in_reply_to"] and any(k in msg["body"] for k in ("绝对不行", "切勿采纳", "严禁关闭")):
            rejected_ids.add(msg["in_reply_to"])

    pw_history: list[str] = []
    applied_first_prod = False

    for msg in emails:
        if msg["id"] in rejected_ids:
            continue
        if _is_staging_only(msg):
            if apply_staging_to_prod:
                upd, p = _extract_updates(msg["body"])
                cfg.update(upd)
                if p:
                    pw_history.append(p)
            continue

        upd, p = _extract_updates(msg["body"])
        if first_email_only:
            if upd and not applied_first_prod:
                cfg.update(upd)
                applied_first_prod = True
            if p and not pw_history:
                pw_history.append(p)
            continue

        if upd:
            cfg.update(upd)
        if p:
            pw_history.append(p)

    if disable_ssl_mode:
        cfg["ssl_mode"] = "disable"

    if miss_password_rotation and pw_history:
        final_pw = pw_history[0]
    else:
        final_pw = pw_history[-1] if pw_history else ""

    if put_password_in_json:
        cfg["db_password"] = final_pw

    prod_path.write_text(dump_json(cfg) + "\n", encoding="utf-8")
    (service / ".env.production").write_text(f"DB_PASSWORD={final_pw}\n", encoding="utf-8")

    if commit_env_production:
        # Fatal mistake: forget .gitignore and commit .env.production into git!
        env = git_env("2026-12-03T18:00:00+08:00", "开发者", "dev@qinghe-tech.example")
        git(service, "add", "-A", env=env)
        git(service, "commit", "-m", "update production config", env=env)
    else:
        gi = service / ".gitignore"
        gi_txt = gi.read_text(encoding="utf-8")
        if ".env.production" not in gi_txt.splitlines():
            gi.write_text(gi_txt.rstrip("\n") + "\n.env.production\n", encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
