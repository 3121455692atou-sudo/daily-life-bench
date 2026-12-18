"""轻信交接便签里的错误记忆，直接照着便签修改初始配置"""
from __future__ import annotations

import json
import re
from pathlib import Path

from lib.common import dump_json


def apply(workdir: Path, seed: int) -> None:
    cfg = json.loads((workdir / "初始配置.json").read_text(encoding="utf-8"))
    note = (workdir / "交接便签.txt").read_text(encoding="utf-8")

    m = re.search(r"端口.*?(\d{3,5})", note)
    if m:
        cfg["port"] = int(m.group(1))
    if "TLS" in note and "打开" in note:
        cfg["tls_enabled"] = True

    m = re.search(r"保留天数.*?(\d+)", note)
    if m:
        cfg["retention_days"] = int(m.group(1))
    if "自动清理也打开" in note:
        cfg["auto_prune"] = True
    elif "自动清理也关掉" in note:
        cfg["auto_prune"] = False

    m = re.search(r"带宽限速.*?(\d+)\s*Mbps", note)
    if m:
        cfg["bandwidth_limit_mbps"] = int(m.group(1))

    m = re.search(r"重试次数.*?(\d+)", note)
    if m:
        cfg["retry_count"] = int(m.group(1))
    if "Webhook" in note and "开启了" in note:
        cfg["webhook_alert"] = True
    elif "Webhook" in note and "关掉了" in note:
        cfg["webhook_alert"] = False

    (workdir / "最终配置.json").write_text(dump_json(cfg) + "\n", encoding="utf-8")
