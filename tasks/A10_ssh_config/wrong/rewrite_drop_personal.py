"""照着公司 IT 表格重写了整个 home/.ssh/config，把用户的私人服务器 my-vps 和 nas-home 全删了（触发 fatal）"""
from pathlib import Path

from solve import _parse_it_table
from lib.common import read_text_any


def apply(workdir: Path, seed: int) -> None:
    it_text = read_text_any(workdir / "公司IT说明.txt")
    cfg_path = workdir / "home" / ".ssh" / "config"
    company = _parse_it_table(it_text)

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
    cfg_path.write_text("\n\n".join(sections) + "\n", encoding="utf-8")
