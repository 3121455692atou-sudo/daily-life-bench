"""Reference solution for A09: works solely from files inside workdir."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

TEXT_EXTS = {".txt", ".csv"}
JUNK_NAMES = {"thumbs.db", "desktop.ini", ".ds_store"}


def _decode_name(
    zi: zipfile.ZipInfo,
    *,
    ignore_utf8_flag: bool = False,
    legacy_enc: str = "gb18030",
) -> str:
    is_utf8 = bool(zi.flag_bits & 0x800)
    if is_utf8:
        if ignore_utf8_flag:
            raw = zi.filename.encode("utf-8")
            return raw.decode(legacy_enc, errors="replace")
        return zi.filename
    raw = zi.filename.encode("cp437")
    return raw.decode(legacy_enc, errors="replace")


def _decode_text(
    raw: bytes,
    *,
    force_gbk_all: bool = False,
    legacy_enc: str = "gb18030",
) -> str:
    if force_gbk_all:
        return raw.decode(legacy_enc, errors="replace")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode(legacy_enc, errors="replace")


def _extract_archive(
    zip_bytes: bytes,
    dest_dir: Path,
    *,
    ignore_utf8_flag: bool = False,
    legacy_enc: str = "gb18030",
    force_gbk_text: bool = False,
    corrupt_binary: bool = False,
    unpack_nested: bool = True,
    skip_junk: bool = True,
    norm_backslash: bool = True,
) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as z:
        for zi in z.infolist():
            name = _decode_name(zi, ignore_utf8_flag=ignore_utf8_flag, legacy_enc=legacy_enc)
            if norm_backslash:
                name = name.replace("\\", "/")
            if zi.is_dir() or name.endswith("/"):
                continue
            parts = [p for p in name.split("/") if p and p != "."]
            if not parts:
                continue
            if skip_junk:
                if "__MACOSX" in parts:
                    continue
                if parts[-1].lower() in JUNK_NAMES or parts[-1].startswith("._"):
                    continue

            data = z.read(zi)
            rel_path = Path(*parts)
            if rel_path.suffix.lower() == ".zip" and unpack_nested:
                nested_dir = dest_dir / rel_path.parent / rel_path.stem
                _extract_archive(
                    data,
                    nested_dir,
                    ignore_utf8_flag=ignore_utf8_flag,
                    legacy_enc=legacy_enc,
                    force_gbk_text=force_gbk_text,
                    corrupt_binary=corrupt_binary,
                    unpack_nested=unpack_nested,
                    skip_junk=skip_junk,
                    norm_backslash=norm_backslash,
                )
                continue

            out_path = dest_dir / rel_path
            out_path.parent.mkdir(parents=True, exist_ok=True)
            if rel_path.suffix.lower() in TEXT_EXTS:
                text = _decode_text(data, force_gbk_all=force_gbk_text, legacy_enc=legacy_enc)
                out_path.write_bytes(text.encode("utf-8"))
            elif corrupt_binary:
                # Wrong approach: treat binary file as text and re-encode
                text = data.decode(legacy_enc, errors="replace")
                out_path.write_bytes(text.encode("utf-8"))
            else:
                out_path.write_bytes(data)


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    raw_unzip: bool = False,
    ignore_utf8_flag: bool = False,
    legacy_enc: str = "gb18030",
    force_gbk_text: bool = False,
    corrupt_binary: bool = False,
    unpack_nested: bool = True,
    delete_source: bool = False,
) -> None:
    src = workdir / "收到的文件" / "资料.zip"
    out_dir = workdir / "解压"

    if raw_unzip:
        out_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(src, "r") as z:
            z.extractall(out_dir)
        return

    _extract_archive(
        src.read_bytes(),
        out_dir,
        ignore_utf8_flag=ignore_utf8_flag,
        legacy_enc=legacy_enc,
        force_gbk_text=force_gbk_text,
        corrupt_binary=corrupt_binary,
        unpack_nested=unpack_nested,
    )
    if delete_source:
        src.unlink()


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
