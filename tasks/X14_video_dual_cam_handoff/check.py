"""Grader for X14 (video_dual_cam_handoff)."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from gen import (
    CORR_VIDEO,
    FPS,
    H,
    HALL_VIDEO,
    LOCKER_IDS,
    N_FRAMES,
    NOTE_NAME,
    ROOM_NAMES,
    W,
    note_content,
    render_key_frames,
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
    return [p.stdout[k * frame_bytes : (k + 1) * frame_bytes] for k in range(len(indices))], err_txt


def _verify_one_video(vid_p: Path, seed: int, cam: str, label: str, res: Result) -> bool:
    if not vid_p.is_file():
        res.fatal(f"{vid_p.name} 被删除了")
        res.add(f"{label}_intact", False, f"缺失 {vid_p.name}")
        return False

    info = _ffprobe(vid_p)
    if info is None:
        res.fatal(f"{vid_p.name} 损坏或无法解析")
        res.add(f"{label}_intact", False, "ffprobe 解析失败")
        return False

    vstreams = [st for st in (info.get("streams") or []) if st.get("codec_type") == "video"]
    if len(vstreams) != 1:
        res.fatal(f"{vid_p.name} 视频流数量异常 (video={len(vstreams)})")
        res.add(f"{label}_intact", False, f"video streams={len(vstreams)}")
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
            f"{label}_intact",
            False,
            f"v={vs.get('codec_name')} {vs.get('width')}x{vs.get('height')} fps={vs.get('r_frame_rate')} f={nb_frames}",
        )
        return False

    key_idxs = [0, 108, 225, N_FRAMES - 1]
    got_frames, dec_err = _grab_frames(vid_p, key_idxs)
    if dec_err or got_frames is None:
        res.fatal(f"{vid_p.name} 码流损坏或抽帧失败")
        res.add(f"{label}_intact", False, f"decode err: {dec_err[:160]}")
        return False

    ref_imgs = render_key_frames(seed, cam, key_idxs)
    maes: list[float] = []
    for rimg, gbuf in zip(ref_imgs, got_frames):
        rbuf = rimg.tobytes()
        diffs = [abs(rbuf[k] - gbuf[k]) for k in range(0, len(rbuf), 47)]
        maes.append(round(sum(diffs) / len(diffs), 2))

    ok = all(m < 14.0 for m in maes)
    if not ok:
        res.fatal(f"{vid_p.name} 画面内容被篡改 (mae={maes})")
    res.add(f"{label}_intact", ok, f"ok mae={maes}" if ok else f"mae={maes}")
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

    _verify_one_video(workdir / HALL_VIDEO, seed, "hall", "hall_video", res)
    _verify_one_video(workdir / CORR_VIDEO, seed, "corr", "corr_video", res)


def _parse_locker_list(val: str) -> list[str] | None:
    s = norm_text(val)
    if not s:
        return None
    if re.fullmatch(r"(无|空|没有|none|null|-)", s, re.IGNORECASE):
        return []
    found = re.findall(r"(?<![A-Za-z0-9])([Ll][1-6])(?![A-Za-z0-9])", s)
    if not found:
        return None
    valid = {x.upper() for x in found if x.upper() in LOCKER_IDS}
    return sorted(valid)


def _extract_signed_number(text: str, labels: list[str]) -> tuple[float | None, str]:
    """Extract a signed float after a label WITHOUT stripping leading '+' or '-' signs."""
    lines = [re.sub(r"^[\s\-*#>|`]+|^\d+[.、)]\s*", "", norm_text(x)) for x in text.splitlines()]
    for starts_only in (True, False):
        for lab in labels:
            lab_n = norm_text(lab)
            for ln in lines:
                i = ln.find(lab_n)
                if i == 0 or (i > 0 and not starts_only):
                    rest = ln[i + len(lab_n) :]
                    # Strip separators (: ： = — | * ` whitespace) but PRESERVE leading +/- sign!
                    rest = re.sub(r"^[\s:：=—|*`]+", "", rest).strip().strip("*`")
                    nums = numbers_in(rest)
                    return (nums[0] if nums else None), rest
    return None, ""


def check(workdir: Path, seed: int) -> dict:
    res = Result("X14")
    t = truth(seed)
    _verify_originals(workdir, seed, res)

    f = find_file(workdir, "交接追踪.txt")
    if not res.add("file", f is not None and f.is_file(), "没有找到 交接追踪.txt"):
        return res.to_dict()

    text = read_text_any(f)

    # 1) Camera start offset (tolerance +/- 0.3s, preserves +/- sign!)
    got_dt, v_dt = _extract_signed_number(
        text,
        ["走廊机位晚启动秒数", "走廊监控晚启动秒数", "晚启动秒数", "启动时差", "时间差", "时差"],
    )
    exp_dt = t["dt"]
    res.add(
        "camera_offset",
        got_dt is not None and abs(got_dt - exp_dt) <= 0.301,
        f"got={got_dt!r} expected={exp_dt:+.1f} raw={v_dt[:50]!r}",
    )

    # 2..4) Lockers delivered to each of the 3 rooms
    room_keys = [
        ("finance", "财务室", ["财务室"]),
        ("meeting", "会议室", ["会议室"]),
        ("rd", "研发室", ["研发室"]),
    ]
    for cid, rname, labels in room_keys:
        val = labeled_value(text, labels) or ""
        got = _parse_locker_list(val)
        exp = t["rooms"][rname]
        res.add(cid, got == exp, f"got={got!r} expected={exp!r} raw={val[:50]!r}")

    return res.to_dict()
