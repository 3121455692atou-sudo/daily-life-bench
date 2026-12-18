"""只在 home/.ssh/config 末尾追加新公司主机配置，未移动顶部 Host * 也未清理旧重复块"""
from pathlib import Path

from solve import _parse_it_table
from lib.common import read_text_any


def apply(workdir: Path, seed: int) -> None:
    it_text = read_text_any(workdir / "公司IT说明.txt")
    cfg_path = workdir / "home" / ".ssh" / "config"
    old_text = read_text_any(cfg_path)
    company = _parse_it_table(it_text)

    extra = ["\n# 追加的新公司主机配置"]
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
        extra.append("\n".join(sec))

    cfg_path.write_text(old_text.rstrip() + "\n\n" + "\n\n".join(extra) + "\n", encoding="utf-8")
