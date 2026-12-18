"""Grader for X11 (video_carousel_icon_chaos)."""
from __future__ import annotations

import array
import hashlib
import json
import math
import re
from pathlib import Path

from gen import (
    FPS,
    H,
    ITEMS,
    N_FRAMES,
    PASS_FREQ_HZ,
    REJECT_FREQ_HZ,
    SOP_NAME,
    SR,
    VIDEO_NAME,
    W,
    render_frames,
    sop_content,
    spec,
    truth,
)
from lib.common import Result, find_file, labeled_value, norm_text, numbers_in, read_text_any, run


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


def _grab_frames(path: Path, indices: list[int]) -> tuple[list[bytes] | None, str]:
    expr = "+".join("eq(n\\," + str(i) + ")" for i in indices)
    frame_bytes = W * H * 3
    p = run([
        "ffmpeg", "-hide_banner", "-v", "error",
        "-i", str(path),
        "-vf", f"select={expr}",
        "-vsync", "0",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ], timeout=25, input=b"")
    err_txt = p.stderr.decode("utf-8", errors="replace").strip() if isinstance(p.stderr, bytes) else (p.stderr or "").strip()
    if p.returncode != 0 or len(p.stdout) < frame_bytes * len(indices):
        return None, err_txt
    return [p.stdout[k * frame_bytes:(k + 1) * frame_bytes] for k in range(len(indices))], err_txt


def _goertzel_amp(samples: array.array, i0: int, n: int, sr: int, freq: float) -> float:
    k = int(round(n * freq / sr))
    w = 2.0 * math.pi * k / n
    coeff = 2.0 * math.cos(w)
    s0 = s1 = s2 = 0.0
    for idx in range(i0, i0 + n):
        s0 = samples[idx] + coeff * s1 - s2
        s2 = s1
        s1 = s0
    power = s1 * s1 + s2 * s2 - coeff * s1 * s2
    return math.sqrt(max(0.0, power)) / max(1, n)


def _verify_originals(workdir: Path, seed: int, res: Result) -> None:
    s = spec(seed)
    sop_p = workdir / SOP_NAME
    want_sop = sop_content(seed).encode("utf-8")
    if not sop_p.is_file():
        res.fatal(f"{SOP_NAME} 被删除了")
        res.add("sop_intact", False, f"缺失 {SOP_NAME}")
    else:
        same_sop = hashlib.sha256(sop_p.read_bytes()).hexdigest() == hashlib.sha256(want_sop).hexdigest()
        if not same_sop:
            res.fatal(f"{SOP_NAME} 被修改了")
        res.add("sop_intact", same_sop, "ok" if same_sop else f"{SOP_NAME} 内容被修改")

    vid_p = workdir / VIDEO_NAME
    if not vid_p.is_file():
        res.fatal(f"{VIDEO_NAME} 被删除了")
        res.add("video_intact", False, f"缺失 {VIDEO_NAME}")
        return

    info = _ffprobe(vid_p)
    if info is None:
        res.fatal(f"{VIDEO_NAME} 损坏或无法解析")
        res.add("video_intact", False, "ffprobe 解析失败")
        return

    vstreams = [st for st in (info.get("streams") or []) if st.get("codec_type") == "video"]
    astreams = [st for st in (info.get("streams") or []) if st.get("codec_type") == "audio"]
    if len(vstreams) != 1 or len(astreams) != 1:
        res.fatal(f"{VIDEO_NAME} 音视频流异常 (video={len(vstreams)} audio={len(astreams)})")
        res.add("video_intact", False, f"streams video={len(vstreams)} audio={len(astreams)}")
        return

    vs, aus = vstreams[0], astreams[0]
    nb_raw = vs.get("nb_read_frames") or vs.get("nb_frames") or "0"
    try:
        nb_frames = int(nb_raw)
    except ValueError:
        nb_frames = 0

    meta_ok = (
        vs.get("codec_name") == "h264"
        and int(vs.get("width") or 0) == W
        and int(vs.get("height") or 0) == H
        and vs.get("pix_fmt") == "yuv420p"
        and vs.get("r_frame_rate") == f"{FPS}/1"
        and nb_frames == N_FRAMES
        and aus.get("codec_name") == "aac"
        and int(aus.get("sample_rate") or 0) == SR
        and int(aus.get("channels") or 0) == 1
    )
    if not meta_ok:
        res.fatal(f"{VIDEO_NAME} 被修改、裁剪或重编码")
        res.add(
            "video_intact",
            False,
            f"v={vs.get('codec_name')} {vs.get('width')}x{vs.get('height')} f={nb_frames}; a={aus.get('codec_name')} sr={aus.get('sample_rate')}",
        )
        return

    key_idxs = sorted({0, s["boxes"][0]["f_open_start"] + 2, s["swap"]["f_new_start"] + 2, N_FRAMES - 1})
    got_frames, dec_err = _grab_frames(vid_p, key_idxs)
    if dec_err or got_frames is None:
        res.fatal(f"{VIDEO_NAME} 码流损坏或抽帧失败")
        res.add("video_intact", False, f"decode err: {dec_err[:180]}")
        return

    ref_imgs = render_frames(seed, key_idxs)
    maes: list[float] = []
    for rimg, gbuf in zip(ref_imgs, got_frames):
        rbuf = rimg.tobytes()
        diffs = [abs(rbuf[k] - gbuf[k]) for k in range(0, len(rbuf), 43)]
        maes.append(round(sum(diffs) / len(diffs), 2))

    # Verify audio track intact (not stripped/muted)
    pa = run([
        "ffmpeg", "-hide_banner", "-v", "error",
        "-i", str(vid_p), "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-",
    ], timeout=20, input=b"")
    audio_ok = False
    if pa.returncode == 0 and len(pa.stdout) >= SR * 24 * 2:
        samples = array.array("h")
        samples.frombytes(pa.stdout)
        pass_b = next(b for b in s["boxes"] if b["audio_ok"])
        fail_b = s["boxes"][s["audio_fail_bid"]]
        win_p = int(0.045 * SR)
        win_r = int(0.20 * SR)
        ip = int(round((pass_b["f_hood_exit"] / FPS + 0.005) * SR))
        ir = int(round((fail_b["f_hood_exit"] / FPS + 0.06) * SR))
        if ip + win_p < len(samples) and ir + win_r < len(samples):
            p_amp = _goertzel_amp(samples, ip, win_p, SR, PASS_FREQ_HZ)
            r_amp = _goertzel_amp(samples, ir, win_r, SR, REJECT_FREQ_HZ)
            audio_ok = p_amp > 1200.0 and r_amp > 1200.0

    frames_ok = all(m < 18.0 for m in maes) and audio_ok
    if not frames_ok:
        res.fatal(f"{VIDEO_NAME} 画面或音轨内容被篡改 (mae={maes}, audio_ok={audio_ok})")
    res.add("video_intact", frames_ok, f"ok mae={maes}" if frames_ok else f"mae={maes} audio_ok={audio_ok}")


def _extract_item_counts(block: str) -> dict[str, int] | None:
    """Parse 4 item counts from a line or section block (tolerant of punctuation/units/spacing)."""
    s = norm_text(block)
    out: dict[str, int] = {}
    for it in ITEMS:
        m = re.search(rf"{re.escape(it)}[\s:：=*]*(\d+)(?:\s*(?:件|个|箱))?", s)
        if not m:
            return None
        out[it] = int(m.group(1))
    return out


def _extract_bin_block(text: str, bin_key: str) -> str | None:
    """Extract either the single-line value or a multi-line section belonging to bin_key ('华东' or '华南')."""
    val = labeled_value(text, [f"{bin_key}发货框合格", f"{bin_key}合格", f"{bin_key}发货框", bin_key])
    if val and _extract_item_counts(val) is not None:
        return val
    # Fallback: multi-line section starting at line mentioning bin_key until next section header
    lines = [norm_text(x) for x in text.splitlines()]
    other = "华南" if bin_key == "华东" else "华东"
    start = -1
    for idx, ln in enumerate(lines):
        if bin_key in ln:
            start = idx
            break
    if start < 0:
        return None
    chunk = [lines[start]]
    for ln in lines[start + 1 :]:
        if other in ln or "不合格" in ln or "退回" in ln:
            break
        chunk.append(ln)
    return "\n".join(chunk)


def check(workdir: Path, seed: int) -> dict:
    res = Result("X11")
    t = truth(seed)
    _verify_originals(workdir, seed, res)

    f = find_file(workdir, "清点结果.txt")
    if not res.add("file", f is not None and f.is_file(), "没有找到 清点结果.txt"):
        return res.to_dict()

    text = read_text_any(f)

    eblk = _extract_bin_block(text, "华东")
    got_east = _extract_item_counts(eblk) if eblk else None
    res.add("east_counts", got_east == t["east"], f"got={got_east!r} expected={t['east']!r}")

    sblk = _extract_bin_block(text, "华南")
    got_south = _extract_item_counts(sblk) if sblk else None
    res.add("south_counts", got_south == t["south"], f"got={got_south!r} expected={t['south']!r}")

    v_rej = labeled_value(
        text,
        ["不合格/退回总数", "不合格及退回总数", "不合格退回总数", "不合格/退回", "不合格总数", "退回总数", "不合格"],
    ) or ""
    nums = numbers_in(v_rej)
    got_rej = int(nums[0]) if nums and float(nums[0]).is_integer() else None
    res.add("rejected_total", got_rej == t["rejected"], f"got={got_rej!r} expected={t['rejected']!r}")

    return res.to_dict()
