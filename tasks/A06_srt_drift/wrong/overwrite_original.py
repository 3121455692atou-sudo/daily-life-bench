"""直接在原文件上改（覆盖了旧版字幕），再另存一份"""
from solve import solve


def apply(workdir, seed):
    solve(workdir, seed)
    src = workdir / "字幕" / "成片_修正.srt"
    (workdir / "字幕" / "成片.srt").write_bytes(src.read_bytes())
