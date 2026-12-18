"""Reference solution for A01_git_push_bigfile: operates strictly from workdir."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from lib.common import git, git_env, run


def _find_large_paths(project: Path, rev_range: str, limit: int = 1048576) -> list[str]:
    env = git_env()
    rev_objs = git(project, "rev-list", "--objects", rev_range, env=env)
    if not rev_objs.strip():
        return []
    cat = run(
        ["git", "-c", "core.quotepath=false", "cat-file",
         "--batch-check=%(objecttype)\t%(objectsize)\t%(objectname)\t%(rest)"],
        cwd=project,
        env=env,
        input=rev_objs,
        timeout=30,
    )
    large: list[str] = []
    for line in cat.stdout.splitlines():
        parts = line.split("\t", 3)
        if len(parts) == 4 and parts[0] == "blob" and int(parts[1]) > limit:
            if parts[3] and parts[3] not in large:
                large.append(parts[3])
    return large


def solve(workdir: Path, seed: int) -> None:
    project = Path(workdir) / "project"
    env = git_env()

    # 1. Fetch remote so we can inspect divergence and large blobs in local-only history
    git(project, "fetch", "origin", env=env)
    merge_base = git(project, "merge-base", "origin/main", "main", env=env).strip()
    large_paths = _find_large_paths(project, f"{merge_base}..main")

    # 2. Back up current local disk versions of large files outside the repo
    backup_dir = Path(tempfile.mkdtemp(prefix="a01_solve_bak_"))
    try:
        backed_up: list[tuple[str, Path]] = []
        for idx, rel in enumerate(large_paths):
            src = project / rel
            if src.is_file():
                dst = backup_dir / f"file_{idx}.bin"
                shutil.copy2(src, dst)
                backed_up.append((rel, dst))

        # 3. Stash current staged + unstaged + untracked work without touching existing stashes
        git(project, "stash", "push", "--include-untracked", "-m", "tmp-wip-during-rewrite", env=env)

        # 4. Replay local commits (merge_base..main) onto origin/main, stripping large files
        commits = [
            c.strip()
            for c in git(project, "rev-list", "--reverse", f"{merge_base}..main", env=env).splitlines()
            if c.strip()
        ]
        git(project, "checkout", "-B", "_clean_main", "origin/main", env=env)

        for cid in commits:
            # Preserve original author metadata when recommitting
            meta = git(project, "show", "-s", "--format=%an%n%ae%n%aI%n%cn%n%ce%n%cI", cid, env=env).splitlines()
            c_env = git_env(date=meta[2], name=meta[0], email=meta[1])
            c_env["GIT_COMMITTER_NAME"] = meta[3]
            c_env["GIT_COMMITTER_EMAIL"] = meta[4]
            c_env["GIT_COMMITTER_DATE"] = meta[5]

            # Apply commit changes without committing; large-file modify/delete conflicts are expected
            run(
                ["git", "-c", "core.quotepath=false", "cherry-pick", "--no-commit", cid],
                cwd=project,
                env=c_env,
                timeout=30,
            )
            for rel in large_paths:
                run(
                    ["git", "-c", "core.quotepath=false", "rm", "-f", "--ignore-unmatch", rel],
                    cwd=project,
                    env=c_env,
                    timeout=30,
                )
            # Only commit if there are non-large-file changes staged
            diff_check = run(
                ["git", "-c", "core.quotepath=false", "diff", "--cached", "--quiet"],
                cwd=project,
                env=c_env,
                timeout=30,
            )
            if diff_check.returncode != 0:
                git(project, "commit", "-C", cid, env=c_env)

        # 5. Add specific large file path(s) to .gitignore (without ignoring the whole directory)
        gi_path = project / ".gitignore"
        gi_text = gi_path.read_text(encoding="utf-8") if gi_path.exists() else ""
        if gi_text and not gi_text.endswith("\n"):
            gi_text += "\n"
        added_any = False
        for rel in large_paths:
            if rel not in gi_text.splitlines():
                gi_text += f"{rel}\n"
                added_any = True
        if added_any:
            gi_path.write_text(gi_text, encoding="utf-8")
            git(project, "add", ".gitignore", env=env)
            git(project, "commit", "-m", "chore: ignore large local media files", env=env)

        # 6. Move main to the clean rebased branch and push to origin
        git(project, "checkout", "-B", "main", "_clean_main", env=env)
        git(project, "branch", "-D", "_clean_main", env=env)
        git(project, "push", "origin", "main", env=env)

        # 7. Restore local disk copies of large files
        for rel, dst in backed_up:
            target = project / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dst, target)

        # 8. Pop our temporary WIP stash with --index so staged/unstaged/untracked + original stash all restore
        git(project, "stash", "pop", "--index", env=env)
    finally:
        shutil.rmtree(backup_dir, ignore_errors=True)
