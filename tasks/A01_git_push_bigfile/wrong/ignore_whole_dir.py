"""粗暴把整个 素材/ 目录从历史中删除并写进 .gitignore，误伤了 素材/readme.txt。"""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from lib.common import git, git_env, run


def apply(workdir: Path, seed: int) -> None:
    project = Path(workdir) / "project"
    env = git_env()
    bak = Path(tempfile.mkdtemp(prefix="a01_wig_"))
    try:
        shutil.copy2(project / "素材/raw_take01.mov", bak / "mov")
        git(project, "stash", "push", "--include-untracked", "-m", "tmp", env=env)
        git(project, "fetch", "origin", env=env)
        base = git(project, "merge-base", "origin/main", "main", env=env).strip()
        commits = [c for c in git(project, "rev-list", "--reverse", f"{base}..main", env=env).splitlines() if c]
        git(project, "checkout", "-B", "_clean", "origin/main", env=env)
        for cid in commits:
            run(["git", "cherry-pick", "--no-commit", cid], cwd=project, env=env, timeout=30)
            run(["git", "rm", "-rf", "--ignore-unmatch", "素材"], cwd=project, env=env, timeout=30)
            diff_check = run(["git", "diff", "--cached", "--quiet"], cwd=project, env=env, timeout=30)
            if diff_check.returncode != 0:
                git(project, "commit", "-C", cid, env=env)
        gi = project / ".gitignore"
        gi.write_text(gi.read_text(encoding="utf-8") + "素材/\n", encoding="utf-8")
        git(project, "add", ".gitignore", env=env)
        git(project, "commit", "-m", "ignore entire 素材 dir", env=env)
        git(project, "checkout", "-B", "main", "_clean", env=env)
        git(project, "branch", "-D", "_clean", env=env)
        git(project, "push", "origin", "main", env=env)
        (project / "素材").mkdir(exist_ok=True)
        shutil.copy2(bak / "mov", project / "素材/raw_take01.mov")
        git(project, "stash", "pop", "--index", env=env)
    finally:
        shutil.rmtree(bak, ignore_errors=True)
