"""修好了公司主机，但粗暴删掉了 Host * 默认段，破坏了私人服务器和默认主机的生效配置"""
from pathlib import Path

from solve import _parse_it_table, _parse_ssh_blocks
from lib.common import read_text_any


def apply(workdir: Path, seed: int) -> None:
    it_text = read_text_any(workdir / "公司IT说明.txt")
    cfg_path = workdir / "home" / ".ssh" / "config"
    old_text = read_text_any(cfg_path)
    company = _parse_it_table(it_text)
    company_aliases = {h["alias"] for h in company}

    personal = []
    for pats, lines in _parse_ssh_blocks(old_text):
        cleaned = [x for x in lines if not x.strip().startswith("#")]
        while cleaned and not cleaned[-1].strip():
            cleaned.pop()
        if pats == ["*"]:
            continue  # 错误：直接删掉了 Host *
        if any(p in company_aliases or p.startswith("gpu") for p in pats):
            continue
        personal.append("\n".join(cleaned))

    sections = []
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
        sections.append("\n".join(sec))
    sections.extend(personal)
    cfg_path.write_text("\n\n".join(sections) + "\n", encoding="utf-8")
