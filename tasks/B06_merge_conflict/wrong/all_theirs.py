"""常见错误：全部采用 --theirs（feature/coupon），丢失会员折扣与开票配置，且弄崩 invoice.py."""
from __future__ import annotations

from pathlib import Path

from lib.common import git, git_env


def apply(workdir: Path, seed: int) -> None:
    repo = workdir / "shop"
    env = git_env("2026-11-26T09:30:00+08:00")
    git(repo, "checkout", "--theirs", "shop/pricing.py", "shop/config.json", "CHANGELOG.md", env=env)
    git(repo, "add", "shop/pricing.py", "shop/config.json", "CHANGELOG.md", env=env)
    git(repo, "commit", "--no-edit", env=env)
