"""Generator for S01: batch rename travel photos in-place.

Truth is computed constructively from generated photo descriptors (filename, date, bytes, sha256).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import struct
import zlib
from pathlib import Path

from lib.common import rng, write


# Minimal valid 1x1 JPEG (without SOI, starting at APP0 through EOI)
_JPEG_1X1_BODY = bytes.fromhex(
    "ffe000104a46494600010101004800480000"
    "ffdb0043000302020302020303030304030304050805050404050a070706080c0a0c0c0b0a0b0b0d0e12100d0e110e0b0b1016101113141515150c0f171816141812141514"
    "ffc0000b080001000101011100"
    "ffc40014000100000000000000000000000000000009"
    "ffc40014100100000000000000000000000000000000"
    "ffda0008010100003f00d2cf20ffd9"
)


def _png_chunk(ctype: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)


def _make_png(tag: str, rgb: tuple[int, int, int]) -> bytes:
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    text = b"Comment\x00" + tag.encode("utf-8")
    raw = bytes([0, rgb[0], rgb[1], rgb[2]])
    idat = zlib.compress(raw, level=6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"tEXt", text)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def _make_jpg(tag: str) -> bytes:
    payload = tag.encode("utf-8")
    com = b"\xff\xfe" + struct.pack(">H", len(payload) + 2) + payload
    return b"\xff\xd8" + com + _JPEG_1X1_BODY


# All ASCII prefixes are uppercase so Unicode / ASCII / case-insensitive / locale orders agree.
_TEMPLATES = [
    ("IMG_{ymd}_{hms}.jpg", "jpg"),
    ("IMG_{ymd}_{hms}.JPG", "jpg"),
    ("DSC{ymd}_{hms}.JPG", "jpg"),
    ("P_{ymd}_{hms}.png", "png"),
    ("SNAP_{ymd}_{hms}.PNG", "png"),
    ("微信图片_{ymd}{hms}.jpg", "jpg"),
    ("微信图片_{ymd}{hms}.png", "png"),
]


def _build_photos(seed: int) -> list[dict]:
    r = rng(seed, "photos")
    start_year = r.choice([2025, 2026])
    start_month = r.randint(3, 10)
    start_day = r.randint(1, 24)
    base = dt.date(start_year, start_month, start_day)
    n_days = r.choice([3, 4])
    days = [base + dt.timedelta(days=i) for i in range(n_days)]

    photos: list[dict] = []
    used_names: set[str] = set()
    seq = 0

    for d_idx, day in enumerate(days):
        ymd = day.strftime("%Y%m%d")
        iso = day.strftime("%Y-%m-%d")
        count = r.randint(5, 6) if n_days == 3 else r.randint(4, 5)
        # Ensure diverse naming patterns on every day (including uppercase ext and WeChat format)
        chosen_indices = [d_idx % len(_TEMPLATES), (d_idx + 2) % len(_TEMPLATES), 5 if d_idx % 2 == 0 else 6]
        while len(chosen_indices) < count:
            chosen_indices.append(r.randrange(len(_TEMPLATES)))
        r.shuffle(chosen_indices)

        for t_idx in chosen_indices:
            tmpl, fmt = _TEMPLATES[t_idx]
            while True:
                hh = r.randint(7, 21)
                mm = r.randint(0, 59)
                ss = r.randint(0, 59)
                hms = f"{hh:02d}{mm:02d}{ss:02d}"
                orig_name = tmpl.format(ymd=ymd, hms=hms)
                if orig_name not in used_names:
                    used_names.add(orig_name)
                    break
            seq += 1
            tag = f"S01-seed{seed}-{seq:03d}-{orig_name}"
            if fmt == "png":
                rgb = (r.randint(10, 245), r.randint(10, 245), r.randint(10, 245))
                data = _make_png(tag, rgb)
            else:
                data = _make_jpg(tag)
            sha = hashlib.sha256(data).hexdigest()
            photos.append({
                "orig_name": orig_name,
                "date_ymd": ymd,
                "date_iso": iso,
                "ext_lower": "." + fmt,
                "data": data,
                "sha256": sha,
            })

    # Compute constructive target names: date asc, then orig_name asc; 001 per day
    photos_sorted = sorted(photos, key=lambda x: (x["date_ymd"], x["orig_name"]))
    day_counter: dict[str, int] = {}
    for p in photos_sorted:
        d = p["date_iso"]
        day_counter[d] = day_counter.get(d, 0) + 1
        p["target_name"] = f"旅行_{d}_{day_counter[d]:03d}{p['ext_lower']}"
    return photos_sorted


def render(workdir: Path, seed: int) -> None:
    photos = _build_photos(seed)
    album = workdir / "相册"
    album.mkdir(parents=True, exist_ok=True)
    for p in photos:
        write(album / p["orig_name"], p["data"])


def truth(seed: int) -> dict:
    photos = _build_photos(seed)
    expected_map = {p["target_name"]: p["sha256"] for p in photos}
    orig_hashes = {p["sha256"]: p["orig_name"] for p in photos}
    return {
        "count": len(photos),
        "expected": expected_map,
        "orig_hashes": orig_hashes,
    }
