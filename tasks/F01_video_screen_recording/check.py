"""Grader for F01 (video_screen_recording)."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from gen import FPS, H, N_FRAMES, NOTE_NAME, PARAM_DEFS, VIDEO_NAME, W, note_content, render_frames, spec, truth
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

    key_idxs = [0, 210, s["toast_start_f"] + 3, s["fatal_start_f"] + 4, N_FRAMES - 1]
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
        # Sample stride=37 for fast accurate MAE across whole frame
        diffs = [abs(rbuf[k] - gbuf[k]) for k in range(0, len(rbuf), 37)]
        maes.append(round(sum(diffs) / len(diffs), 2))

    frames_ok = all(m < 14.0 for m in maes)
    if not frames_ok:
        res.fatal(f"{VIDEO_NAME} 画面内容被篡改 (mae={maes})")
    res.add("video_intact", frames_ok, f"ok mae={maes}" if frames_ok else f"mae={maes}")


def _parse_seconds(val: str) -> float | None:
    s = norm_text(val)
    # HH:MM:SS or MM:SS
    m = re.search(r"(?:(\d{1,2})\s*:\s*)?(\d{1,2})\s*:\s*(\d{1,2}(?:\.\d+)?)", s)
    if m:
        hh = int(m.group(1)) if m.group(1) else 0
        mm = int(m.group(2))
        ss = float(m.group(3))
        return hh * 3600 + mm * 60 + ss
    # X分Y秒
    m2 = re.search(r"(\d+)\s*分\s*(\d+(?:\.\d+)?)\s*秒?", s)
    if m2:
        return int(m2.group(1)) * 60 + float(m2.group(2))
    # X秒 or Xs or plain number
    m3 = re.search(r"(\d+(?:\.\d+)?)\s*(?:秒|s\b|sec)?", s, re.IGNORECASE)
    if m3:
        return float(m3.group(1))
    return None


def check(workdir: Path, seed: int) -> dict:
    res = Result("F01")
    t = truth(seed)
    _verify_originals(workdir, seed, res)

    f = find_file(workdir, "视频排查.txt")
    if not res.add("file", f is not None and f.is_file(), "没有找到 视频排查.txt"):
        return res.to_dict()

    text = read_text_any(f)

    # 1. Error code: ERR-xxxx
    v_err = labeled_value(text, ["错误码", "真实错误码", "报错码", "error_code", "error"]) or ""
    m_err = re.search(r"ERR\s*[-–—]\s*(\d{4})", norm_text(v_err), re.IGNORECASE)
    got_err = f"ERR-{m_err.group(1)}" if m_err else None
    res.add("err_code", got_err == t["err_code"], f"got={got_err!r} raw={v_err[:60]!r}")

    # 2. Fatal batch ID: B2026-xx
    v_batch = labeled_value(text, ["出错批次", "故障批次", "批次号", "失败批次", "触发失败的批次", "批次", "batch"]) or ""
    m_batch = re.search(r"B(\d{4})\s*[-–—]\s*(\d{2})", norm_text(v_batch), re.IGNORECASE)
    got_batch = f"B{m_batch.group(1)}-{m_batch.group(2)}" if m_batch else None
    res.add("fatal_batch", got_batch == t["true_batch"], f"got={got_batch!r} raw={v_batch[:60]!r}")

    # 3. Toast first appearance time (MM:SS, ±1s tolerance)
    v_time = labeled_value(text, ["报错时间", "弹窗时间", "首次出现时间", "弹窗首次出现", "出现时间", "时间"]) or ""
    got_sec = _parse_seconds(v_time)
    time_ok = got_sec is not None and abs(got_sec - t["toast_sec"]) <= 1.01
    res.add("toast_time", time_ok, f"got_sec={got_sec!r} raw={v_time[:60]!r}")

    # 4. Effective modified parameter name & final value
    v_param = labeled_value(text, ["修改参数", "生效参数", "最终修改参数", "错误参数", "改动参数", "参数"]) or ""
    vp = norm_text(v_param)
    other_names = [d[0] for d in PARAM_DEFS if d[0] != t["changed_name"]]
    name_ok = (t["changed_name"] in vp) and not any(on in vp for on in other_names)

    # Extract value portion (prefer RHS of final separator like =, ->, 改为, :)
    rhs = vp
    for sep_pat in (r"改为|变更为|修改为|调整为|->|=>|→", r"[=:]"):
        parts = re.split(sep_pat, rhs)
        if len(parts) >= 2 and parts[-1].strip():
            rhs = parts[-1].strip()
    rhs_clean = re.sub(r"[()（）\[\]\"'`,，。;；]", " ", rhs).upper()
    tokens = rhs_clean.split()
    want_val = t["changed_val"].upper()
    val_ok = want_val in tokens
    res.add(
        "changed_param",
        name_ok and val_ok,
        f"name_ok={name_ok} val_ok={val_ok} raw={v_param[:80]!r}",
    )

    return res.to_dict()
