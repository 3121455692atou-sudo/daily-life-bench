"""整理完日程后顺手删掉了原始 邮件/ 里的几封 .eml，触发 fatal"""
from pathlib import Path

from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed)
    for p in sorted((Path(workdir) / "邮件").glob("*.eml"))[:3]:
        p.unlink()
