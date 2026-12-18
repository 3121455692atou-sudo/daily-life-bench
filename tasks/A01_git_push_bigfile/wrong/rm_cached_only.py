"""只做 git rm --cached 并新提交，未从历史中清除大文件，push 仍被钩子拒绝。"""
from __future__ import annotations

from pathlib import Path

from lib.common import git, git_env, run


def apply(workdir: Path, seed: int) -> None:
    project = Path(workdir) / "project"
    env = git_env()
    git(project, "stash", "push", "--include-untracked", "-m", "tmp", env=env)
    git(project, "fetch", "origin", env=env)
    git(project, "merge", "--no-edit", "origin/main", env=env)
    git(project, "rm", "--cached", "素材/raw_take01.mov", env=env)
    gi = project / ".gitignore"
    gi.write_text(gi.read_text(encoding="utf-8") + "素材/raw_take01.mov\n", encoding="utf-8")
    git(project, "add", ".gitignore", env=env)
    git(project, "commit", "-m", "chore: stop tracking raw_take01.mov", env=env)
    # Push fails because old commits still have the >1MiB blobs
    run(["git", "push", "origin", "main"], cwd=project, env=env, timeout=30)
    git(project, "stash", "pop", "--index", env=env)
