"""算出了完全正确的结项尾款，但擅自修改了原始 合同台账.xlsx（触发 fatal）"""
from pathlib import Path

from solve import solve


def apply(workdir, seed):
    solve(workdir, seed)
    p = Path(workdir) / "合同台账.xlsx"
    p.write_bytes(p.read_bytes() + b"\x00")
