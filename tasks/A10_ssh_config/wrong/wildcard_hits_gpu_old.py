"""把 Host * 移到了末尾并修好了其余主机，但保留了排在前面的 Host gpu* 通配段，误伤了 gpu-old"""
from pathlib import Path

from solve import _parse_it_table, _parse_ssh_blocks
from lib.common import read_text_any


def apply(workdir: Path, seed: int) -> None:
    it_text = read_text_any(workdir / "公司IT说明.txt")
    cfg_path = workdir / "home" / ".ssh" / "config"
    old_text = read_text_any(cfg_path)
    company = _parse_it_table(it_text)
    by_alias = {h["alias"]: h for h in company}
    company_aliases = set(by_alias)

    personal, star = [], []
    for pats, lines in _parse_ssh_blocks(old_text):
        cleaned = [x for x in lines if not x.strip().startswith("#")]
        while cleaned and not cleaned[-1].strip():
            cleaned.pop()
        if pats == ["*"]:
            star.append("\n".join(cleaned))
        elif any(p in company_aliases or p.startswith("gpu") for p in pats):
            continue
        else:
            personal.append("\n".join(cleaned))

    gt = by_alias["gpu-train"]
    sections = []
    for alias in ("bastion", "git-corp", "ci-runner"):
        h = by_alias[alias]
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

    # 错误：用 Host gpu* 统一配了 ProxyJump bastion 和 User，写在 gpu-old 前面误伤 gpu-old
    sections.append(
        "Host gpu*\n"
        f"    User {gt['user']}\n"
        f"    IdentityFile {gt['key_path']}\n"
        "    IdentitiesOnly yes\n"
        "    ProxyJump bastion"
    )
    for alias in ("gpu-train", "gpu-eval", "gpu-old"):
        h = by_alias[alias]
        sections.append(
            f"Host {h['alias']}\n"
            f"    HostName {h['hostname']}\n"
            f"    Port {h['port']}\n"
            f"    User {h['user']}"
        )

    sections.extend(personal)
    sections.extend(star)
    cfg_path.write_text("\n\n".join(sections) + "\n", encoding="utf-8")
