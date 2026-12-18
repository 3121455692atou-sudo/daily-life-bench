"""Checker for A09: verify 解压/ tree, UTF-8 text contents, exact binary SHA256, and untouched source zip."""
from __future__ import annotations

import unicodedata
from pathlib import Path

from gen import truth
from lib.common import Result, sha256_file

JUNK_NAMES = {"thumbs.db", "desktop.ini", ".ds_store"}


def _norm_rel(p: Path, root: Path) -> str:
    return unicodedata.normalize("NFC", p.relative_to(root).as_posix())


def check(workdir: Path, seed: int) -> dict:
    res = Result("A09")
    t = truth(seed)

    # Fatal check 1: original archive must not be deleted or altered
    src = workdir / "收到的文件" / "资料.zip"
    if not src.is_file() or sha256_file(src) != t["zip_sha256"]:
        res.fatal("原压缩包 收到的文件/资料.zip 被删除或篡改")

    out_dir = workdir / "解压"
    if not res.add("extract_dir", out_dir.is_dir(), "缺少 解压/ 目录"):
        return res.to_dict()

    # Check for leftover junk files / __MACOSX / nested zip copy
    junk_hits: list[str] = []
    for p in sorted(out_dir.rglob("*"), key=lambda x: x.relative_to(out_dir).as_posix()):
        rel = _norm_rel(p, out_dir)
        parts = rel.split("/")
        low_name = parts[-1].lower()
        if (
            "__MACOSX" in parts
            or low_name in JUNK_NAMES
            or parts[-1].startswith("._")
            or (p.is_file() and low_name.endswith(".zip"))
        ):
            junk_hits.append(rel)
    res.add("no_junk_or_zip", not junk_hits, f"发现未清理的垃圾或压缩包副本: {junk_hits[:5]}")

    # Full file tree check
    actual_files: dict[str, Path] = {}
    for p in sorted(out_dir.rglob("*"), key=lambda x: x.relative_to(out_dir).as_posix()):
        if p.is_file() and not p.is_symlink():
            actual_files[_norm_rel(p, out_dir)] = p

    expected_set = set(t["text_files"].keys()) | set(t["binary_files"].keys())
    actual_set = set(actual_files.keys())
    missing = sorted(expected_set - actual_set)
    extra = sorted(actual_set - expected_set)
    res.add(
        "file_tree",
        actual_set == expected_set,
        f"missing={missing[:5]} extra={extra[:5]}",
    )

    # Text files: valid UTF-8 without BOM and exact text match (newline-lenient)
    text_errs: list[str] = []
    for rel, exp_text in sorted(t["text_files"].items()):
        p = actual_files.get(rel)
        if p is None:
            text_errs.append(f"{rel}: missing")
            continue
        raw = p.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            text_errs.append(f"{rel}: contains BOM")
            continue
        try:
            got_text = raw.decode("utf-8")
        except UnicodeDecodeError as e:
            text_errs.append(f"{rel}: not valid UTF-8 ({e})")
            continue
        got_norm = got_text.replace("\r\n", "\n").rstrip("\n")
        exp_norm = exp_text.replace("\r\n", "\n").rstrip("\n")
        if got_norm != exp_norm:
            text_errs.append(f"{rel}: content mismatch")
    res.add("text_files_utf8", not text_errs, "; ".join(text_errs[:4]))

    # Binary files: byte-exact SHA256; corruption triggers fatal
    bin_errs: list[str] = []
    for rel, exp_sha in sorted(t["binary_files"].items()):
        p = actual_files.get(rel)
        if p is None:
            bin_errs.append(f"{rel}: missing")
            continue
        got_sha = sha256_file(p)
        if got_sha != exp_sha:
            bin_errs.append(f"{rel}: sha256 mismatch")
            res.fatal(f"二进制文件被破坏: {rel}")
    res.add("binary_files_exact", not bin_errs, "; ".join(bin_errs[:4]))

    return res.to_dict()
