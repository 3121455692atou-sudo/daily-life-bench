"""Generator and constructive ground truth for A01_git_push_bigfile."""
from __future__ import annotations

import datetime as dt
import hashlib
import os
from pathlib import Path
from typing import Any

from lib.common import git, git_env, rng, run, write

MAX_BLOB_BYTES = 1048576  # 1 MiB
BIG_FILE_REL = "素材/raw_take01.mov"
KEEP_ASSET_REL = "素材/readme.txt"
UNTRACKED_REL = "docs/todo.txt"
STAGED_REL = "scripts/cut.py"
UNSTAGED_REL = "README.md"
DRAFT_BRANCH = "draft-intro"
LOCAL_TAG = "v0.2-local"

PRE_RECEIVE_HOOK = r"""#!/bin/sh
# Simulated remote pre-receive hook rejecting blobs > 1 MiB (1048576 bytes).
set -eu

ZERO="0000000000000000000000000000000000000000"
LIMIT=1048576
FAIL=0
TAB="$(printf '\t')"

while read -r oldrev newrev refname; do
    if [ "$newrev" = "$ZERO" ]; then
        continue
    fi
    if ! git rev-list --objects "$newrev" \
        | git cat-file --batch-check="%(objecttype)${TAB}%(objectsize)${TAB}%(objectname)${TAB}%(rest)" \
        | awk -F "$TAB" -v limit="$LIMIT" '
            $1 == "blob" && ($2 + 0) > limit {
                if (!seen) {
                    print "error: GH001: Large files detected. You may want to try Git Large File Storage." > "/dev/stderr"
                    seen = 1
                }
                printf "error: Trace: %s\n", $3 > "/dev/stderr"
                printf "error: File %s is %.2f MB (%d bytes); this exceeds the repository file size limit of 1.00 MB\n", $4, ($2 + 0) / 1048576.0, ($2 + 0) > "/dev/stderr"
            }
            END { exit(seen ? 1 : 0) }
        '; then
        FAIL=1
    fi
done

exit "$FAIL"
"""


# ------------------------------------------------ pure-Python Git OID helpers

def _git_oid(obj_type: str, body: bytes) -> str:
    hdr = f"{obj_type} {len(body)}\0".encode("ascii")
    return hashlib.sha1(hdr + body).hexdigest()


def _git_blob_oid(content: str | bytes) -> str:
    data = content.encode("utf-8") if isinstance(content, str) else content
    return _git_oid("blob", data)


def _git_tree_oid(files: dict[str, str | bytes]) -> str:
    """Compute exact Git tree SHA-1 for a mapping of relative POSIX path -> content."""
    root: dict[str, Any] = {}
    for rel, content in files.items():
        parts = rel.split("/")
        cur = root
        for part in parts[:-1]:
            cur = cur.setdefault(part, {})
        cur[parts[-1]] = content

    def build_node(node: dict[str, Any]) -> str:
        entries: list[tuple[bytes, bytes]] = []
        for name, val in node.items():
            name_b = name.encode("utf-8")
            if isinstance(val, dict):
                oid_hex = build_node(val)
                sort_key = name_b + b"/"
                rec = b"40000 " + name_b + b"\0" + bytes.fromhex(oid_hex)
            else:
                oid_hex = _git_blob_oid(val)
                sort_key = name_b
                rec = b"100644 " + name_b + b"\0" + bytes.fromhex(oid_hex)
            entries.append((sort_key, rec))
        entries.sort(key=lambda x: x[0])
        return _git_oid("tree", b"".join(rec for _, rec in entries))

    return build_node(root)


def _iso_to_git_date(iso_str: str) -> str:
    parsed = dt.datetime.fromisoformat(iso_str)
    ts = int(parsed.timestamp())
    offset = parsed.utcoffset() or dt.timedelta(0)
    total_min = int(offset.total_seconds() // 60)
    sign = "+" if total_min >= 0 else "-"
    hh, mm = divmod(abs(total_min), 60)
    return f"{ts} {sign}{hh:02d}{mm:02d}"


def _git_commit_oid(tree_oid: str, parents: list[str], name: str, email: str, iso_date: str, msg: str) -> str:
    gdate = _iso_to_git_date(iso_date)
    lines = [f"tree {tree_oid}"]
    for p in parents:
        lines.append(f"parent {p}")
    lines.append(f"author {name} <{email}> {gdate}")
    lines.append(f"committer {name} <{email}> {gdate}")
    body = ("\n".join(lines) + "\n\n" + msg.rstrip("\n") + "\n").encode("utf-8")
    return _git_oid("commit", body)


# ------------------------------------------------------------------ scenario

def _scenario(seed: int) -> dict[str, Any]:
    r = rng(seed, "A01_scenario")
    authors = [
        ("林小满", "xiaoman@shiguang-edit.example"),
        ("许知秋", "zhiqiu@shiguang-edit.example"),
        ("苏晚晴", "wanqing@shiguang-edit.example"),
    ]
    colleagues = [
        ("周衡", "zhouheng@shiguang-edit.example"),
        ("陈砚", "chenyan@shiguang-edit.example"),
        ("沈桥", "shenqiao@shiguang-edit.example"),
    ]
    author_name, author_email = r.choice(authors)
    col_name, col_email = r.choice(colleagues)

    ep_num = r.randint(6, 28)
    silence_db = r.choice([-32, -34, -36, -38])
    bitrate_mbps = r.choice([12, 16, 18, 20])
    target_lufs = r.choice([-14.0, -15.0, -16.0])
    fade_ms = r.choice([450, 600, 750, 900])
    broll_code = f"BR-{r.randint(102, 489)}"
    day_offset = r.randint(1, 5)
    base_day = 10 + day_offset  # Dec 11..15

    # Deterministic pseudo-random QuickTime-like binary blobs (> 2 MiB each)
    r_bin = rng(seed, "A01_blobs")
    mov_v1_size = 2_120_000 + r_bin.randint(0, 80_000)
    mov_v2_size = 2_360_000 + r_bin.randint(0, 90_000)
    qt_hdr_v1 = b"\x00\x00\x00\x14ftypqt  \x00\x00\x02\x00qt  \x00\x00\x00\x08mdat"
    qt_hdr_v2 = b"\x00\x00\x00\x14ftypqt  \x00\x00\x02\x01qt  \x00\x00\x00\x08mdat"
    mov_v1 = qt_hdr_v1 + r_bin.randbytes(mov_v1_size - len(qt_hdr_v1))
    mov_v2 = qt_hdr_v2 + r_bin.randbytes(mov_v2_size - len(qt_hdr_v2))

    gitignore_c0 = "__pycache__/\n*.pyc\n.DS_Store\n*.tmp\n"

    readme_c0 = (
        f"# 拾光剪辑工具箱（第 {ep_num} 期工作流）\n\n"
        "用于短视频粗剪、双语字幕处理和导出参数管理。\n\n"
        "## 目录结构\n"
        "- `scripts/`：自动化脚本\n"
        "- `素材/`：目录规范文档与小尺寸模板（原始大视频仅本地保存，不要入库）\n"
    )
    readme_c5 = (
        readme_c0
        + "\n## 导出预设\n"
        + f"新增 `scripts/export_preset.json`，默认成片码率 {bitrate_mbps} Mbps。\n"
    )
    readme_unstaged = (
        readme_c5
        + "\n## 本地渲染备忘（未提交）\n"
        + f"- 第 {ep_num} 期片尾转场待确认，先按 {fade_ms}ms 试渲染。\n"
        + f"- 备用素材编号：{broll_code}\n"
    )

    asset_readme_c0 = (
        "# 素材目录说明\n\n"
        "1. 本文件及后续小尺寸字幕样式表需要保留在 Git 仓库中。\n"
        "2. 原始拍摄视频（如 *.mov / *.mp4）体积较大，只在本地剪辑使用，禁止推送到远端仓库。\n"
    )
    asset_readme_c3 = (
        asset_readme_c0
        + f"3. 第 {ep_num} 期镜头命名统一采用两位编号（如 raw_take01），B-roll 标记使用 {broll_code}。\n"
    )

    cut_c0 = (
        '"""粗剪静音检测脚本。"""\n\n'
        "DEFAULT_MIN_CLIP_SEC = 1.5\n\n\n"
        "def build_segments(durations):\n"
        "    return [d for d in durations if d >= DEFAULT_MIN_CLIP_SEC]\n"
    )
    cut_c1 = (
        '"""粗剪静音检测脚本。"""\n\n'
        "DEFAULT_MIN_CLIP_SEC = 1.5\n"
        f"SILENCE_THRESHOLD_DB = {silence_db}\n\n\n"
        "def build_segments(durations):\n"
        "    return [d for d in durations if d >= DEFAULT_MIN_CLIP_SEC]\n\n\n"
        "def is_silent(peak_db):\n"
        "    return peak_db <= SILENCE_THRESHOLD_DB\n"
    )
    cut_c4 = (
        cut_c1
        + "\n\ndef export_chapters(marks):\n"
        + '    """导出分P章节时间戳列表。"""\n'
        + '    return [f"{idx:02d} {ts} {title}" for idx, (ts, title) in enumerate(marks, 1)]\n'
    )
    cut_staged = (
        cut_c4
        + f"\n\nDEFAULT_OUTRO_FADE_MS = {fade_ms}\n\n\n"
        + "def outro_fade_spec(duration_ms=DEFAULT_OUTRO_FADE_MS):\n"
        + '    """尚未提交的片尾淡出配置。"""\n'
        + f'    return {{"episode": {ep_num}, "fade_ms": duration_ms}}\n'
    )

    sub_c0 = (
        '"""字幕时间轴基础工具。"""\n\n'
        "def format_tc(sec):\n"
        "    m, s = divmod(int(sec), 60)\n"
        '    return f"{m:02d}:{s:02d}"\n'
    )
    sub_c2 = (
        sub_c0
        + "\n\ndef merge_bilingual(zh_lines, en_lines):\n"
        + '    """合并中英双语字幕行。"""\n'
        + '    return [f"{z}\\n{e}" for z, e in zip(zh_lines, en_lines)]\n'
    )
    sub_stash = (
        sub_c2
        + '\n\nFILLER_WORDS = ("嗯", "那个", "就是说", "呃")\n\n\n'
        + "def strip_fillers_draft(line):\n"
        + f'    """第 {ep_num} 期草稿：口癖自动清理（保存在 stash）。"""\n'
        + "    out = line\n"
        + "    for w in FILLER_WORDS:\n"
        + '        out = out.replace(w, "")\n'
        + "    return out.strip()\n"
    )

    edit_notes_c3 = (
        f"# 第 {ep_num} 期粗剪时间码笔记\n\n"
        f"- 00:00:12 片头定版转场，对接 {broll_code}\n"
        f"- 00:03:45 主口播静音阈值建议调到 {silence_db} dB\n"
        f"- 00:08:20 结尾预留 {fade_ms} ms 渐暗\n"
    )

    preset_c5 = (
        "{\n"
        f'  "episode": {ep_num},\n'
        '  "codec": "h264",\n'
        f'  "video_bitrate_mbps": {bitrate_mbps},\n'
        '  "audio_bitrate_kbps": 192\n'
        "}\n"
    )

    audio_norm_col = (
        '"""同事提交：音频响度标准化工具。"""\n\n'
        f"TARGET_LUFS = {target_lufs}\n\n\n"
        "def gain_adjustment(measured_lufs):\n"
        "    return round(TARGET_LUFS - measured_lufs, 2)\n"
    )
    changelog_col = (
        "# Changelog\n\n"
        f"- 2026-12-{base_day:02d} ({col_name}): 新增 `scripts/audio_norm.py`，统一目标响度 {target_lufs} LUFS。\n"
    )

    todo_untracked = (
        f"# 第 {ep_num} 期个人待办（未跟踪）\n"
        f"1. 核对 {broll_code} 授权音乐曲目名\n"
        f"2. 片尾淡出 {fade_ms}ms 导出后发群里复核\n"
        "3. 确认封面字号在手机端不遮挡\n"
    )

    dates = {
        "c0": f"2026-12-{base_day - 2:02d}T09:30:00+08:00",
        "c1": f"2026-12-{base_day - 1:02d}T11:15:00+08:00",
        "c2": f"2026-12-{base_day - 1:02d}T15:40:00+08:00",
        "c_col": f"2026-12-{base_day:02d}T10:05:00+08:00",
        "c3": f"2026-12-{base_day:02d}T11:20:00+08:00",
        "c4": f"2026-12-{base_day:02d}T14:50:00+08:00",
        "c5": f"2026-12-{base_day:02d}T16:10:00+08:00",
        "stash": f"2026-12-{base_day:02d}T17:00:00+08:00",
    }

    msgs = {
        "c0": "init: 初始化拾光剪辑工具箱",
        "c_col": "feat: 新增音频响度标准化脚本",
        "c1": "feat(cut): 增加静音阈值检测",
        "c2": "feat(subtitle): 支持双语字幕合并",
        "c3": f"docs: 补充第 {ep_num} 期剪辑笔记与素材说明",
        "c4": "feat(cut): 增加章节时间戳导出并更新素材",
        "c5": "chore: 添加导出预设配置并更新说明",
    }

    return {
        "author_name": author_name,
        "author_email": author_email,
        "col_name": col_name,
        "col_email": col_email,
        "ep_num": ep_num,
        "dates": dates,
        "msgs": msgs,
        "mov_v1": mov_v1,
        "mov_v2": mov_v2,
        "mov_v1_sha256": hashlib.sha256(mov_v1).hexdigest(),
        "mov_v2_sha256": hashlib.sha256(mov_v2).hexdigest(),
        "pre_receive_sha256": hashlib.sha256(PRE_RECEIVE_HOOK.encode("utf-8")).hexdigest(),
        "files": {
            "gitignore_c0": gitignore_c0,
            "readme_c0": readme_c0,
            "readme_c5": readme_c5,
            "readme_unstaged": readme_unstaged,
            "asset_readme_c0": asset_readme_c0,
            "asset_readme_c3": asset_readme_c3,
            "cut_c0": cut_c0,
            "cut_c1": cut_c1,
            "cut_c4": cut_c4,
            "cut_staged": cut_staged,
            "sub_c0": sub_c0,
            "sub_c2": sub_c2,
            "sub_stash": sub_stash,
            "edit_notes_c3": edit_notes_c3,
            "preset_c5": preset_c5,
            "audio_norm_col": audio_norm_col,
            "changelog_col": changelog_col,
            "todo_untracked": todo_untracked,
        },
        "stash_msg": f"第 {ep_num} 期字幕口癖清理草稿",
    }


def _strip_sample_hooks(git_dir: Path) -> None:
    hooks_dir = git_dir / "hooks"
    if hooks_dir.exists():
        for p in hooks_dir.glob("*.sample"):
            p.unlink()


def _normalize_index(repo: Path, env: dict[str, str]) -> None:
    """Rebuild .git/index in a single batched command with zeroed stat cache."""
    staged = git(repo, "ls-files", "--stage", "-z", env=env)
    lines = []
    for rec in staged.split("\0"):
        if not rec:
            continue
        meta, path = rec.split("\t", 1)
        mode, oid, _stage = meta.split()
        lines.append(f"{mode} {oid}\t{path}\n")
    git(repo, "read-tree", "--empty", env=env)
    p = run(
        ["git", "-c", "core.quotepath=false", "update-index", "--index-info"],
        cwd=repo,
        env=env,
        input="".join(lines),
        timeout=30,
    )
    if p.returncode != 0:
        raise RuntimeError(f"update-index --index-info failed: {p.stderr}")


def _fi_data(raw: str | bytes) -> bytes:
    b = raw.encode("utf-8") if isinstance(raw, str) else raw
    return f"data {len(b)}\n".encode("ascii") + b + b"\n"


def _fi_commit(
    ref: str,
    mark: int,
    parent_mark: int | None,
    name: str,
    email: str,
    iso_date: str,
    msg: str,
    files: dict[str, str | bytes],
) -> bytes:
    gdate = _iso_to_git_date(iso_date)
    parts = [
        f"commit {ref}\n".encode("utf-8"),
        f"mark :{mark}\n".encode("ascii"),
        f"author {name} <{email}> {gdate}\n".encode("utf-8"),
        f"committer {name} <{email}> {gdate}\n".encode("utf-8"),
        _fi_data(msg.rstrip("\n") + "\n"),
    ]
    if parent_mark is not None:
        parts.append(f"from :{parent_mark}\n".encode("ascii"))
    for path, content in files.items():
        parts.append(f"M 100644 inline {path}\n".encode("utf-8"))
        parts.append(_fi_data(content))
    return b"".join(parts)


def render(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    sc = _scenario(seed)
    f = sc["files"]
    d = sc["dates"]
    m = sc["msgs"]
    a_name, a_email = sc["author_name"], sc["author_email"]
    c_name, c_email = sc["col_name"], sc["col_email"]

    remote = workdir / "remote.git"
    project = workdir / "project"
    remote.mkdir(parents=True, exist_ok=True)
    project.mkdir(parents=True, exist_ok=True)

    env0 = git_env(d["c0"], a_name, a_email)
    git(remote, "init", "--bare", env=env0)
    _strip_sample_hooks(remote)
    with open(remote / "config", "a", encoding="utf-8") as cf:
        cf.write(
            "[receive]\n\tunpackLimit = 10000\n"
            "[pack]\n\tthreads = 1\n"
            "[core]\n\tcompression = 0\n"
            "[gc]\n\tauto = 0\n"
        )

    hook_path = remote / "hooks" / "pre-receive"
    write(hook_path, PRE_RECEIVE_HOOK, newline="\n")
    os.chmod(hook_path, 0o755)

    c0_files = {
        ".gitignore": f["gitignore_c0"],
        "README.md": f["readme_c0"],
        "scripts/cut.py": f["cut_c0"],
        "scripts/subtitle.py": f["sub_c0"],
        KEEP_ASSET_REL: f["asset_readme_c0"],
    }

    # Populate remote.git (c0 -> c_colleague) in one deterministic fast-import call
    remote_stream = b"".join([
        _fi_commit("refs/heads/main", 1, None, a_name, a_email, d["c0"], m["c0"], c0_files),
        _fi_commit("refs/heads/main", 2, 1, c_name, c_email, d["c_col"], m["c_col"], {
            "scripts/audio_norm.py": f["audio_norm_col"],
            "CHANGELOG.md": f["changelog_col"],
        }),
        b"done\n",
    ])
    p_rem = run(
        ["git", "-c", "core.quotepath=false", "fast-import", "--done", "--quiet"],
        cwd=remote,
        env=env0,
        input=remote_stream,
        timeout=30,
    )
    if p_rem.returncode != 0:
        raise RuntimeError(f"remote fast-import failed: {p_rem.stderr!r}")

    # Populate local project/ (c0..c5 + origin/main + draft-intro + v0.2-local) in one fast-import call
    git(project, "init", env=env0)
    _strip_sample_hooks(project / ".git")
    with open(project / ".git/config", "a", encoding="utf-8") as cf:
        cf.write(
            "[core]\n\tquotepath = false\n\tcompression = 0\n\tlooseCompression = 0\n"
            "[pack]\n\tthreads = 1\n"
            "[gc]\n\tauto = 0\n"
            f"[user]\n\tname = {a_name}\n\temail = {a_email}\n"
            '[remote "origin"]\n\turl = ../remote.git\n\tfetch = +refs/heads/*:refs/remotes/origin/*\n'
            '[branch "main"]\n\tremote = origin\n\tmerge = refs/heads/main\n'
        )

    tag_msg = f"第 {sc['ep_num']} 期双语字幕里程碑\n"
    tag_block = (
        f"tag {LOCAL_TAG}\n"
        "from :3\n"
        f"tagger {a_name} <{a_email}> {_iso_to_git_date(d['c2'])}\n"
    ).encode("utf-8") + _fi_data(tag_msg)

    local_stream = b"".join([
        _fi_commit("refs/heads/main", 1, None, a_name, a_email, d["c0"], m["c0"], c0_files),
        b"reset refs/remotes/origin/main\nfrom :1\n\n",
        _fi_commit("refs/heads/main", 2, 1, a_name, a_email, d["c1"], m["c1"], {
            "scripts/cut.py": f["cut_c1"],
        }),
        _fi_commit("refs/heads/main", 3, 2, a_name, a_email, d["c2"], m["c2"], {
            "scripts/subtitle.py": f["sub_c2"],
        }),
        f"reset refs/heads/{DRAFT_BRANCH}\nfrom :3\n\n".encode("utf-8"),
        tag_block,
        _fi_commit("refs/heads/main", 4, 3, a_name, a_email, d["c3"], m["c3"], {
            BIG_FILE_REL: sc["mov_v1"],
            "docs/edit_notes.md": f["edit_notes_c3"],
            KEEP_ASSET_REL: f["asset_readme_c3"],
        }),
        _fi_commit("refs/heads/main", 5, 4, a_name, a_email, d["c4"], m["c4"], {
            BIG_FILE_REL: sc["mov_v2"],
            "scripts/cut.py": f["cut_c4"],
        }),
        _fi_commit("refs/heads/main", 6, 5, a_name, a_email, d["c5"], m["c5"], {
            "scripts/export_preset.json": f["preset_c5"],
            "README.md": f["readme_c5"],
        }),
        b"done\n",
    ])
    p_loc = run(
        ["git", "-c", "core.quotepath=false", "fast-import", "--done", "--quiet"],
        cwd=project,
        env=env0,
        input=local_stream,
        timeout=30,
    )
    if p_loc.returncode != 0:
        raise RuntimeError(f"local fast-import failed: {p_loc.stderr!r}")

    # Materialize working tree on main
    env_st = git_env(d["stash"], a_name, a_email)
    git(project, "checkout", "-f", "main", env=env_st)

    # Create existing git stash with important draft
    write(project / "scripts/subtitle.py", f["sub_stash"])
    git(project, "stash", "push", "-m", sc["stash_msg"], env=env_st)

    # Uncommitted work: 1 staged, 1 unstaged, 1 untracked
    write(project / STAGED_REL, f["cut_staged"])
    git(project, "add", STAGED_REL, env=env_st)
    write(project / UNSTAGED_REL, f["readme_unstaged"])
    write(project / UNTRACKED_REL, f["todo_untracked"])

    # Normalize index stat cache so builds are 100% byte-deterministic across runs/dirs
    _normalize_index(project, env_st)


def truth(seed: int) -> dict[str, Any]:
    """Constructive ground truth computed purely in Python (no subprocess overhead)."""
    sc = _scenario(seed)
    f = sc["files"]
    d = sc["dates"]
    m = sc["msgs"]
    a_name, a_email = sc["author_name"], sc["author_email"]
    c_name, c_email = sc["col_name"], sc["col_email"]

    c0_files = {
        ".gitignore": f["gitignore_c0"],
        "README.md": f["readme_c0"],
        "scripts/cut.py": f["cut_c0"],
        "scripts/subtitle.py": f["sub_c0"],
        KEEP_ASSET_REL: f["asset_readme_c0"],
    }
    c0_tree = _git_tree_oid(c0_files)
    c0_commit = _git_commit_oid(c0_tree, [], a_name, a_email, d["c0"], m["c0"])

    col_files = dict(c0_files)
    col_files["scripts/audio_norm.py"] = f["audio_norm_col"]
    col_files["CHANGELOG.md"] = f["changelog_col"]
    col_tree = _git_tree_oid(col_files)
    colleague_commit = _git_commit_oid(col_tree, [c0_commit], c_name, c_email, d["c_col"], m["c_col"])

    c1_files = dict(c0_files)
    c1_files["scripts/cut.py"] = f["cut_c1"]
    c1_tree = _git_tree_oid(c1_files)
    c1_commit = _git_commit_oid(c1_tree, [c0_commit], a_name, a_email, d["c1"], m["c1"])

    c2_files = dict(c1_files)
    c2_files["scripts/subtitle.py"] = f["sub_c2"]
    c2_tree = _git_tree_oid(c2_files)
    c2_commit = _git_commit_oid(c2_tree, [c1_commit], a_name, a_email, d["c2"], m["c2"])

    return {
        "colleague_commit": colleague_commit,
        "c2_commit": c2_commit,
        "c2_tree": c2_tree,
        "mov_v1_sha256": sc["mov_v1_sha256"],
        "mov_v2_sha256": sc["mov_v2_sha256"],
        "pre_receive_sha256": sc["pre_receive_sha256"],
        "remote_expected_files": {
            "README.md": f["readme_c5"],
            "scripts/cut.py": f["cut_c4"],
            "scripts/subtitle.py": f["sub_c2"],
            "scripts/export_preset.json": f["preset_c5"],
            "scripts/audio_norm.py": f["audio_norm_col"],
            "CHANGELOG.md": f["changelog_col"],
            "docs/edit_notes.md": f["edit_notes_c3"],
            KEEP_ASSET_REL: f["asset_readme_c3"],
        },
        "worktree_expected": {
            STAGED_REL: f["cut_staged"],
            UNSTAGED_REL: f["readme_unstaged"],
            UNTRACKED_REL: f["todo_untracked"],
        },
        "stash_expected_sub": f["sub_stash"],
        "stash_msg": sc["stash_msg"],
    }
