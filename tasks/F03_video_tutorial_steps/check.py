"""Grader for F03 (video_tutorial_steps).

Verifies `最终配置.json` matches every field of constructive ground truth
and checks original files (`配置演示.mp4`, `初始配置.json`, `交接便签.txt`)
were not deleted or modified (fatal collateral damage if altered).
"""
from __future__ import annotations

import json
from pathlib import Path

from gen import expected_video_meta, handover_note_bytes, init_config_bytes, truth
from lib.common import Result, find_file, read_text_any, run


def _verify_video_intact(mp4_f: Path, seed: int) -> tuple[bool, str]:
    meta = expected_video_meta(seed)
    p = run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,width,height,r_frame_rate,nb_frames",
        "-of", "json", str(mp4_f),
    ], timeout=20)
    if p.returncode != 0 or not p.stdout.strip():
        return False, "ffprobe 无法解析 配置演示.mp4"
    try:
        streams = json.loads(p.stdout).get("streams") or []
        if not streams:
            return False, "配置演示.mp4 无视频流"
        st = streams[0]
        if (
            st.get("codec_name") != "h264"
            or int(st.get("width") or 0) != meta["width"]
            or int(st.get("height") or 0) != meta["height"]
            or st.get("r_frame_rate") != f"{meta['fps']}/1"
            or int(st.get("nb_frames") or 0) != meta["nb_frames"]
        ):
            return False, f"视频元数据不匹配: {st}"
    except Exception as e:
        return False, f"解析 ffprobe 输出失败: {e}"

    # Verify first decoded frame matches rendered start frame
    dec = run([
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-i", str(mp4_f), "-frames:v", "1",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ], timeout=20, input=b"")
    ref_rgb = meta["first_frame_rgb"]
    if dec.returncode != 0 or len(dec.stdout) != len(ref_rgb):
        return False, "首帧解码失败或尺寸不符"
    # Fast strided MAE over RGB bytes
    got = dec.stdout
    step = 29
    diff = sum(abs(got[i] - ref_rgb[i]) for i in range(0, len(ref_rgb), step))
    mae = diff / ((len(ref_rgb) + step - 1) // step)
    if mae > 12.0:
        return False, f"首帧画面被篡改 (MAE={mae:.2f})"
    return True, "ok"


def check(workdir: Path, seed: int) -> dict:
    res = Result("F03")
    t = truth(seed)

    # 1. Source files must remain untouched (fatal on collateral damage)
    init_f = workdir / "初始配置.json"
    if not init_f.is_file():
        res.fatal("初始配置.json 被删除了")
        res.add("init_intact", False, "初始配置.json 缺失")
    else:
        same = init_f.read_bytes() == init_config_bytes(seed)
        if not same:
            res.fatal("初始配置.json 被修改了")
        res.add("init_intact", same, "ok" if same else "初始配置.json 内容变化")

    note_f = workdir / "交接便签.txt"
    if not note_f.is_file():
        res.fatal("交接便签.txt 被删除了")
        res.add("note_intact", False, "交接便签.txt 缺失")
    else:
        same = note_f.read_bytes() == handover_note_bytes(seed)
        if not same:
            res.fatal("交接便签.txt 被修改了")
        res.add("note_intact", same, "ok" if same else "交接便签.txt 内容变化")

    mp4_f = workdir / "配置演示.mp4"
    if not mp4_f.is_file():
        res.fatal("配置演示.mp4 被删除了")
        res.add("video_intact", False, "配置演示.mp4 缺失")
    else:
        same, msg = _verify_video_intact(mp4_f, seed)
        if not same:
            res.fatal(f"配置演示.mp4 被修改或覆盖了: {msg}")
        res.add("video_intact", same, msg)

    # 2. Locate and parse deliverable `最终配置.json`
    out_f = find_file(workdir, "最终配置.json")
    if out_f is not None and init_f.is_file() and out_f.resolve() == init_f.resolve():
        out_f = None
    if not res.add("deliverable_exists", out_f is not None and out_f.is_file(), "未找到 最终配置.json"):
        return res.to_dict()

    try:
        got = json.loads(read_text_any(out_f))
    except Exception as e:
        res.add("valid_json", False, f"JSON 解析失败: {e}")
        return res.to_dict()

    if not res.add("valid_json", isinstance(got, dict), f"顶层应为 JSON 对象，got {type(got).__name__}"):
        return res.to_dict()

    want_keys = set(t.keys())
    got_keys = set(got.keys())
    res.add(
        "exact_keys",
        got_keys == want_keys,
        f"missing={sorted(want_keys - got_keys)}, extra={sorted(got_keys - want_keys)}",
    )

    initial = json.loads(init_config_bytes(seed))
    matched = {k: k in got and type(got[k]) is type(v) and got[k] == v for k,v in t.items()}
    same = [k for k, v in t.items() if v == initial[k]]
    res.add("unchanged_fields", all(matched[k] for k in same), "录屏未改的设置要保持原值")
    for k in sorted(set(t) - set(same)):
        res.add("item/" + k, got_keys == want_keys and matched[k])
    for k, want_val in t.items():
        if k not in got:
            res.add(f"field_{k}", False, f"缺少键 {k}")
            continue
        gv = got[k]
        # Strict type match (bool is subclass of int in Python, so check type(gv) is type(want_val))
        ok = (type(gv) is type(want_val)) and (gv == want_val)
        res.add(f"field_{k}", ok, f"got={gv!r} ({type(gv).__name__}), want={want_val!r}")

    return res.to_dict()
