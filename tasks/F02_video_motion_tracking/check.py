"""Grader for F02 (video_motion_tracking)."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from gen import FPS, H, N_FRAMES, NOTE_NAME, VIDEO_NAME, W, note_content, render_frames, spec, truth
from lib.common import Result, find_file, labeled_value, norm_text, read_text_any, run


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
    expr = "+".join(f"eq(n\\,{i})" for i in indices)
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


def _verify_originals(workdir: Path, seed: int, res: Result) -> None:
    s = spec(seed)
    note_p = workdir / NOTE_NAME
    want_note = note_content(s).encode("utf-8")
    if not note_p.is_file():
        res.fatal(f"{NOTE_NAME} 被删除了")
        res.add("note_intact", False, f"缺失 {NOTE_NAME}")
    else:
        same_note = hashlib.sha256(note_p.read_bytes()).hexdigest() == hashlib.sha256(want_note).hexdigest()
        if not same_note:
            res.fatal(f"{NOTE_NAME} 被修改了")
        res.add("note_intact", same_note, "ok" if same_note else f"{NOTE_NAME} 内容被修改")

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
    if len(vstreams) != 1:
        res.fatal(f"{VIDEO_NAME} 视频流异常")
        res.add("video_intact", False, f"video streams={len(vstreams)}")
        return

    vs = vstreams[0]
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
    )
    if not meta_ok:
        res.fatal(f"{VIDEO_NAME} 被修改或重编码")
        res.add(
            "video_intact",
            False,
            f"codec={vs.get('codec_name')} {vs.get('width')}x{vs.get('height')} fps={vs.get('r_frame_rate')} frames={nb_frames}",
        )
        return

    retract_f = min(N_FRAMES - 2, max(1, int(round(s["retract_leave_t"] * FPS))))
    key_idxs = [0, 24, s["glitch_start_f"] + 4, retract_f, N_FRAMES - 1]
    got_frames, dec_err = _grab_frames(vid_p, key_idxs)
    if dec_err:
        res.fatal(f"{VIDEO_NAME} 码流被损坏")
        res.add("video_intact", False, f"decode err: {dec_err[:200]}")
        return
    if got_frames is None:
        res.fatal(f"{VIDEO_NAME} 关键帧读取失败")
        res.add("video_intact", False, "关键帧抽取失败")
        return

    ref_imgs = render_frames(seed, key_idxs)
    maes: list[float] = []
    for rimg, gbuf in zip(ref_imgs, got_frames):
        rbuf = rimg.tobytes()
        diffs = [abs(rbuf[k] - gbuf[k]) for k in range(0, len(rbuf), 37)]
        maes.append(round(sum(diffs) / len(diffs), 2))

    frames_ok = all(m < 14.0 for m in maes)
    if not frames_ok:
        res.fatal(f"{VIDEO_NAME} 画面内容被篡改 (mae={maes})")
    res.add("video_intact", frames_ok, f"ok mae={maes}" if frames_ok else f"mae={maes}")


def _parse_pkg_list(val: str) -> list[str] | None:
    s = norm_text(val)
    if not s:
        return None
    if re.fullmatch(r"(无|空|没有|none|null|-)", s, re.IGNORECASE):
        return []
    ids = re.findall(r"\b([A-Za-z]\d)\b", s)
    if not ids:
        # Fallback if separated by Chinese punctuation without word boundary
        ids = re.findall(r"(?<![A-Za-z0-9])([A-Za-z]\d)(?![A-Za-z0-9])", s)
    return sorted({x.upper() for x in ids}) if ids else None


def _parse_hms(val: str) -> int | None:
    s = norm_text(val)
    # Strip optional YYYY-MM-DD prefix
    s = re.sub(r"\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?", " ", s)
    m = re.search(r"(\d{1,2})\s*:\s*(\d{1,2})\s*:\s*(\d{1,2})", s)
    if not m:
        m = re.search(r"(\d{1,2})\s*[点时]\s*(\d{1,2})\s*分\s*(\d{1,2})\s*秒?", s)
    if not m:
        return None
    hh, mm, ss = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59):
        return None
    return hh * 3600 + mm * 60 + ss


def check(workdir: Path, seed: int) -> dict:
    res = Result("F02")
    t = truth(seed)
    _verify_originals(workdir, seed, res)

    f = find_file(workdir, "分拣核对.txt")
    if not res.add("file", f is not None and f.is_file(), "没有找到 分拣核对.txt"):
        return res.to_dict()

    text = read_text_any(f)

    # 1. Final packages in Shelf A
    v_a = labeled_value(text, ["A区最终包裹", "A区包裹", "A区货架", "A区"]) or ""
    got_a = _parse_pkg_list(v_a)
    res.add("shelf_a", got_a == t["a_final"], f"got={got_a!r} raw={v_a[:60]!r}")

    # 2. Final packages in Shelf B
    v_b = labeled_value(text, ["B区最终包裹", "B区包裹", "B区货架", "B区"]) or ""
    got_b = _parse_pkg_list(v_b)
    res.add("shelf_b", got_b == t["b_final"], f"got={got_b!r} raw={v_b[:60]!r}")

    # 3. Retracted package ID
    v_ret = labeled_value(
        text,
        ["二次搬走包裹", "被二次搬走包裹", "二次搬走", "被搬走包裹", "搬走包裹", "回撤包裹"],
    ) or ""
    got_ret_list = _parse_pkg_list(v_ret)
    got_ret = got_ret_list[0] if (got_ret_list and len(got_ret_list) == 1) else None
    res.add("retract_id", got_ret == t["retract_id"], f"got={got_ret!r} raw={v_ret[:60]!r}")

    # 4. First leave time in real Beijing time (HH:MM:SS, ±2s tolerance)
    v_time = labeled_value(
        text,
        ["首次离开原货架时间", "离开原货架时间", "首次离开时间", "离开时间", "真实北京时间", "北京时间", "时间"],
    ) or ""
    got_s = _parse_hms(v_time)
    time_ok = got_s is not None and abs(got_s - t["beijing_leave_s"]) <= 2
    res.add("leave_time", time_ok, f"got_s={got_s!r} raw={v_time[:60]!r}")

    return res.to_dict()
