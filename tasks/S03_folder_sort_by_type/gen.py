"""Generator for S03: organize cluttered desktop backup folder into 5 typed folders.

Truth is computed constructively from generated file descriptors.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import struct
import tarfile
import zipfile
import zlib
from pathlib import Path

from lib.common import rng, write
from lib.docx import P, write_docx
from lib.xlsx import Sheet, write_xlsx

CATEGORIES = ("文档", "图片", "表格", "压缩包", "其他")

EXT_MAP = {
    ".docx": "文档",
    ".pdf": "文档",
    ".txt": "文档",
    ".md": "文档",
    ".jpg": "图片",
    ".jpeg": "图片",
    ".png": "图片",
    ".webp": "图片",
    ".xlsx": "表格",
    ".csv": "表格",
    ".zip": "压缩包",
    ".tar.gz": "压缩包",
}

_JPEG_1X1_BODY = bytes.fromhex(
    "ffe000104a46494600010101004800480000"
    "ffdb0043000302020302020303030304030304050805050404050a070706080c0a0c0c0b0a0b0b0d0e12100d0e110e0b0b1016101113141515150c0f171816141812141514"
    "ffc0000b080001000101011100"
    "ffc40014000100000000000000000000000000000009"
    "ffc40014100100000000000000000000000000000000"
    "ffda0008010100003f00d2cf20ffd9"
)


def _category_for(filename: str) -> str:
    low = filename.lower()
    if low.endswith(".tar.gz"):
        return "压缩包"
    ext = Path(low).suffix
    return EXT_MAP.get(ext, "其他")


def _png_bytes(tag: str) -> bytes:
    def chunk(ct: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + ct + data + struct.pack(">I", zlib.crc32(ct + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\x40\x80\xc0", level=6)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"tEXt", b"Note\x00" + tag.encode("utf-8")) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _jpg_bytes(tag: str) -> bytes:
    payload = tag.encode("utf-8")
    return b"\xff\xd8\xff\xfe" + struct.pack(">H", len(payload) + 2) + payload + _JPEG_1X1_BODY


def _webp_bytes(tag: str) -> bytes:
    payload = tag.encode("utf-8")
    if len(payload) % 2 == 1:
        payload += b"\x00"
    vp8_chunk = b"VP8 " + struct.pack("<I", len(payload)) + payload
    return b"RIFF" + struct.pack("<I", 4 + len(vp8_chunk)) + b"WEBP" + vp8_chunk


def _pdf_bytes(tag: str) -> bytes:
    return (
        f"%PDF-1.4\n% {tag}\n"
        "1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        "2 0 obj << /Type /Pages /Kids [] /Count 0 >> endobj\n"
        "trailer << /Root 1 0 R >>\n%%EOF\n"
    ).encode("utf-8")


def _zip_bytes(tag: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zi = zipfile.ZipInfo("readme.txt", date_time=(2026, 5, 1, 10, 0, 0))
        zi.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(zi, f"Archive payload: {tag}\n".encode("utf-8"))
    return buf.getvalue()


def _targz_bytes(tag: str) -> bytes:
    tar_buf = io.BytesIO()
    data = f"TarGz payload: {tag}\n".encode("utf-8")
    with tarfile.open(fileobj=tar_buf, mode="w") as tf:
        ti = tarfile.TarInfo(name="info.txt")
        ti.size = len(data)
        ti.mtime = 1777600800
        ti.uid = 0
        ti.gid = 0
        ti.uname = ""
        ti.gname = ""
        tf.addfile(ti, io.BytesIO(data))
    gz_buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=gz_buf, mtime=0) as gz:
        gz.write(tar_buf.getvalue())
    return gz_buf.getvalue()


def _mp3_bytes(tag: str) -> bytes:
    payload = tag.encode("utf-8")
    return b"ID3\x03\x00\x00\x00\x00\x00\x10" + payload + b"\xff\xfb\x90\x00" + b"\x00" * 32


def _docx_bytes(tag: str) -> bytes:
    import tempfile
    with tempfile.TemporaryDirectory(prefix="s03_dx_") as td:
        p = Path(td) / "tmp.docx"
        write_docx(p, [P(["文档内容：" + tag])])
        return p.read_bytes()


def _xlsx_bytes(tag: str) -> bytes:
    import tempfile
    with tempfile.TemporaryDirectory(prefix="s03_xl_") as td:
        p = Path(td) / "tmp.xlsx"
        write_xlsx(p, [Sheet("数据", [["项目", "说明"], ["标识", tag]])])
        return p.read_bytes()


def _make_content(filename: str, tag: str) -> bytes:
    low = filename.lower()
    if low.endswith(".tar.gz"):
        return _targz_bytes(tag)
    ext = Path(low).suffix
    if ext == ".docx":
        return _docx_bytes(tag)
    if ext == ".xlsx":
        return _xlsx_bytes(tag)
    if ext == ".pdf":
        return _pdf_bytes(tag)
    if ext == ".png":
        return _png_bytes(tag)
    if ext in (".jpg", ".jpeg"):
        return _jpg_bytes(tag)
    if ext == ".webp":
        return _webp_bytes(tag)
    if ext == ".zip":
        return _zip_bytes(tag)
    if ext == ".mp3":
        return _mp3_bytes(tag)
    if ext == ".json":
        return (json.dumps({"file": filename, "tag": tag}, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if ext == ".csv":
        return f"名称,标识\n{filename},{tag}\n".encode("utf-8")
    if ext == ".md":
        return f"# {filename}\n\n内容标识：{tag}\n".encode("utf-8")
    return f"文件内容：{filename}\n标识：{tag}\n".encode("utf-8")


def _build_plan(seed: int) -> dict:
    r = rng(seed, "s03_files")
    quarter = r.choice(["Q1", "Q2", "Q3", "Q4"])
    year = r.choice(["2025", "2026"])

    # Colliding files: all start with 报/合/封 (Unicode & Pinyin < 项) so root < 项目资料/ < 项目资料_归档/
    # in EVERY ordering (Unicode, UTF-8, LC_ALL=C, zh_CN, os.walk top-down).
    colliding_specs = [
        ("报告.pdf", ["", "项目资料", "项目资料_归档"]),
        ("封面.png", ["", "项目资料"]),
        ("报价单.xlsx", ["", "项目资料_归档"]),
    ]
    if seed % 2 == 1:
        colliding_specs.append(("合同.docx", ["", "项目资料"]))

    # Non-colliding files across all 5 categories, including uppercase ext & .tar.gz
    root_unique = [
        f"年度总结_{year}.docx",
        f"宣传册_{quarter}.PDF",
        "待办事项.txt",
        f"团建合影_{year}.JPG",
        "产品海报.jpeg",
        "界面草图.webp",
        f"预算表_{quarter}.xlsx",
        f"销售明细_{quarter}.csv",
        f"设计素材_{quarter}.zip",
        f"系统备份_{year}.tar.gz",
        "播客录音.mp3",
        "应用配置.json",
    ]
    sub1_unique = [
        f"需求说明_{quarter}.docx",
        "架构图.png",
        f"客户名单_{quarter}.csv",
        f"脚本归档_{quarter}.tar.gz",
    ]
    sub2_unique = [
        f"复盘笔记_{year}.md",
        "展会照片.jpg",
        f"历史资料_{year}.zip",
        "运行日志.log",
    ]

    # Pick a seed-varying subset so total file count stays strictly in 27-30
    if r.random() < 0.5:
        root_unique.append("会议记录.md")
    if seed % 2 == 0 and r.random() < 0.5:
        sub1_unique.append("图标合集.webp")
    if seed % 2 == 0 and r.random() < 0.5:
        sub2_unique.append("背景音乐.mp3")

    entries: list[dict] = []
    for rel_dir, names in (("", root_unique), ("项目资料", sub1_unique), ("项目资料_归档", sub2_unique)):
        for name in names:
            rel_path = f"{rel_dir}/{name}" if rel_dir else name
            entries.append({"rel_path": rel_path, "name": name, "in_subdir": bool(rel_dir)})

    for name, dirs in colliding_specs:
        for rel_dir in dirs:
            rel_path = f"{rel_dir}/{name}" if rel_dir else name
            entries.append({"rel_path": rel_path, "name": name, "in_subdir": bool(rel_dir)})

    # Sort deterministically by POSIX relative path
    entries.sort(key=lambda e: e["rel_path"])

    # Assign unique content and SHA256
    for idx, e in enumerate(entries, start=1):
        tag = f"S03-seed{seed}-{idx:03d}-{e['rel_path']}"
        data = _make_content(e["name"], tag)
        e["data"] = data
        e["sha256"] = hashlib.sha256(data).hexdigest()
        e["category"] = _category_for(e["name"])

    # Compute constructive target paths (same-name files get _1, _2 before extension)
    seen_counts: dict[tuple[str, str], int] = {}
    dup_groups: dict[str, list[str]] = {}
    for e in entries:
        dup_groups.setdefault(e["name"], []).append(e["sha256"])

    expected: dict[str, str] = {}
    expected_cat_by_sha: dict[str, str] = {}
    for e in entries:
        cat = e["category"]
        name = e["name"]
        key = (cat, name.lower())
        cnt = seen_counts.get(key, 0)
        seen_counts[key] = cnt + 1
        if cnt == 0:
            target_name = name
        else:
            if name.lower().endswith(".tar.gz"):
                stem, ext = name[:-7], name[-7:]
            else:
                p = Path(name)
                stem, ext = p.stem, p.suffix
            target_name = f"{stem}_{cnt}{ext}"
        target_rel = f"{cat}/{target_name}"
        e["target_rel"] = target_rel
        expected[target_rel] = e["sha256"]
        expected_cat_by_sha[e["sha256"]] = cat

    return {
        "entries": entries,
        "orig_hashes": {e["rel_path"]: e["sha256"] for e in entries},
        "expected": expected,
        "expected_cat_by_sha": expected_cat_by_sha,
        "dup_groups": {k: v for k, v in dup_groups.items() if len(v) > 1},
        "subdir_unique_hashes": {
            e["sha256"] for e in entries if e["in_subdir"] and len(dup_groups[e["name"]]) == 1
        },
    }


def render(workdir: Path, seed: int) -> None:
    plan = _build_plan(seed)
    src = workdir / "桌面备份"
    src.mkdir(parents=True, exist_ok=True)
    for e in plan["entries"]:
        write(src / e["rel_path"], e["data"])


def truth(seed: int) -> dict:
    plan = _build_plan(seed)
    return {
        "orig_hashes": plan["orig_hashes"],
        "expected": plan["expected"],
        "expected_cat_by_sha": plan["expected_cat_by_sha"],
        "dup_groups": plan["dup_groups"],
        "subdir_unique_hashes": plan["subdir_unique_hashes"],
    }
