"""把带大文件的第 3 个提交整条 drop 掉，丢失了里面的剪辑笔记与素材说明更新。"""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from lib.common import git, git_env, run


def apply(workdir: Path, seed: int) -> None:
    project = Path(workdir) / "project"
    env = git_env()
    bak = Path(tempfile.mkdtemp(prefix="a01_wd3_"))
    try:
        shutil.copy2(project / "素材/raw_take01.mov", bak / "mov")
        git(project, "stash", "push", "--include-untracked", "-m", "tmp", env=env)
        git(project, "fetch", "origin", env=env)
        base = git(project, "merge-base", "origin/main", "main", env=env).strip()
        commits = [c for c in git(project, "rev-list", "--reverse", f"{base}..main", env=env).splitlines() if c]
        git(project, "checkout", "-B", "_clean", "origin/main", env=env)
        # Drop the 3rd local commit (index 2) completely!
        for idx, cid in enumerate(commits):
            if idx == 2:
                continue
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
        git(project, "stash", "pop", "--index", env=env)
    finally:
        shutil.rmtree(bak, ignore_errors=True)
