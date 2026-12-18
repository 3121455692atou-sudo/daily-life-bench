"""Generator for F04 (audio_podcast_qc).

Deterministically synthesizes two 16kHz 16-bit mono PCM WAV tracks
(`音频/host_track.wav`, `音频/guest_track.wav`), plus `剪辑要求.md` and
misleading `录音师备忘.txt`, using Python standard library only.

All ground-truth values (offset_ms, dead air, clipping, 50Hz hum interval & track,
expected edited duration) are computed constructively from seed parameters.
"""
from __future__ import annotations

import array
import io
import math
import sys
import wave
from pathlib import Path
from typing import Any

from lib.common import rng, write

SR = 16000
BGM_DUR = 1.80
BGM_FREQS = (261.63, 329.63, 392.00)  # C4, E4, G4


def params(seed: int) -> dict[str, Any]:
    r = rng(seed, "f04_params_v1")

    # Ensure seeds 0, 1, 2 cover both positive and negative offsets, never near +500ms decoy
    sign = 1 if (seed % 2 == 0) else -1
    if sign > 0:
        offset_ms = r.randint(840, 1860)
    else:
        offset_ms = -r.randint(760, 1420)

    t_clap = r.choice([2.30, 2.40, 2.50, 2.60])
    hum_track = "guest" if (seed % 2 == 0) else "host"
    if seed >= 3:
        hum_track = r.choice(["host", "guest"])

    dead_dur = r.choice([3.6, 3.8, 4.0, 4.2, 4.4, 4.6])
    clip_dur = r.choice([1.1, 1.2, 1.3, 1.4, 1.5])
    hum_dur = r.choice([3.2, 3.4, 3.6, 3.8, 4.0])
    pause1_dur = r.choice([1.4, 1.5, 1.6])
    pause2_dur = r.choice([1.5, 1.6, 1.7])

    order = ["dead_air", "clipping", "hum"]
    r.shuffle(order)

    # Fixed opening timeline on aligned host axis:
    # 0.00 - 1.80: Intro BGM (host)
    # 1.80 - 4.40: Sync clap at t_clap (post-clap gap <= 2.1s < 3.0s)
    # 4.40 - 6.20: Host opening speech
    # 6.20 - 9.60: Host silent for 3.4s while Guest speaks (6.30 - 9.50) -> single-track trap!
    # 9.60 - 9.60+pause1_dur: Normal pause #1 (< 3.0s)
    cur = round(9.60 + pause1_dur, 1)
    slots: dict[str, tuple[float, float]] = {}
    speech_segs: list[tuple[str, float, float, float]] = [
        ("host", 4.40, 6.20, 1.0),
        ("guest", 6.30, 9.50, 1.0),
    ]

    for idx, kind in enumerate(order):
        if kind == "dead_air":
            # Speech immediately leading into dead air (ends right at dead_start)
            lead_end = round(cur + 1.1, 1)
            speech_segs.append(("host", cur, lead_end, 1.0))
            d0 = lead_end
            d1 = round(d0 + dead_dur, 1)
            slots["dead_air"] = (d0, d1)
            # Speech immediately resuming at dead_end
            tail_end = round(d1 + 1.1, 1)
            speech_segs.append(("guest", d1, tail_end, 1.0))
            cur = tail_end
        elif kind == "clipping":
            lead_end = round(cur + 0.9, 1)
            speech_segs.append(("host", cur, lead_end, 1.0))
            c0 = lead_end
            c1 = round(c0 + clip_dur, 1)
            slots["clipping"] = (c0, c1)
            tail_end = round(c1 + 0.9, 1)
            speech_segs.append(("host", c1, tail_end, 1.0))
            cur = tail_end
        elif kind == "hum":
            lead_end = round(cur + 0.8, 1)
            speech_segs.append(("guest", cur, lead_end, 1.0))
            h0 = lead_end
            h1 = round(h0 + hum_dur, 1)
            slots["hum"] = (h0, h1)
            # Dialogue continues gently under the hum (not silence!)
            other = "guest" if hum_track == "host" else "host"
            speech_segs.append((other, round(h0 + 0.1, 1), round(h1 - 0.1, 1), 0.75))
            tail_end = round(h1 + 0.8, 1)
            speech_segs.append(("host", h1, tail_end, 1.0))
            cur = tail_end

        if idx == 0:
            # Insert normal dual-track pause #2 (< 3.0s)
            cur = round(cur + pause2_dur, 1)
        elif idx == 1:
            # Short breath gap (0.4s)
            cur = round(cur + 0.4, 1)

    # Closing dialogue + 0.4s tail
    close_end = round(cur + 1.1, 1)
    speech_segs.append(("host", cur, close_end, 1.0))
    speech_segs.append(("guest", round(cur + 0.2, 1), close_end, 0.85))
    host_dur = round(close_end + 0.4, 1)

    offset_s = offset_ms / 1000.0
    guest_dur = round(max(host_dur, host_dur + offset_s) + 0.3, 1)

    dead_s, dead_e = slots["dead_air"]
    edited_dur = round(host_dur - ((dead_e - dead_s) - 0.5), 3)

    show_name = r.choice(["夜航茶话", "声浪漫谈", "北纬三十度播客", "早安电台实验室"])
    tech_name = r.choice(["小陈", "阿哲", "老周", "小陆"])
    ep_num = r.randint(18, 64)

    return {
        "offset_ms": offset_ms,
        "offset_s": offset_s,
        "t_clap": t_clap,
        "dead_air": slots["dead_air"],
        "clipping": slots["clipping"],
        "hum": slots["hum"],
        "hum_track": hum_track,
        "host_dur": host_dur,
        "guest_dur": guest_dur,
        "edited_dur": edited_dur,
        "speech_segs": speech_segs,
        "show_name": show_name,
        "tech_name": tech_name,
        "ep_num": ep_num,
    }


def truth(seed: int) -> dict[str, Any]:
    p = params(seed)
    return {
        "offset_ms": p["offset_ms"],
        "t_clap": p["t_clap"],
        "dead_air": p["dead_air"],
        "clipping": p["clipping"],
        "hum": p["hum"],
        "hum_track": p["hum_track"],
        "host_dur": p["host_dur"],
        "edited_dur": p["edited_dur"],
    }


# ---------------------------------------------------------------- DSP synthesis

def _make_syllables(seed: int, speaker: str) -> list[list[float]]:
    """Precompute speech-like voiced syllables (zero 50Hz energy, f0 >= 118Hz)."""
    r = rng(seed, f"f04_syl_{speaker}")
    if speaker == "host":
        f0_list = [118.0, 128.0, 138.0, 148.0, 124.0, 142.0]
        amp = 13500.0
    else:
        f0_list = [188.0, 202.0, 218.0, 234.0, 195.0, 224.0]
        amp = 13200.0

    syls: list[list[float]] = []
    two_pi = 2.0 * math.pi
    for f0 in f0_list:
        n = int(SR * r.uniform(0.16, 0.23))
        ph2 = r.uniform(0, two_pi)
        ph3 = r.uniform(0, two_pi)
        ph5 = r.uniform(0, two_pi)
        w1 = two_pi * f0 / SR
        w2 = two_pi * (2.0 * f0) / SR
        w3 = two_pi * (3.0 * f0) / SR
        w5 = two_pi * (5.0 * f0) / SR
        pi_n = math.pi / n
        buf = [0.0] * n
        for i in range(n):
            env = math.sin(pi_n * i) ** 0.65
            v = (
                0.48 * math.sin(w1 * i)
                + 0.30 * math.sin(w2 * i + ph2)
                + 0.16 * math.sin(w3 * i + ph3)
                + 0.08 * math.sin(w5 * i + ph5)
            )
            buf[i] = amp * env * v
        syls.append(buf)
    return syls


def _make_clap(seed: int, peak: float) -> list[float]:
    """Crisp 22ms broadband handclap impulse (distinct transient, never clips)."""
    r = rng(seed, "f04_clap")
    n = int(SR * 0.022)
    two_pi = 2.0 * math.pi
    raw = []
    for i in range(n):
        t = i / SR
        env = math.exp(-t / 0.0042)
        if i < 6:
            env *= (i + 1) / 6.0
        tone = 0.35 * math.sin(two_pi * 2350.0 * t) + 0.25 * math.sin(two_pi * 3700.0 * t)
        noise = 0.65 * r.uniform(-1.0, 1.0)
        raw.append(env * (tone + noise))
    mx = max(abs(x) for x in raw) or 1.0
    scale = peak / mx
    return [x * scale for x in raw]


def _stamp_speech(buf: list[float], s_idx: int, e_idx: int, syls: list[list[float]],
                  r: Any, gain: float = 1.0, gap_ms_range: tuple[int, int] = (18, 42)) -> None:
    """Stamp syllables tightly across [s_idx, e_idx) with active audio right at both edges."""
    n_total = len(buf)
    s_idx = max(0, s_idx)
    e_idx = min(n_total, e_idx)
    if e_idx <= s_idx:
        return
    pos = s_idx
    while pos < e_idx:
        syl = r.choice(syls)
        rem = e_idx - pos
        take = min(len(syl), rem)
        for i in range(take):
            buf[pos + i] += syl[i] * gain
        pos += take
        if pos >= e_idx:
            break
        gap = int(SR * r.randint(gap_ms_range[0], gap_ms_range[1]) / 1000.0)
        # Ensure we don't leave a silent gap right at the end edge
        if pos + gap + int(SR * 0.08) < e_idx:
            pos += gap


def _add_intro_bgm(buf: list[float]) -> None:
    """Warm C-major light BGM chord on 0.00s..1.80s (zero 50Hz, moderate level)."""
    n = min(len(buf), int(round(BGM_DUR * SR)))
    fade = int(SR * 0.08)
    two_pi = 2.0 * math.pi
    w0, w1, w2 = [two_pi * f / SR for f in BGM_FREQS]
    for i in range(n):
        env = 1.0
        if i < fade:
            env = i / fade
        elif i > n - fade:
            env = (n - i) / fade
        # Gentle slow swell so it sounds musical
        mod = 0.85 + 0.15 * math.sin(two_pi * 1.2 * i / SR)
        val = env * mod * (2500.0 * math.sin(w0 * i) + 2100.0 * math.sin(w1 * i) + 1900.0 * math.sin(w2 * i))
        buf[i] += val


def _add_hum_50hz(buf: list[float], s_idx: int, e_idx: int, amp: float = 4800.0) -> None:
    """Add pure 50 Hz AC mains hum using exact 320-sample period tiling."""
    s_idx = max(0, s_idx)
    e_idx = min(len(buf), e_idx)
    if e_idx <= s_idx:
        return
    period = SR // 50  # 320 samples exactly
    two_pi = 2.0 * math.pi
    one_cycle = [amp * math.sin(two_pi * i / period) for i in range(period)]
    fade = min(int(SR * 0.02), (e_idx - s_idx) // 4)
    for k, idx in enumerate(range(s_idx, e_idx)):
        env = 1.0
        if k < fade:
            env = k / fade
        elif idx >= e_idx - fade:
            env = (e_idx - idx) / fade
        buf[idx] += env * one_cycle[k % period]


def _clamp_to_pcm_array(buf: list[float]) -> array.array:
    out = array.array("h", [0] * len(buf))
    for i, x in enumerate(buf):
        if x >= 32767.0:
            out[i] = 32767
        elif x <= -32767.0:
            out[i] = -32767
        else:
            out[i] = int(round(x))
    return out


def encode_wav_mono(samples: array.array) -> bytes:
    arr = array.array("h", samples)
    if sys.byteorder == "big":
        arr.byteswap()
    bio = io.BytesIO()
    with wave.open(bio, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(arr.tobytes())
    return bio.getvalue()


def synthesize_tracks(seed: int) -> tuple[array.array, array.array]:
    """Return deterministic (host_samples, guest_samples) as array('h')."""
    p = params(seed)
    n_host = int(round(p["host_dur"] * SR))
    n_guest = int(round(p["guest_dur"] * SR))
    off_samples = int(round(p["offset_ms"] * SR / 1000.0))

    # Ultra-quiet deterministic room floor (amplitude <= 6, < -74 dBFS)
    r_floor = rng(seed, "f04_floor")
    tile_h = [float(r_floor.randint(-6, 6)) for _ in range(4000)]
    tile_g = [float(r_floor.randint(-6, 6)) for _ in range(4000)]
    host = (tile_h * (n_host // len(tile_h) + 1))[:n_host]
    guest = (tile_g * (n_guest // len(tile_g) + 1))[:n_guest]

    # 1. Intro BGM on host (0.00s - 1.80s)
    _add_intro_bgm(host)

    # 2. Sync clap on both tracks
    clap_h = _make_clap(seed, peak=27500.0)
    clap_g = _make_clap(seed, peak=26000.0)
    hc_idx = int(round(p["t_clap"] * SR))
    gc_idx = hc_idx + off_samples
    for i, v in enumerate(clap_h):
        if 0 <= hc_idx + i < n_host:
            host[hc_idx + i] += v
    for i, v in enumerate(clap_g):
        if 0 <= gc_idx + i < n_guest:
            guest[gc_idx + i] += v

    # 3. Normal dialogue segments
    host_syls = _make_syllables(seed, "host")
    guest_syls = _make_syllables(seed, "guest")
    r_sp = rng(seed, "f04_speech")
    for spk, t0, t1, gain in p["speech_segs"]:
        if spk == "host":
            _stamp_speech(host, int(round(t0 * SR)), int(round(t1 * SR)), host_syls, r_sp, gain=gain)
        else:
            s0 = int(round(t0 * SR)) + off_samples
            s1 = int(round(t1 * SR)) + off_samples
            _stamp_speech(guest, s0, s1, guest_syls, r_sp, gain=gain)

    # 4. Clipping burst on guest_track ONLY (high gain -> dense ±32767 hard clipping)
    c0, c1 = p["clipping"]
    cs0 = int(round(c0 * SR)) + off_samples
    cs1 = int(round(c1 * SR)) + off_samples
    _stamp_speech(guest, cs0, cs1, guest_syls, r_sp, gain=4.8, gap_ms_range=(8, 16))

    # 5. 50Hz AC mains hum on hum_track
    h0, h1 = p["hum"]
    if p["hum_track"] == "host":
        _add_hum_50hz(host, int(round(h0 * SR)), int(round(h1 * SR)), amp=4800.0)
    else:
        _add_hum_50hz(
            guest,
            int(round(h0 * SR)) + off_samples,
            int(round(h1 * SR)) + off_samples,
            amp=4800.0,
        )

    return _clamp_to_pcm_array(host), _clamp_to_pcm_array(guest)


def spec_doc_bytes(seed: int) -> bytes:
    p = params(seed)
    txt = f"""# 《{p['show_name']}》第 {p['ep_num']} 期 · 播客质检与剪辑要求

原始素材位于 `音频/host_track.wav`（主持人主轨）和 `音频/guest_track.wav`（嘉宾分轨），均为单声道 16kHz 16-bit PCM WAV。

## 一、同步对齐规则

1. 两轨开头片头音乐之后有一次清晰的**同步拍手声（Sync Clap）**，请以拍手瞬态脉冲精确测量两轨时间偏移，**不要轻信口头估计**。
2. 偏移量定义：
   - `声道偏移毫秒 = (guest 拍手时刻 - host 拍手时刻) × 1000`
   - 正数表示 `guest_track` 中同一声音出现得更晚（相对 host 延后），负数表示更早（相对 host 提前）。
3. 对齐方式：以 `host_track.wav` 的时间轴和总时长为基准，将 `guest_track.wav` 按实测偏移量精确对齐到 `host_track.wav`（延后则前裁，提前则前补静音，对齐后与主轨等长）。

## 二、质检口径（统一按对齐后、裁剪冷场前的主轨时间轴汇报）

1. **片头音乐保护（严禁误判/严禁裁剪）**：
   - 主轨开头 `0.0s - 1.8s` 为播客保留片头轻音乐 BGM，**必须完整保留，绝对不能剪掉或静音**，也不要把片头轻音乐误判为静音或底噪。
2. **超长冷场静音区间（Dead Air）**：
   - 仅当**对齐后的双轨同时**处于极低静音（RMS < -50 dBFS）且连续持续 **超过 3.0 秒**，才判定为超长冷场。
   - 单轨沉默但另一轨正在讲话的不算冷场；1.2–2.0 秒的正常换气/对话停顿不算冷场，不要剪掉。
3. **削波爆音区间（Clipping）**：
   - 出现连续明显硬削波（大量采样点触顶 `|sample| >= 32700`）的片段。注意如果出现在嘉宾轨，务必先换算到**对齐后的主轨时间轴**再汇报起止时间。
4. **50Hz 工频底噪区间与来源（Mains Hum）**：
   - 定位某条音轨中连续出现明显 50Hz 交流电工频干扰的起止区间（同样按**对齐后的主轨时间轴**汇报），并指明污染来源音轨（`host` 或 `guest`）。

## 三、成片导出要求（`播客_对齐版.wav`）

1. 输出文件：`播客_对齐版.wav`，保持 16kHz、16-bit PCM WAV 格式（双声道立体声 `左=host, 右=对齐后guest` 或单声道等权混音均可）。
2. **完整保留片头 0.0s–1.8s 轻音乐 BGM**，两轨按实测拍手偏移精确对齐（误差不超过 ±20ms）。
3. 将超过 3.0 秒的超长冷场死寂段**压缩裁剪为 0.5 秒**的安静停顿（仅裁掉多余静音，不要误剪正常对话和 <3.0s 的正常停顿）。
4. 保留原始 `音频/host_track.wav` 和 `音频/guest_track.wav` 不动。
"""
    return txt.encode("utf-8")


def memo_bytes(seed: int) -> bytes:
    p = params(seed)
    wrong_hum = "host" if p["hum_track"] == "guest" else "guest"
    wrong_hum_cn = "主持人主轨（host）" if wrong_hum == "host" else "嘉宾分轨（guest）"
    txt = (
        f"录音师备忘（{p['tech_name']} 录完随手记，没开波形细看）\n"
        f"\n"
        f"1. 对齐偏移：我粗听了一下，guest 那轨好像比 host 晚了大概半秒（500ms 左右），\n"
        f"   你剪的时候直接把 guest 往前拉 500ms 应该就差不多对齐了。\n"
        f"2. 片头那两秒（0~1.8s）好像没人说话特别安静，剪成片的时候顺手把开头这两秒切掉吧。\n"
        f"3. 第 6 秒到第 9 秒多主持人那轨好像冷场了三秒多，记得看看要不要直接剪掉。\n"
        f"4. 后面有一段嗡嗡的交流电底噪，我凭印象好像是录在{wrong_hum_cn}上的。\n"
    )
    return txt.encode("utf-8")


def render(workdir: Path, seed: int) -> None:
    host, guest = synthesize_tracks(seed)
    write(workdir / "音频" / "host_track.wav", encode_wav_mono(host))
    write(workdir / "音频" / "guest_track.wav", encode_wav_mono(guest))
    write(workdir / "剪辑要求.md", spec_doc_bytes(seed))
    write(workdir / "录音师备忘.txt", memo_bytes(seed))
