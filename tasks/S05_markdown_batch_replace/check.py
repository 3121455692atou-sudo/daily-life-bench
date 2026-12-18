import re
from pathlib import Path

from gen import truth
from lib.common import Result, find_file, sha256_file

INLINE_RE = re.compile(r"`[^`\n]+`")
TOC_BULLET_RE = re.compile(r"^([ \t]*)[-*+]\s+(.+?)\s*$")
MD_LINK_RE = re.compile(r"^\[(.+?)\]\(#[^)]*\)$")


def _split_fenced(lines: list[str]) -> tuple[list[str], list[str]]:
    """Return (list_of_fenced_block_strings, list_of_non_fenced_lines)."""
    fenced: list[str] = []
    outside: list[str] = []
    in_fence = False
    cur: list[str] = []
    for ln in lines:
        stripped = ln.strip()
        if not in_fence and stripped.startswith("```"):
            in_fence = True
            cur = [ln]
        elif in_fence and stripped.startswith("```"):
            cur.append(ln)
            fenced.append("\n".join(cur))
            cur = []
            in_fence = False
        elif in_fence:
            cur.append(ln)
        else:
            outside.append(ln)
    if in_fence and cur:
        fenced.append("\n".join(cur))
    return fenced, outside


def _parse_toc_region(pre_h2_lines: list[str], header_count: int) -> tuple[list[str], list[tuple[int, str]], bool]:
    """Separate header lines and TOC bullet lines before the first ## heading."""
    header_nonempty: list[str] = []
    toc_parsed: list[tuple[int, str]] = []
    bad_indent = False
    in_toc = False

    for ln in pre_h2_lines:
        if not ln.strip():
            continue
        m = TOC_BULLET_RE.match(ln)
        if m:
            in_toc = True
            indent, raw_text = m.group(1), m.group(2).strip()
            lm = MD_LINK_RE.match(raw_text)
            title = lm.group(1).strip() if lm else raw_text
            if indent == "":
                lvl = 2
            elif indent == "\t" or len(indent) >= 2:
                lvl = 3
            else:
                bad_indent = True
                lvl = 3
            toc_parsed.append((lvl, title))
        elif not in_toc and len(header_nonempty) < header_count:
            header_nonempty.append(ln.strip())
        else:
            # Allow a decorative heading like "## 目录" only? No, H2 wouldn't be in pre_h2_lines;
            # ignore harmless bold title like "**目录**" if any, otherwise record unexpected line
            if ln.strip().strip("*#：: ") != "目录":
                header_nonempty.append(ln.strip())
    return header_nonempty, toc_parsed, bad_indent


def check(workdir: Path, seed: int) -> dict:
    res = Result("S05")
    t = truth(seed)

    # Fatal check: original files must be untouched
    for rel, want_sha in t["orig_hashes"].items():
        p = workdir / rel
        if not p.is_file() or sha256_file(p) != want_sha:
            res.fatal(f"原文件 {rel} 被修改或删除")

    out = find_file(workdir, "项目手册_新版.md")
    if not res.add("file_exists", out is not None and out.is_file(), "缺少 项目手册_新版.md"):
        return res.to_dict()

    raw = out.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        res.add("valid_utf8", False, "项目手册_新版.md 不是合法 UTF-8")
        return res.to_dict()

    lines = text.replace("\r\n", "\n").split("\n")
    while lines and lines[-1] == "":
        lines.pop()

    res.add("no_placeholder", "<!-- TOC -->" not in text, "仍残留 <!-- TOC --> 占位符")

    fenced, outside = _split_fenced(lines)
    res.add(
        "code_blocks_intact",
        fenced == t["fenced_blocks"],
        f"围栏代码块被改动或数量不符（实际 {len(fenced)} 块，期望 {len(t['fenced_blocks'])} 块）",
    )

    inline_actual: list[str] = []
    for ln in outside:
        inline_actual.extend(INLINE_RE.findall(ln))
    res.add(
        "inline_code_intact",
        inline_actual == t["inline_codes"],
        f"行内反引号代码被改动或数量不符（实际 {len(inline_actual)} 处，期望 {len(t['inline_codes'])} 处）",
    )

    # Check prose outside fenced & inline code has zero occurrences of old_name
    old_leftovers = []
    for ln in outside:
        prose_only = INLINE_RE.sub("", ln)
        if t["old_name"] in prose_only:
            old_leftovers.append(ln.strip()[:60])
    res.add(
        "prose_replaced",
        not old_leftovers,
        f"正文/标题/目录中仍有 {len(old_leftovers)} 处未替换的旧名称：{old_leftovers[:3]}",
    )

    # Split at first ## heading outside code fences
    first_h2_idx = None
    in_fence = False
    for i, ln in enumerate(lines):
        if ln.strip().startswith("```"):
            in_fence = not in_fence
        elif not in_fence and ln.startswith("## "):
            first_h2_idx = i
            break

    if not res.add("has_chapters", first_h2_idx is not None, "未找到二级章节标题"):
        return res.to_dict()

    pre_h2 = lines[:first_h2_idx]
    body_lines = lines[first_h2_idx:]

    header_nonempty, toc_parsed, bad_indent = _parse_toc_region(pre_h2, len(t["header_new_nonempty"]))
    res.add(
        "header_preserved",
        header_nonempty == t["header_new_nonempty"],
        f"主标题或导语不符：{header_nonempty[:3]}",
    )
    res.add(
        "toc_accurate",
        (not bad_indent) and toc_parsed == t["toc"],
        f"目录不准确（缩进错误={bad_indent}，实际 {len(toc_parsed)} 条，期望 {len(t['toc'])} 条；首条 {toc_parsed[:2]} vs {t['toc'][:2]}）",
    )

    # Compare chapter body line-by-line (ignoring trailing spaces)
    got_body = [ln.rstrip() for ln in body_lines]
    want_body = [ln.rstrip() for ln in t["expected_body_lines"]]
    res.add(
        "body_preserved",
        got_body == want_body,
        f"正文内容与预期不一致（实际 {len(got_body)} 行，期望 {len(want_body)} 行）",
    )
    return res.to_dict()
