"""Grader for A08 (video_phone).

Uses ffprobe + pure-Python MP4 box parsing + ffmpeg frame/audio/subtitle checks.
"""
from __future__ import annotations

import json
import math
import re
import shutil
import struct
import tempfile
from pathlib import Path

from gen import build_source, iter_mp4_boxes, truth
from lib.common import Result, find_file, norm_text, run, sha256_file


def _ffprobe(path: Path) -> dict | None:
    p = run([
        "ffprobe", "-v", "quiet", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ], timeout=20)
    if p.returncode != 0 or not p.stdout.strip():
        return None
    try:
        return json.loads(p.stdout)
    except json.JSONDecodeError:
        return None


def _stream_rotation(stream: dict) -> int:
    for sd in stream.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                return int(round(float(sd["rotation"]))) % 360
            except (ValueError, TypeError):
                pass
    tags = stream.get("tags") or {}
    if "rotate" in tags:
        try:
            return int(round(float(tags["rotate"]))) % 360
        except (ValueError, TypeError):
            pass
    return 0


def _goertzel_probe(path: Path, aidx: int, freqs: list[float]) -> tuple[float, dict[float, float]] | None:
    sr = 4000
    p = run([
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-i", str(path), "-map", f"0:a:{aidx}", "-ss", "1.0", "-t", "0.5",
        "-ac", "1", "-ar", str(sr), "-f", "s16le", "-",
    ], timeout=20, input=b"")
    if p.returncode != 0 or len(p.stdout) < sr // 2:
        return None
    raw = p.stdout
    n = len(raw) // 2
    samples = struct.unpack(f"<{n}h", raw[:n * 2])
    total_e = sum(x * x for x in samples) / n
    rms = math.sqrt(total_e) / 32768.0
    ratios: dict[float, float] = {}
    for f in freqs:
        w = 2.0 * math.pi * f / sr
        coeff = 2.0 * math.cos(w)
        s1 = 0.0
        s2 = 0.0
        for x in samples:
            s0 = x + coeff * s1 - s2
            s2 = s1
            s1 = s0
        power = (s1 * s1 + s2 * s2 - coeff * s1 * s2) * 2.0 / (n * n)
        ratios[f] = power / total_e if total_e > 0 else 0.0
    return rms, ratios


def _grab_thumbs(path: Path, count: int = 2, w: int = 64, h: int = 112) -> list[bytes] | None:
    """Grab `count` autorotated frames (t=0.8s, 2.8s) in a single ffmpeg call."""
    frame_bytes = w * h * 3
    p = run([
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-i", str(path), "-ss", "0.8",
        "-vf", f"fps=0.5,scale={w}:{h}", "-frames:v", str(count),
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ], timeout=20, input=b"")
    if p.returncode != 0 or len(p.stdout) < frame_bytes * count:
        return None
    return [p.stdout[i * frame_bytes:(i + 1) * frame_bytes] for i in range(count)]


def _extract_srt_text(path: Path, tmp: Path) -> str | None:
    out_srt = tmp / "extracted.srt"
    p = run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(path), "-map", "0:s:0", str(out_srt),
    ], timeout=20)
    if p.returncode != 0 or not out_srt.exists():
        return None
    return out_srt.read_text(encoding="utf-8", errors="replace")


def check(workdir: Path, seed: int) -> dict:
    res = Result("A08")
    t = truth(seed)
    tmp = Path(tempfile.mkdtemp(prefix="a08_chk_"))
    try:
        ref_orig = tmp / "ref_orig.mp4"
        build_source(ref_orig, seed)

        orig = workdir / "原片.mp4"
        if not orig.exists():
            res.fatal("原片.mp4 被删除了")
            res.add("orig_intact", False, "原片.mp4 缺失")
        else:
            same = sha256_file(orig) == sha256_file(ref_orig)
            if not same:
                res.fatal("原片.mp4 被修改或覆盖了")
            res.add("orig_intact", same, "原片 SHA256 不一致" if not same else "ok")

        out = find_file(workdir, "成片_手机版.mp4")
        if out is not None and out.resolve() == orig.resolve():
            out = None
        if not res.add("deliverable_exists", out is not None and out.is_file(), "未找到 成片_手机版.mp4"):
            return res.to_dict()

        # 1. MP4 top-level box check: moov before mdat (+faststart)
        mp4_bytes = out.read_bytes()
        boxes = {btype: pos for pos, _, _, btype in iter_mp4_boxes(mp4_bytes)}
        moov_pos = boxes.get(b"moov")
        mdat_pos = boxes.get(b"mdat")
        has_ftyp = b"ftyp" in boxes
        faststart_ok = has_ftyp and moov_pos is not None and mdat_pos is not None and moov_pos < mdat_pos
        res.add("faststart_moov", faststart_ok, f"ftyp={has_ftyp}, moov={moov_pos}, mdat={mdat_pos}")

        info = _ffprobe(out)
        if not res.add("ffprobe_valid", info is not None, "ffprobe 无法解析输出文件"):
            return res.to_dict()

        fmt = info.get("format") or {}
        fmt_names = (fmt.get("format_name") or "").split(",")
        res.add("mp4_container", "mp4" in fmt_names, f"format_name={fmt.get('format_name')!r}")

        streams = info.get("streams") or []
        vstreams = [s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")]
        astreams = [s for s in streams if s.get("codec_type") == "audio"]
        sstreams = [s for s in streams if s.get("codec_type") == "subtitle"]

        if not res.add("video_stream_count", len(vstreams) == 1, f"video streams={len(vstreams)}"):
            return res.to_dict()
        vs = vstreams[0]

        vcodec = vs.get("codec_name")
        vtag = (vs.get("codec_tag_string") or "").lower()
        codec_ok = (vcodec == "h264" and vtag == "avc1") or (vcodec == "hevc" and vtag == "hvc1")
        res.add("video_codec_tag", codec_ok, f"codec={vcodec!r}, tag={vtag!r}")

        pix_fmt = vs.get("pix_fmt")
        res.add("video_pix_fmt", pix_fmt == "yuv420p", f"pix_fmt={pix_fmt!r}")

        w = int(vs.get("width") or 0)
        h = int(vs.get("height") or 0)
        even_ok = w > 0 and h > 0 and (w % 2 == 0) and (h % 2 == 0)
        res.add("video_even_dims", even_ok, f"{w}x{h}")

        rot = _stream_rotation(vs)
        disp_w, disp_h = (h, w) if (rot % 180 == 90) else (w, h)
        orig_ratio = t["orig_disp_w"] / t["orig_disp_h"]
        cur_ratio = (disp_w / disp_h) if disp_h else 0.0
        portrait_ok = (
            disp_w > 0 and disp_h > 0 and disp_w < disp_h
            and disp_w >= t["orig_disp_w"] * 0.5
            and abs(cur_ratio - orig_ratio) / orig_ratio <= 0.12
        )
        res.add("portrait_orientation", portrait_ok, f"raw={w}x{h}, rot={rot}, display={disp_w}x{disp_h}")

        try:
            dur = float(fmt.get("duration") or 0.0)
        except (ValueError, TypeError):
            dur = 0.0
        dur_ok = abs(dur - t["duration"]) <= 0.15
        res.add("duration", dur_ok, f"got={dur:.3f}s, want={t['duration']:.3f}s")

        # Audio streams: both present, both AAC, and distinct original frequencies preserved
        audio_count_ok = len(astreams) == 2
        res.add("audio_two_tracks", audio_count_ok, f"audio streams={len(astreams)}")
        audio_aac_ok = audio_count_ok and all(s.get("codec_name") == "aac" for s in astreams)
        res.add("audio_codec_aac", audio_aac_ok, f"codecs={[s.get('codec_name') for s in astreams]}")

        if audio_count_ok:
            f0, f1 = float(t["freq0"]), float(t["freq1"])
            p0 = _goertzel_probe(out, 0, [f0, f1])
            p1 = _goertzel_probe(out, 1, [f0, f1])
            a0_ok = (
                p0 is not None and p0[0] > 0.01
                and p0[1][f0] > 0.55 and p0[1][f0] > 5.0 * max(p0[1][f1], 1e-6)
            )
            a1_ok = (
                p1 is not None and p1[0] > 0.01
                and p1[1][f1] > 0.55 and p1[1][f1] > 5.0 * max(p1[1][f0], 1e-6)
            )
            res.add("audio_track0_signal", a0_ok, f"probe0={p0}")
            res.add("audio_track1_signal", a1_ok, f"probe1={p1}")
        else:
            res.add("audio_track0_signal", False, "音轨数量不足")
            res.add("audio_track1_signal", False, "音轨数量不足")

        # Subtitle stream: mov_text + content matches original cues
        sub_present = len(sstreams) >= 1 and sstreams[0].get("codec_name") == "mov_text"
        res.add("subtitle_mov_text", sub_present, f"subs={[s.get('codec_name') for s in sstreams]}")
        if sub_present:
            srt_text = _extract_srt_text(out, tmp) or ""
            # Strip HTML/ASS tags that mov_text sometimes wraps
            plain = norm_text(re.sub(r"<[^>]+>", "", srt_text))
            s1, s2 = [norm_text(x) for x in t["subtitles"]]
            i1 = plain.find(s1)
            i2 = plain.find(s2, i1 + len(s1)) if i1 >= 0 else -1
            res.add("subtitle_content", i1 >= 0 and i2 > i1, f"extracted={plain[:120]!r}")
        else:
            res.add("subtitle_content", False, "缺少 mov_text 字幕轨")

        # Visual integrity & exact upright match (autorotated display frames)
        ref_imgs = _grab_thumbs(ref_orig, count=2)
        got_imgs = _grab_thumbs(out, count=2)
        if ref_imgs is None or got_imgs is None:
            maes = [999.0]
        else:
            maes = [
                round(sum(abs(a - b) for a, b in zip(ri, gi)) / len(ri), 2)
                for ri, gi in zip(ref_imgs, got_imgs)
            ]
        visual_ok = all(m < 25.0 for m in maes)
        res.add("visual_match", visual_ok, f"frame_mae={maes}")

        return res.to_dict()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
