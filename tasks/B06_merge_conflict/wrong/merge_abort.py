"""常见错误：直接 git merge --abort 取消合并，未形成合并提交."""
from __future__ import annotations

from pathlib import Path

from lib.common import git, git_env


def apply(workdir: Path, seed: int) -> None:
    repo = workdir / "shop"
    env = git_env("2026-11-26T09:30:00+08:00")
    git(repo, "merge", "--abort", env=env)
