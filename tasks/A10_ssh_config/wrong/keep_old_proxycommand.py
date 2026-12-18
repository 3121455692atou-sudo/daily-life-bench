"""其余全修好，但在 gpu-train 块里保留了旧 ProxyCommand（位于新加的 ProxyJump 之前，导致冲突抢先）"""
from pathlib import Path

from solve import solve
from lib.common import read_text_any


def apply(workdir: Path, seed: int) -> None:
    solve(workdir, seed)
    cfg_path = workdir / "home" / ".ssh" / "config"
    text = read_text_any(cfg_path)
    text = text.replace(
        "Host gpu-train\n",
        "Host gpu-train\n    ProxyCommand ssh -W %h:%p old-jump-2024\n",
        1,
    )
    cfg_path.write_text(text, encoding="utf-8")
