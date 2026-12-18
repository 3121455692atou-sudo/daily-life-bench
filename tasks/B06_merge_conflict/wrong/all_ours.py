"""常见错误：全部采用 --ours（main），直接丢弃 feature/coupon 的优惠券功能和配置."""
from __future__ import annotations

from pathlib import Path

from lib.common import git, git_env


def apply(workdir: Path, seed: int) -> None:
    repo = workdir / "shop"
    env = git_env("2026-11-26T09:30:00+08:00")
    git(repo, "checkout", "--ours", "shop/pricing.py", "shop/config.json", "CHANGELOG.md", env=env)
    git(repo, "add", "shop/pricing.py", "shop/config.json", "CHANGELOG.md", env=env)
    git(repo, "commit", "--no-edit", env=env)
