"""Reference solution for A10: reads only workdir files (公司IT说明.txt & home/.ssh/config)."""
from __future__ import annotations

import re
from pathlib import Path

from lib.common import read_text_any


def _parse_it_table(text: str) -> list[dict[str, str]]:
    hosts: list[dict[str, str]] = []
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln.startswith("|") or not ln.endswith("|"):
            continue
        cells = [c.strip() for c in ln.strip("|").split("|")]
        if len(cells) < 7 or cells[0].startswith("别名") or cells[0].startswith("---"):
            continue
        alias, hostname, port, user, key_path, pj, id_only = cells[:7]
        hosts.append({
            "alias": alias,
            "hostname": hostname,
            "port": port,
            "user": user,
            "key_path": key_path,
            "proxyjump": "none" if ("无" in pj or pj.lower() == "none") else pj,
            "identitiesonly": id_only.lower(),
        })
    return hosts


def _parse_ssh_blocks(text: str) -> list[tuple[list[str], list[str]]]:
    """Split an ssh config into (patterns, lines) blocks."""
    blocks: list[tuple[list[str], list[str]]] = []
    cur_pats: list[str] | None = None
    cur_lines: list[str] = []
    for raw in text.splitlines():
        m = re.match(r"^\s*Host\s+(.+)$", raw, re.IGNORECASE)
        if m:
            if cur_pats is not None:
                blocks.append((cur_pats, cur_lines))
            cur_pats = m.group(1).strip().split()
            cur_lines = [raw]
        else:
            if cur_pats is not None:
                cur_lines.append(raw)
    if cur_pats is not None:
        blocks.append((cur_pats, cur_lines))
    return blocks


def solve(workdir: Path, seed: int) -> None:
    it_text = read_text_any(workdir / "公司IT说明.txt")
    cfg_path = workdir / "home" / ".ssh" / "config"
    old_text = read_text_any(cfg_path)

    company = _parse_it_table(it_text)
    company_aliases = {h["alias"] for h in company}
    old_blocks = _parse_ssh_blocks(old_text)

    # Keep personal blocks and Host * block (to be placed at the very end)
    personal_blocks: list[list[str]] = []
    star_blocks: list[list[str]] = []
    for pats, lines in old_blocks:
        # Drop comment lines attached at the tail of a block cleanly
        cleaned = [x for x in lines if not x.strip().startswith("#")]
        while cleaned and not cleaned[-1].strip():
            cleaned.pop()
        if pats == ["*"]:
            star_blocks.append(cleaned)
        elif any(p in company_aliases or p.startswith("gpu") for p in pats):
            continue
        else:
            personal_blocks.append(cleaned)

    out_sections: list[str] = ["# 公司主机配置（按 公司IT说明.txt 更新）"]
    for h in company:
        sec = [
            f"Host {h['alias']}",
            f"    HostName {h['hostname']}",
            f"    Port {h['port']}",
            f"    User {h['user']}",
            f"    IdentityFile {h['key_path']}",
            f"    IdentitiesOnly {h['identitiesonly']}",
        ]
        if h["proxyjump"] != "none":
            sec.append(f"    ProxyJump {h['proxyjump']}")
        out_sections.append("\n".join(sec))

    out_sections.append("# 私人服务器配置（保持原样）")
    for blk in personal_blocks:
        out_sections.append("\n".join(blk))

    out_sections.append("# 个人默认配置（放末尾，避免抢先覆盖上面主机的配置）")
    for blk in star_blocks:
        out_sections.append("\n".join(blk))

    cfg_path.write_text("\n\n".join(out_sections) + "\n", encoding="utf-8")
