"""Reference solution for F04 (audio_podcast_qc).

Strictly independent: reads only WAV files inside workdir (`音频/host_track.wav`,
`音频/guest_track.wav`), never imports from gen.py.
Uses pure-Python wave + DSP (2nd-diff transient clap detector, sample cross-correlation,
frame RMS, hard-clipping detector, Goertzel 50Hz hum detector) to generate
`质检报告.txt` and aligned/edited `播客_对齐版.wav`.
"""
from __future__ import annotations

import array
import math
import sys
import wave
from pathlib import Path


def _read_wav_mono(path: Path) -> tuple[array.array, int]:
    with wave.open(str(path), "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    if sw != 2:
        raise RuntimeError(f"Expected 16-bit PCM WAV, got sampwidth={sw}")
    arr = array.array("h")
    arr.frombytes(raw)
    if sys.byteorder == "big":
        arr.byteswap()
    if ch > 1:
        arr = arr[::ch]
    return arr, sr


def _write_wav_stereo(path: Path, left: array.array, right: array.array, sr: int) -> None:
    n = min(len(left), len(right))
    inter = array.array("h", [0] * (2 * n))
    inter[0::2] = left[:n]
    inter[1::2] = right[:n]
    if sys.byteorder == "big":
        inter.byteswap()
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(inter.tobytes())


def _find_clap_coarse(samples: array.array, sr: int, max_sec: float = 5.4) -> int:
    """Locate sync clap via 2nd-difference transient energy (strongly suppresses BGM & voiced speech)."""
    limit = min(len(samples) - 2, int(max_sec * sr))
    win = int(0.020 * sr)
    step = int(0.005 * sr)
    best_e = -1.0
    best_idx = 0
    for s in range(2, max(3, limit - win), step):
        e = 0.0
        for i in range(s, s + win, 2):
            d2 = samples[i] - 2 * samples[i - 1] + samples[i - 2]
            e += d2 * d2
        if e > best_e:
            best_e = e
            best_idx = s
    # Find peak absolute transient inside [best_idx, best_idx + win]
    end = min(len(samples), best_idx + win)
    peak_i = best_idx
    peak_v = -1
    for i in range(best_idx, end):
        v = abs(samples[i])
        if v > peak_v:
            peak_v = v
            peak_i = i
    return peak_i


def _estimate_offset_samples(host: array.array, guest: array.array, sr: int) -> int:
    """Measure exact offset_samples = t_clap_guest - t_clap_host via clap detection + cross-correlation."""
    ch = _find_clap_coarse(host, sr, max_sec=4.2)
    cg = _find_clap_coarse(guest, sr, max_sec=5.5)

    # Extract local window around detected claps and refine lag to exact 1-sample precision
    pre = int(0.025 * sr)
    post = int(0.045 * sr)
    h_start = max(0, ch - pre)
    h_end = min(len(host), ch + post)
    h_seg = host[h_start:h_end]
    m = len(h_seg)

    # Coarse search +/- 25ms (step 2), then fine search +/- 4 samples (step 1)
    coarse_off = cg - ch
    best_lag = coarse_off
    best_score = -1e30

    def score_lag(lag: int) -> float:
        g_start = h_start + lag
        if g_start < 0 or g_start + m > len(guest):
            return -1e30
        acc = 0.0
        for i in range(0, m, 2):
            acc += h_seg[i] * guest[g_start + i]
        return acc

    search = int(0.025 * sr)
    for lag in range(coarse_off - search, coarse_off + search + 1, 2):
        sc = score_lag(lag)
        if sc > best_score:
            best_score = sc
            best_lag = lag

    fine_best = best_lag
    fine_score = -1e30
    for lag in range(best_lag - 4, best_lag + 5):
        g_start = h_start + lag
        if g_start < 0 or g_start + m > len(guest):
            continue
        acc = 0.0
        for i in range(m):
            acc += h_seg[i] * guest[g_start + i]
        if acc > fine_score:
            fine_score = acc
            fine_best = lag
    return fine_best


def _align_guest(guest: array.array, n_host: int, off_samples: int) -> array.array:
    """Shift guest by -off_samples so aligned_guest[i] corresponds to host[i]."""
    if off_samples >= 0:
        end = min(len(guest), off_samples + n_host)
        out = array.array("h", guest[off_samples:end]) if off_samples < len(guest) else array.array("h")
        if len(out) < n_host:
            out.extend([0] * (n_host - len(out)))
        return out
    pad = min(n_host, -off_samples)
    take = max(0, n_host - pad)
    out = array.array("h", [0] * pad)
    out.extend(guest[:min(len(guest), take)])
    if len(out) < n_host:
        out.extend([0] * (n_host - len(out)))
    return out


def _detect_dead_air(host: array.array, guest: array.array, sr: int) -> tuple[float, float]:
    """Find contiguous dual-track silence > 3.0s (RMS < -50 dBFS on both tracks)."""
    hop = int(0.050 * sr)  # 50ms frames
    thresh_sq = (0.0032 * 32768.0) ** 2  # ~ -50 dBFS
    n = min(len(host), len(guest))
    n_frames = n // hop
    quiet = [False] * n_frames
    for f in range(n_frames):
        s0 = f * hop
        s1 = s0 + hop
        eh = 0.0
        eg = 0.0
        cnt = 0
        for i in range(s0, s1, 4):
            vh = host[i]
            vg = guest[i]
            eh += vh * vh
            eg += vg * vg
            cnt += 1
        if (eh / cnt) < thresh_sq and (eg / cnt) < thresh_sq:
            quiet[f] = True

    runs: list[tuple[int, int]] = []
    in_run = False
    st = 0
    for f, q in enumerate(quiet):
        if q and not in_run:
            st = f
            in_run = True
        elif not q and in_run:
            runs.append((st, f))
            in_run = False
    if in_run:
        runs.append((st, n_frames))

    long_runs = [(a * 0.05, b * 0.05) for a, b in runs if (b - a) * 0.05 > 3.0]
    if not long_runs:
        # Fallback if a misaligned track fragmented the >3.0s silence
        all_runs = [(a * 0.05, b * 0.05) for a, b in runs if b > a]
        if not all_runs:
            return 0.0, 0.5
        all_runs.sort(key=lambda x: x[1] - x[0], reverse=True)
        return round(all_runs[0][0], 2), round(all_runs[0][1], 2)
    long_runs.sort(key=lambda x: x[1] - x[0], reverse=True)
    return round(long_runs[0][0], 2), round(long_runs[0][1], 2)


def _detect_clipping(tracks: list[array.array], sr: int) -> tuple[float, float]:
    """Detect sustained hard clipping (|sample| >= 32700) across provided track(s)."""
    hop = int(0.050 * sr)
    n = min(len(t) for t in tracks)
    n_frames = n // hop
    clipped = [False] * n_frames
    for f in range(n_frames):
        s0 = f * hop
        s1 = s0 + hop
        cnt = 0
        for tr in tracks:
            seg = tr[s0:s1]
            if max(seg) >= 32700 or min(seg) <= -32700:
                cnt += sum(1 for v in seg if v >= 32700 or v <= -32700)
        if cnt >= 5:
            clipped[f] = True

    # Merge tiny 1-2 frame gaps (<= 0.15s) inside a clipping burst
    spans: list[tuple[int, int]] = []
    for f, c in enumerate(clipped):
        if not c:
            continue
        if spans and f - spans[-1][1] <= 3:
            spans[-1] = (spans[-1][0], f + 1)
        else:
            spans.append((f, f + 1))

    if not spans:
        raise RuntimeError("No clipping burst detected")
    spans.sort(key=lambda x: x[1] - x[0], reverse=True)
    a, b = spans[0]
    return round(a * 0.05, 2), round(b * 0.05, 2)


def _goertzel_amp(seg: array.array | list[int], freq: float, sr: float) -> float:
    n = len(seg)
    if n == 0:
        return 0.0
    w = 2.0 * math.pi * freq / sr
    coeff = 2.0 * math.cos(w)
    s1 = 0.0
    s2 = 0.0
    for x in seg:
        s0 = x + coeff * s1 - s2
        s2 = s1
        s1 = s0
    power = s1 * s1 + s2 * s2 - coeff * s1 * s2
    return 2.0 * math.sqrt(max(0.0, power)) / n


def _detect_50hz_hum(host: array.array, guest: array.array, sr: int) -> tuple[str, tuple[float, float]]:
    """Detect prominent 50Hz AC mains hum interval and source track ('host' or 'guest')."""
    # Decimate 4x (to 4000 Hz) for fast, alias-free 50Hz Goertzel scanning
    dec = 4
    sr_d = sr / dec
    win = int(0.20 * sr_d)   # 800 samples = exact 10 cycles of 50Hz
    hop = int(0.10 * sr_d)   # 0.1s resolution

    best_track = "host"
    best_span = (0.0, 0.0)
    best_score = -1.0

    for name, tr in (("host", host), ("guest", guest)):
        ds = tr[::dec]
        n_win = max(0, (len(ds) - win) // hop + 1)
        flags = [False] * n_win
        amps = [0.0] * n_win
        for wi in range(n_win):
            s0 = wi * hop
            seg = ds[s0:s0 + win]
            a50 = _goertzel_amp(seg, 50.0, sr_d)
            amps[wi] = a50
            if a50 > 1800.0:
                a35 = _goertzel_amp(seg, 35.0, sr_d)
                a65 = _goertzel_amp(seg, 65.0, sr_d)
                if a50 > 3.5 * max(a35, a65, 50.0):
                    flags[wi] = True

        # Find contiguous runs
        runs: list[tuple[int, int]] = []
        in_r = False
        st = 0
        for wi, fl in enumerate(flags):
            if fl and not in_r:
                st = wi
                in_r = True
            elif not fl and in_r:
                runs.append((st, wi))
                in_r = False
        if in_r:
            runs.append((st, n_win))

        for a, b in runs:
            dur = (b - a) * 0.10 + 0.10  # window covers [a*0.1, (b-1)*0.1 + 0.2]
            avg_amp = sum(amps[a:b]) / max(1, b - a)
            sc = dur * avg_amp
            if dur >= 1.5 and sc > best_score:
                best_score = sc
                best_track = name
                # Window center alignment: edge transition occurs midway through partial edge window
                t0 = round(a * 0.10 + 0.05, 2)
                t1 = round((b - 1) * 0.10 + 0.15, 2)
                best_span = (t0, t1)

    if best_score < 0:
        raise RuntimeError("No 50Hz mains hum detected")
    return best_track, best_span


def solve_impl(workdir: Path, seed: int, *,
               force_offset_ms: int | None = None,
               unaligned_guest_ts: bool = False,
               cut_intro_bgm: bool = False,
               skip_dead_air_cut: bool = False) -> None:
    host, sr = _read_wav_mono(workdir / "音频" / "host_track.wav")
    guest, sr_g = _read_wav_mono(workdir / "音频" / "guest_track.wav")
    if sr != sr_g:
        raise RuntimeError(f"Sample rate mismatch: {sr} vs {sr_g}")

    if force_offset_ms is not None:
        off_samples = int(round(force_offset_ms * sr / 1000.0))
        offset_ms = force_offset_ms
    else:
        off_samples = _estimate_offset_samples(host, guest, sr)
        offset_ms = int(round(off_samples * 1000.0 / sr))

    aligned_guest = _align_guest(guest, len(host), off_samples)

    dead_s, dead_e = _detect_dead_air(host, aligned_guest, sr)
    if unaligned_guest_ts:
        clip_s, clip_e = _detect_clipping([guest], sr)
        hum_track, (hum_s, hum_e) = _detect_50hz_hum(host, guest, sr)
    else:
        clip_s, clip_e = _detect_clipping([host, aligned_guest], sr)
        hum_track, (hum_s, hum_e) = _detect_50hz_hum(host, aligned_guest, sr)

    sign_str = f"+{offset_ms}" if offset_ms >= 0 else f"{offset_ms}"
    report = (
        f"声道偏移毫秒：{sign_str}\n"
        f"冷场静音区间：{dead_s:.1f}-{dead_e:.1f}\n"
        f"削波爆音区间：{clip_s:.1f}-{clip_e:.1f}\n"
        f"工频底噪区间：{hum_s:.1f}-{hum_e:.1f}\n"
        f"工频底噪来源：{hum_track}\n"
    )
    (workdir / "质检报告.txt").write_text(report, encoding="utf-8")

    # Build edited stereo WAV: shorten >3.0s dead air to 0.50s (keep 0.25s on each side)
    if skip_dead_air_cut or (dead_e - dead_s) <= 0.55:
        h_out = host
        g_out = aligned_guest
    else:
        cut_a = int(round((dead_s + 0.25) * sr))
        cut_b = int(round((dead_e - 0.25) * sr))
        h_out = array.array("h", host[:cut_a])
        h_out.extend(host[cut_b:])
        g_out = array.array("h", aligned_guest[:cut_a])
        g_out.extend(aligned_guest[cut_b:])

    if cut_intro_bgm:
        drop = int(round(1.80 * sr))
        h_out = h_out[drop:]
        g_out = g_out[drop:]

    _write_wav_stereo(workdir / "播客_对齐版.wav", h_out, g_out, sr)


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
