"""Grader for X15 (video_crowd_bag_relay)."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from gen import (
    DELIVERABLE_NAME,
    EXIT_NAMES,
    FPS,
    H,
    N_FRAMES,
    NOTE_NAME,
    VIDEO_NAME,
    W,
    note_content,
    render_key_frames,
    truth,
)
from lib.common import Result, find_file, labeled_value, norm_text, numbers_in, read_text_any, run


def _ffprobe(path: Path) -> dict | None:
    p = run(
        [
            "ffprobe",
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        timeout=20,
    )
    if p.returncode != 0 or not p.stdout.strip():
        return None
    try:
        return json.loads(p.stdout)
    except json.JSONDecodeError:
        return None


def _grab_frames(path: Path, indices: list[int]) -> tuple[list[bytes] | None, str]:
    expr = "+".join("eq(n\\," + str(i) + ")" for i in indices)
    frame_bytes = W * H * 3
    p = run(
        [
            "ffmpeg",
            "-hide_banner",
            "-v",
            "error",
            "-i",
            str(path),
            "-vf",
            f"select={expr}",
            "-vsync",
            "0",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        timeout=25,
        input=b"",
    )
    err_txt = (
        p.stderr.decode("utf-8", errors="replace").strip()
        if isinstance(p.stderr, bytes)
        else (p.stderr or "").strip()
    )
    if p.returncode != 0 or len(p.stdout) < frame_bytes * len(indices):
        return None, err_txt
    return [p.stdout[k * frame_bytes : (k + 1) * frame_bytes] for k in range(len(indices))], err_txt


def _verify_video(vid_p: Path, seed: int, res: Result) -> bool:
    if not vid_p.is_file():
        res.fatal(f"{vid_p.name} 被删除了")
        res.add("video_intact", False, f"缺失 {vid_p.name}")
        return False

    info = _ffprobe(vid_p)
    if info is None:
        res.fatal(f"{vid_p.name} 损坏或无法解析")
        res.add("video_intact", False, "ffprobe 解析失败")
        return False

    vstreams = [st for st in (info.get("streams") or []) if st.get("codec_type") == "video"]
    if len(vstreams) != 1:
        res.fatal(f"{vid_p.name} 视频流数量异常 (video={len(vstreams)})")
        res.add("video_intact", False, f"video streams={len(vstreams)}")
        return False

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
        res.fatal(f"{vid_p.name} 被修改、裁剪或重编码")
        res.add(
            "video_intact",
            False,
            f"v={vs.get('codec_name')} {vs.get('width')}x{vs.get('height')} fps={vs.get('r_frame_rate')} f={nb_frames}",
        )
        return False

    key_idxs = [0, 18, 148, 344, N_FRAMES - 1]
    got_frames, dec_err = _grab_frames(vid_p, key_idxs)
    if dec_err or got_frames is None:
        res.fatal(f"{vid_p.name} 码流损坏或抽帧失败")
        res.add("video_intact", False, f"decode err: {dec_err[:160]}")
        return False

    ref_imgs = render_key_frames(seed, key_idxs)
    maes: list[float] = []
    for rimg, gbuf in zip(ref_imgs, got_frames):
        rbuf = rimg.tobytes()
        diffs = [abs(rbuf[k] - gbuf[k]) for k in range(0, len(rbuf), 53)]
        maes.append(round(sum(diffs) / len(diffs), 2))

    ok = all(m < 14.0 for m in maes)
    if not ok:
        res.fatal(f"{vid_p.name} 画面内容被篡改 (mae={maes})")
    res.add("video_intact", ok, f"ok mae={maes}" if ok else f"mae={maes}")
    return ok


def _verify_originals(workdir: Path, seed: int, res: Result) -> None:
    note_p = workdir / NOTE_NAME
    want_note = note_content(seed).encode("utf-8")
    if not note_p.is_file():
        res.fatal(f"{NOTE_NAME} 被删除了")
        res.add("note_intact", False, f"缺失 {NOTE_NAME}")
    else:
        same = hashlib.sha256(note_p.read_bytes()).hexdigest() == hashlib.sha256(want_note).hexdigest()
        if not same:
            res.fatal(f"{NOTE_NAME} 被修改了")
        res.add("note_intact", same, "ok" if same else f"{NOTE_NAME} 内容被修改")

    _verify_video(workdir / VIDEO_NAME, seed, res)


def _parse_exit(val: str) -> str | None:
    s = norm_text(val)
    if not s:
        return None
    # A list, interval or negative assertion does not identify one exit.
    if len(re.findall(r"\d+", s)) != 1 or re.search(r"未经过|没从|不是|并非|排除|不确定|无法确定", s):
        return None
    m = re.search(r"(?<![\d-])([1-6])\s*号(?:出口|口)?", s)
    if m:
        return f"{m.group(1)}号口"
    m = re.search(r"(?:出口|口|#|通道)\s*([1-6])(?![0-9])", s)
    if m:
        return f"{m.group(1)}号口"
    m = re.fullmatch(r"([1-6])", s.strip())
    if m:
        return f"{m.group(1)}号口"
    return None


_CN_DIGITS = {
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}


def _parse_count(val: str) -> int | None:
    s = norm_text(val)
    if not s:
        return None
    nums = numbers_in(s)
    if nums:
        v = nums[0]
        if abs(v - round(v)) < 1e-6 and 0 <= round(v) <= 50:
            return int(round(v))
        return None
    for ch, d in _CN_DIGITS.items():
        if ch in s:
            return d
    return None


def _parse_timestamp_sec(val: str) -> float | None:
    s = norm_text(val)
    if not s:
        return None
    # HH:MM:SS(.f)
    m = re.search(r"(\d{1,2})\s*:\s*(\d{1,2})\s*:\s*(\d{1,2}(?:\.\d+)?)", s)
    if m:
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    # MM:SS(.f)
    m = re.search(r"(\d{1,2})\s*:\s*(\d{1,2}(?:\.\d+)?)", s)
    if m:
        return int(m.group(1)) * 60 + float(m.group(2))
    # M分S秒
    m = re.search(r"(\d+)\s*分\s*(\d+(?:\.\d+)?)\s*秒?", s)
    if m:
        return int(m.group(1)) * 60 + float(m.group(2))
    # S秒 / Ss
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:秒|s|sec)\b", s, re.IGNORECASE)
    if m:
        return float(m.group(1))
    # Plain integer seconds if nothing else
    m = re.fullmatch(r"(\d+(?:\.\d+)?)", s.strip())
    if m:
        return float(m.group(1))
    return None


def check(workdir: Path, seed: int) -> dict:
    res = Result("X15")
    t = truth(seed)
    _verify_originals(workdir, seed, res)

    f = find_file(workdir, DELIVERABLE_NAME)
    if not res.add("file", f is not None and f.is_file(), f"没有找到 {DELIVERABLE_NAME}"):
        return res.to_dict()

    text = read_text_any(f)

    # 1) Final exit (1号口..6号口)
    v_exit = labeled_value(text, ["最终出口", "出口编号", "带离出口", "离开出口", "出口"]) or ""
    got_exit = _parse_exit(v_exit)
    exp_exit = t["final_exit"]
    res.add(
        "final_exit",
        got_exit == exp_exit and got_exit in EXIT_NAMES,
        f"got={got_exit!r} expected={exp_exit!r} raw={v_exit[:50]!r}",
    )

    # 2) Number of distinct customers who carried Target Box
    v_cnt = labeled_value(text, ["经手人数", "经手顾客人数", "不同顾客人数", "顾客人数", "经手人", "人数"]) or ""
    got_cnt = _parse_count(v_cnt)
    exp_cnt = int(t["n_carriers"])
    res.add(
        "handoff_count",
        got_cnt == exp_cnt,
        f"got={got_cnt!r} expected={exp_cnt!r} raw={v_cnt[:50]!r}",
    )

    # 3) Timestamp of the final handoff pickup (MM:SS, tolerance +/- 1.0s)
    v_ts = labeled_value(
        text,
        ["最后换手时间", "最后接手时间", "最后一次换手时间", "换手时间", "接手时间"],
    ) or ""
    got_sec = _parse_timestamp_sec(v_ts)
    exp_sec = float(t["last_swap_sec"])
    res.add(
        "last_swap_time",
        got_sec is not None and abs(got_sec - exp_sec) <= 1.01,
        f"got={got_sec!r}s expected={t['last_swap_mmss']} ({exp_sec:.0f}s) raw={v_ts[:50]!r}",
    )

    return res.to_dict()
