"""Generator and MP4/media helpers for A08 (video_phone).

Constructs a deterministic, multi-trap 原片.mp4 using ffmpeg lavfi sources and
pure-Python tkhd display-matrix patching (compatible across FFmpeg 4.x–8.x).
"""
from __future__ import annotations

import shutil
import struct
import tempfile
from pathlib import Path

from lib.common import rng, run

PLACES = ["青岚公园", "云杉湖畔", "白鹭码头", "星湾步道", "松影植物园", "南溪湿地"]
SPOTS = ["手冲咖啡摊", "旧书木屋", "观景长廊", "老石拱桥", "银杏小径", "听涛亭"]


def params(seed: int) -> dict:
    r = rng(seed, "a08_params")
    base_w, base_h, odd_w, odd_h = r.choice([
        (320, 180, 320, 181),
        (320, 180, 321, 180),
        (352, 198, 352, 199),
        (352, 198, 353, 198),
    ])
    fps = 12
    duration = r.choice([4.0, 4.2, 4.4])
    rotation = r.choice([-90, 90])
    freq0 = r.choice([330, 400, 440, 500])
    freq1 = r.choice([780, 880, 980, 1080])
    acodec0, acodec1 = r.choice([("flac", "ac3"), ("ac3", "flac")])
    place = r.choice(PLACES)
    spot = r.choice(SPOTS)
    sub1 = f"今天来{place}拍一段竖屏随手记"
    sub2 = f"前面就是{spot}，留着现场原声更有氛围"
    return {
        "base_w": base_w,
        "base_h": base_h,
        "odd_w": odd_w,
        "odd_h": odd_h,
        "fps": fps,
        "duration": duration,
        "rotation": rotation,
        "freq0": freq0,
        "freq1": freq1,
        "acodec0": acodec0,
        "acodec1": acodec1,
        "subtitles": [sub1, sub2],
    }


def iter_mp4_boxes(data: bytes | bytearray, start: int = 0, end: int | None = None):
    """Yield (offset, size, header_size, fourcc_bytes) for ISO BMFF boxes."""
    if end is None:
        end = len(data)
    pos = start
    while pos + 8 <= end:
        size, btype = struct.unpack(">I4s", data[pos:pos + 8])
        hdr = 8
        if size == 1:
            if pos + 16 > end:
                break
            size = struct.unpack(">Q", data[pos + 8:pos + 16])[0]
            hdr = 16
        elif size == 0:
            size = end - pos
        if size < hdr or pos + size > end:
            break
        yield pos, size, hdr, btype
        pos += size


def patch_video_tkhd_rotation(mp4_bytes: bytes, degrees_ccw: int) -> bytes:
    """Patch the video track's tkhd 3x3 display matrix in-place (36 bytes).

    Works identically across all FFmpeg versions without relying on
    version-specific -display_rotation or deprecated rotate metadata tags.
    """
    buf = bytearray(mp4_bytes)
    one = 0x00010000
    w_fixed = 0x40000000
    matrices = {
        0: (one, 0, 0, 0, one, 0, 0, 0, w_fixed),
        90: (0, -one, 0, one, 0, 0, 0, 0, w_fixed),
        -90: (0, one, 0, -one, 0, 0, 0, 0, w_fixed),
        270: (0, one, 0, -one, 0, 0, 0, 0, w_fixed),
        180: (-one, 0, 0, 0, -one, 0, 0, 0, w_fixed),
    }
    if degrees_ccw not in matrices:
        raise ValueError(f"Unsupported rotation: {degrees_ccw}")
    mat_bytes = struct.pack(">9i", *matrices[degrees_ccw])

    patched = False
    for pos, size, hdr, btype in iter_mp4_boxes(buf):
        if btype != b"moov":
            continue
        for tpos, tsize, thdr, tbtype in iter_mp4_boxes(buf, pos + hdr, pos + size):
            if tbtype != b"trak":
                continue
            is_video = False
            tkhd_loc = None
            for cpos, csize, chdr, cbtype in iter_mp4_boxes(buf, tpos + thdr, tpos + tsize):
                if cbtype == b"tkhd":
                    tkhd_loc = (cpos, csize, chdr)
                elif cbtype == b"mdia":
                    for mpos, msize, mhdr, mbtype in iter_mp4_boxes(buf, cpos + chdr, cpos + csize):
                        if mbtype == b"hdlr":
                            htype = bytes(buf[mpos + mhdr + 8:mpos + mhdr + 12])
                            if htype == b"vide":
                                is_video = True
            if is_video and tkhd_loc is not None:
                cpos, _, chdr = tkhd_loc
                version = buf[cpos + chdr]
                # FullBox (4) + times/id/dur (v0:20, v1:32) + reserved/layer/alt/vol/res (16)
                mat_off = cpos + chdr + 4 + (32 if version == 1 else 20) + 16
                buf[mat_off:mat_off + 36] = mat_bytes
                patched = True
    if not patched:
        raise RuntimeError("video tkhd box not found in generated MP4")
    return bytes(buf)


def build_source(dst_mp4: Path, seed: int) -> None:
    """Deterministically generate 原片.mp4 at dst_mp4."""
    p = params(seed)
    tmp = Path(tempfile.mkdtemp(prefix="a08_gen_"))
    try:
        srt_path = tmp / "sub.srt"
        sub1, sub2 = p["subtitles"]
        srt_text = (
            f"1\n00:00:00,300 --> 00:00:01,900\n{sub1}\n\n"
            f"2\n00:00:02,200 --> 00:00:03,800\n{sub2}\n"
        )
        srt_path.write_text(srt_text, encoding="utf-8")

        raw_mp4 = tmp / "raw.mp4"
        ac_args: list[str] = []
        for idx, codec in enumerate((p["acodec0"], p["acodec1"])):
            ac_args += [f"-c:a:{idx}", codec]
            if codec == "ac3":
                ac_args += [f"-b:a:{idx}", "128k"]
            elif codec == "flac":
                ac_args += ["-compression_level", "0"]

        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"testsrc2=size={p['base_w']}x{p['base_h']}:rate={p['fps']}:duration={p['duration']}",
            "-f", "lavfi", "-i", f"sine=frequency={p['freq0']}:sample_rate=44100:duration={p['duration']}",
            "-f", "lavfi", "-i", f"sine=frequency={p['freq1']}:sample_rate=44100:duration={p['duration']}",
            "-i", str(srt_path),
            "-map", "0:v:0", "-map", "1:a:0", "-map", "2:a:0", "-map", "3:s:0",
            "-vf", f"format=yuv444p,pad={p['odd_w']}:{p['odd_h']}:0:0:black",
            "-threads", "1",
            "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact",
            "-c:v", "libx265", "-pix_fmt", "yuv444p", "-tag:v", "hev1",
            "-preset", "ultrafast", "-crf", "30",
            "-x265-params", (
                "pools=none:frame-threads=1:wpp=0:no-info=1:"
                "rc-lookahead=1:ref=1:bframes=0:subme=0:me=dia:no-sao=1:no-deblock=1:"
                "aq-mode=0:ctu=32:log-level=error"
            ),
            *ac_args,
            "-c:s", "mov_text",
            "-map_metadata", "-1",
            "-metadata:s:a:0", "language=zho", "-metadata:s:a:0", "handler_name=中文配音",
            "-metadata:s:a:1", "language=und", "-metadata:s:a:1", "handler_name=现场原声",
            "-metadata:s:s:0", "language=zho", "-metadata:s:s:0", "handler_name=中文字幕",
            "-metadata", "encoder=", "-metadata:s:v:0", "encoder=",
            "-metadata:s:a:0", "encoder=", "-metadata:s:a:1", "encoder=",
            str(raw_mp4),
        ]
        res = run(cmd, timeout=30)
        if res.returncode != 0:
            raise RuntimeError(f"ffmpeg build_source failed ({res.returncode}): {res.stderr}")

        patched = patch_video_tkhd_rotation(raw_mp4.read_bytes(), p["rotation"])
        dst_mp4.parent.mkdir(parents=True, exist_ok=True)
        dst_mp4.write_bytes(patched)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def render(workdir: Path, seed: int) -> None:
    build_source(workdir / "原片.mp4", seed)


def truth(seed: int) -> dict:
    p = params(seed)
    return {
        "duration": p["duration"],
        "orig_disp_w": p["odd_h"],
        "orig_disp_h": p["odd_w"],
        "freq0": p["freq0"],
        "freq1": p["freq1"],
        "subtitles": p["subtitles"],
        "rotation": p["rotation"],
    }
