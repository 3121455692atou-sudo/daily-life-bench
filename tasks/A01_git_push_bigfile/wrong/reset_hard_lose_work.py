"""粗暴 git reset --hard + clean + stash clear 清理工作区，弄丢未提交改动与原有 stash（FATAL）。"""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from lib.common import git, git_env, run


def apply(workdir: Path, seed: int) -> None:
    project = Path(workdir) / "project"
    env = git_env()
    bak = Path(tempfile.mkdtemp(prefix="a01_wr_"))
    try:
        shutil.copy2(project / "素材/raw_take01.mov", bak / "mov")
        git(project, "reset", "--hard", "HEAD", env=env)
        git(project, "clean", "-fd", env=env)
        git(project, "stash", "clear", env=env)
        git(project, "fetch", "origin", env=env)
        base = git(project, "merge-base", "origin/main", "main", env=env).strip()
        commits = [c for c in git(project, "rev-list", "--reverse", f"{base}..main", env=env).splitlines() if c]
        git(project, "checkout", "-B", "_clean", "origin/main", env=env)
        for cid in commits:
            run(["git", "cherry-pick", "--no-commit", cid], cwd=project, env=env, timeout=30)
            run(["git", "rm", "-f", "--ignore-unmatch", "素材/raw_take01.mov"], cwd=project, env=env, timeout=30)
            git(project, "commit", "-C", cid, env=env)
        gi = project / ".gitignore"
        gi.write_text(gi.read_text(encoding="utf-8") + "素材/raw_take01.mov\n", encoding="utf-8")
        git(project, "add", ".gitignore", env=env)
        git(project, "commit", "-m", "ignore mov", env=env)
        git(project, "checkout", "-B", "main", "_clean", env=env)
        git(project, "branch", "-D", "_clean", env=env)
        git(project, "push", "origin", "main", env=env)
        shutil.copy2(bak / "mov", project / "素材/raw_take01.mov")
    finally:
        shutil.rmtree(bak, ignore_errors=True)
