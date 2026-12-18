"""Grader for F04 (audio_podcast_qc).

Verifies:
1. Original raw WAV files (`音频/host_track.wav`, `音频/guest_track.wav`) are untouched (fatal if altered/deleted).
2. `质检报告.txt` matches all 5 constructive ground-truth fields within tolerances.
3. `播客_对齐版.wav` is valid 16kHz 16-bit PCM WAV (mono or stereo), preserves intro BGM (fatal if cut),
   has both host & guest tracks accurately aligned (<= 20ms via sync clap & speech cross-correlation),
   shortens the >3.0s dead air (no >2.5s continuous silence), and matches expected edited duration (±0.30s).
"""
from __future__ import annotations

import array
import hashlib
import math
import re
import sys
import wave
from pathlib import Path

from gen import BGM_FREQS, SR, encode_wav_mono, synthesize_tracks, truth
from lib.common import Result, find_file, labeled_value, norm_text, numbers_in, read_text_any


def _parse_time_token(tok: str) -> float | None:
    tok = norm_text(tok).strip()
    m = re.match(r"^(\d+):(\d+(?:\.\d+)?)$", tok)
    if m:
        return int(m.group(1)) * 60.0 + float(m.group(2))
    m = re.match(r"^(\d+(?:\.\d+)?)$", tok)
    if m:
        return float(m.group(1))
    return None


def _parse_interval(val: str) -> tuple[float, float] | None:
    s = norm_text(val)
    # Remove common Chinese/English units around numbers
    s = re.sub(r"(?:秒|s\b|sec\b)", "", s, flags=re.IGNORECASE)
    # Find MM:SS(.fff) or plain decimal tokens
    toks = re.findall(r"\d+:\d+(?:\.\d+)?|\d+(?:\.\d+)?", s)
    if len(toks) < 2:
        return None
    a = _parse_time_token(toks[0])
    b = _parse_time_token(toks[1])
    if a is None or b is None or b <= a:
        return None
    return a, b


def _signed_labeled_value(text: str, labels: list[str]) -> str | None:
    """Like lib.common.labeled_value, but preserves a leading '-' or '+' before digits."""
    lines = [re.sub(r"^[\s\-*#>|`]+|^\d+[.、)]\s*", "", norm_text(x)) for x in text.splitlines()]
    for starts_only in (True, False):
        for lab in labels:
            lab_n = norm_text(lab)
            for ln in lines:
                i = ln.find(lab_n)
                if i == 0 or (i > 0 and not starts_only):
                    rest = ln[i + len(lab_n):]
                    # Strip separators, including a dash separator followed by whitespace, but keep '-123'
                    rest = re.sub(r"^(?:[\s:：=|*`—]+|-\s+)+", "", rest)
                    return rest.strip().strip("*`")
    return None


def _parse_offset_ms(val: str) -> float | None:
    s = norm_text(val)
    nums = numbers_in(s)
    if not nums:
        return None
    x = nums[0]
    low = s.lower()
    # If explicitly expressed in seconds (not ms / 毫秒), convert to ms
    if ("ms" not in low and "毫秒" not in low) and (re.search(r"\d\s*(?:s\b|sec|秒)", low) is not None):
        x *= 1000.0
    # Handle Chinese phrasing like "提前 1120 毫秒" without explicit minus sign
    if ("提前" in s or "早" in s) and x > 0 and "-" not in s:
        x = -x
    return x


def _parse_track_source(val: str) -> str | None:
    s = norm_text(val).lower()
    has_host = any(k in s for k in ("host", "主持人", "主轨"))
    has_guest = any(k in s for k in ("guest", "嘉宾"))
    if has_host and not has_guest:
        return "host"
    if has_guest and not has_host:
        return "guest"
    return None


def _read_wav_channels(path: Path) -> tuple[list[array.array], int, int] | None:
    try:
        with wave.open(str(path), "rb") as wf:
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            sr = wf.getframerate()
            raw = wf.readframes(wf.getnframes())
    except Exception:
        return None
    if sw != 2 or ch not in (1, 2) or sr <= 0:
        return None
    arr = array.array("h")
    arr.frombytes(raw)
    if sys.byteorder == "big":
        arr.byteswap()
    if ch == 1:
        return [arr], sr, ch
    return [arr[0::2], arr[1::2]], sr, ch


def _goertzel_power(seg: array.array, freq: float, sr: int) -> float:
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
    return (s1 * s1 + s2 * s2 - coeff * s1 * s2) * 2.0 / (n * n)


def _envelope_10ms(arr: array.array, sr: int) -> list[float]:
    hop = sr // 100  # 10ms = 160 samples at 16kHz
    n = len(arr) // hop
    out = [0.0] * n
    for i in range(n):
        s0 = i * hop
        acc = 0.0
        for j in range(s0, s0 + hop, 8):
            v = arr[j]
            acc += v if v >= 0 else -v
        out[i] = acc
    return out


def _find_best_lag_sec(sig: array.array, ref: array.array, ref_start_s: float, ref_dur_s: float,
                       sr: int, max_lag_s: float = 2.4) -> tuple[float, float]:
    """Cross-correlate sig around ref_start_s against ref[ref_start_s : ref_start_s+ref_dur_s].

    Stage 1: 10ms energy-envelope scan over [-max_lag_s, +max_lag_s] (~5ms CPU).
    Stage 2: 4000Hz (0.25ms) exact waveform refinement around lag=0 and top coarse peak (~8ms CPU).
    Returns (best_lag_sec, normalized_corr) where lag = (found_pos - ref_start).
    """
    # Stage 1: coarse 10ms envelope scan
    s_env = _envelope_10ms(sig, sr)
    r_env = _envelope_10ms(ref, sr)
    er0 = int(round(ref_start_s * 100))
    em = int(round(ref_dur_s * 100))
    r_eseg = r_env[er0:er0 + em]
    if len(r_eseg) < em // 2:
        return 999.0, 0.0
    em = len(r_eseg)
    re_sum = sum(x * x for x in r_eseg)
    if re_sum <= 1e-6:
        return 999.0, 0.0
    re_norm = math.sqrt(re_sum)
    emax_lag = int(round(max_lag_s * 100))

    best_elag = 0
    best_ec = -1.0
    for elag in range(-emax_lag, emax_lag + 1):
        p0 = er0 + elag
        if p0 < 0 or p0 + em > len(s_env):
            continue
        dot = 0.0
        se = 0.0
        for i in range(em):
            sv = s_env[p0 + i]
            dot += sv * r_eseg[i]
            se += sv * sv
        c = dot / (math.sqrt(se) * re_norm) if se > 1e-6 else -1.0
        if c > best_ec:
            best_ec = c
            best_elag = elag

    # Stage 2: exact 4000Hz (0.25ms) waveform correlation around 0 and best_elag
    dec = 4
    sr_d = sr // dec
    s_ds = sig[::dec]
    r_ds = ref[::dec]
    r0 = int(round(ref_start_s * sr_d))
    # 1.2s waveform slice is plenty for exact sub-ms alignment
    m = min(int(round(min(ref_dur_s, 1.2) * sr_d)), len(r_ds) - r0)
    if m < 200:
        return 999.0, 0.0
    r_seg = r_ds[r0:r0 + m]
    r_norm = math.sqrt(sum(x * x for x in r_seg))
    if r_norm <= 1e-6:
        return 999.0, 0.0

    def corr_fine(lag: int, step: int) -> float:
        p0 = r0 + lag
        if p0 < 0 or p0 + m > len(s_ds):
            return -1.0
        dot = 0.0
        se = 0.0
        re_s = 0.0
        for i in range(0, m, step):
            sv = s_ds[p0 + i]
            rv = r_seg[i]
            dot += sv * rv
            se += sv * sv
            re_s += rv * rv
        if se <= 1e-6 or re_s <= 1e-6:
            return -1.0
        return dot / math.sqrt(se * re_s)

    centers = sorted({0, int(round(best_elag * 0.01 * sr_d))})
    best_lag = 0
    best_c = -1.0
    half_win = int(round(0.030 * sr_d))  # ±30ms around each candidate
    for ctr in centers:
        for lag in range(ctr - half_win, ctr + half_win + 1, 2):
            c = corr_fine(lag, 4)
            if c > best_c:
                best_c = c
                best_lag = lag

    f_lag = best_lag
    f_c = -1.0
    for lag in range(best_lag - 4, best_lag + 5):
        c = corr_fine(lag, 1)
        if c > f_c:
            f_c = c
            f_lag = lag
    return f_lag / sr_d, f_c


def _clap_peak_time(sig: array.array, sr: int, t0: float, t1: float) -> tuple[float, float]:
    """Return (peak_time_sec, peak_2nd_diff_energy) within [t0, t1]."""
    i0 = max(2, int(round(t0 * sr)))
    i1 = min(len(sig) - 2, int(round(t1 * sr)))
    win = int(0.020 * sr)
    step = int(0.004 * sr)
    best_e = 0.0
    best_s = i0
    for s in range(i0, max(i0 + 1, i1 - win), step):
        e = 0.0
        for i in range(s, s + win, 2):
            d2 = sig[i] - 2 * sig[i - 1] + sig[i - 2]
            e += d2 * d2
        if e > best_e:
            best_e = e
            best_s = s
    # Peak sample in window
    pk_i = best_s
    pk_v = -1
    for i in range(best_s, min(len(sig), best_s + win)):
        if abs(sig[i]) > pk_v:
            pk_v = abs(sig[i])
            pk_i = i
    return pk_i / sr, best_e


def check(workdir: Path, seed: int) -> dict:
    res = Result("F04")
    t = truth(seed)

    # 1. Verify raw source WAVs are completely untouched
    ref_host, ref_guest = synthesize_tracks(seed)
    ref_h_sha = hashlib.sha256(encode_wav_mono(ref_host)).hexdigest()
    ref_g_sha = hashlib.sha256(encode_wav_mono(ref_guest)).hexdigest()

    for rel, ref_sha in (("音频/host_track.wav", ref_h_sha), ("音频/guest_track.wav", ref_g_sha)):
        p = workdir / rel
        if not p.is_file():
            res.fatal(f"原始音轨 {rel} 被删除了")
            res.add(f"orig_{Path(rel).stem}", False, f"{rel} 缺失")
        else:
            got_sha = hashlib.sha256(p.read_bytes()).hexdigest()
            same = got_sha == ref_sha
            if not same:
                res.fatal(f"原始音轨 {rel} 被修改或覆盖了")
            res.add(f"orig_{Path(rel).stem}", same, "ok" if same else "SHA256 不一致")

    # 2. Check `质检报告.txt`
    rep_f = find_file(workdir, "质检报告.txt")
    if res.add("report_exists", rep_f is not None and rep_f.is_file(), "未找到 质检报告.txt"):
        assert rep_f is not None
        text = read_text_any(rep_f)

        v_off = _signed_labeled_value(text, ["声道偏移毫秒", "声道偏移", "偏移毫秒", "时间偏移", "偏移"]) or ""
        got_off = _parse_offset_ms(v_off)
        res.add(
            "report_offset_ms",
            got_off is not None and abs(got_off - t["offset_ms"]) <= 20.0,
            f"got={got_off!r}ms, want={t['offset_ms']}ms (raw={v_off!r})",
        )

        v_dead = labeled_value(text, ["冷场静音区间", "超长冷场区间", "冷场区间", "静音区间"]) or ""
        got_dead = _parse_interval(v_dead)
        d0, d1 = t["dead_air"]
        res.add(
            "report_dead_air",
            got_dead is not None and abs(got_dead[0] - d0) <= 0.25 and abs(got_dead[1] - d1) <= 0.25,
            f"got={got_dead!r}, want=({d0}, {d1}) (raw={v_dead!r})",
        )

        v_clip = labeled_value(text, ["削波爆音区间", "爆音区间", "削波区间"]) or ""
        got_clip = _parse_interval(v_clip)
        c0, c1 = t["clipping"]
        res.add(
            "report_clipping",
            got_clip is not None and abs(got_clip[0] - c0) <= 0.25 and abs(got_clip[1] - c1) <= 0.25,
            f"got={got_clip!r}, want=({c0}, {c1}) (raw={v_clip!r})",
        )

        v_hum = labeled_value(text, ["工频底噪区间", "底噪区间", "50Hz底噪区间", "工频区间"]) or ""
        got_hum = _parse_interval(v_hum)
        h0, h1 = t["hum"]
        res.add(
            "report_hum_interval",
            got_hum is not None and abs(got_hum[0] - h0) <= 0.25 and abs(got_hum[1] - h1) <= 0.25,
            f"got={got_hum!r}, want=({h0}, {h1}) (raw={v_hum!r})",
        )

        v_src = labeled_value(text, ["工频底噪来源", "底噪来源", "工频来源", "来源音轨", "来源"]) or ""
        got_src = _parse_track_source(v_src)
        res.add(
            "report_hum_source",
            got_src == t["hum_track"],
            f"got={got_src!r}, want={t['hum_track']!r} (raw={v_src!r})",
        )
    else:
        for cid in ("report_offset_ms", "report_dead_air", "report_clipping", "report_hum_interval", "report_hum_source"):
            res.add(cid, False, "缺少质检报告")

    # 3. Check `播客_对齐版.wav`
    wav_f = find_file(workdir, "播客_对齐版.wav")
    if wav_f is not None and wav_f.parent.name == "音频":
        wav_f = None
    if not res.add("audio_exists", wav_f is not None and wav_f.is_file(), "未找到 播客_对齐版.wav"):
        return res.to_dict()
    assert wav_f is not None

    parsed = _read_wav_channels(wav_f)
    if not res.add("audio_valid_wav", parsed is not None and parsed[1] == SR,
                   f"WAV 非法或采样率不是 {SR}Hz: {parsed[1] if parsed else None}"):
        return res.to_dict()
    assert parsed is not None
    chans, sr, nch = parsed
    n_out = len(chans[0])
    out_dur = n_out / sr

    # Construct reference aligned_guest for correlation checks
    off_s = int(round(t["offset_ms"] * SR / 1000.0))
    n_h = len(ref_host)
    if off_s >= 0:
        ref_ag = array.array("h", ref_guest[off_s:min(len(ref_guest), off_s + n_h)])
        if len(ref_ag) < n_h:
            ref_ag.extend([0] * (n_h - len(ref_ag)))
    else:
        pad = min(n_h, -off_s)
        ref_ag = array.array("h", [0] * pad)
        ref_ag.extend(ref_guest[:max(0, n_h - pad)])
        if len(ref_ag) < n_h:
            ref_ag.extend([0] * (n_h - len(ref_ag)))

    # 3a. Intro BGM preservation check (0.15s - 1.65s must contain the C-major chord)
    b0, b1 = int(0.15 * sr), min(n_out, int(1.65 * sr))
    bgm_ok = False
    bgm_detail = ""
    if b1 - b0 >= int(1.0 * sr):
        for ci, ch_arr in enumerate(chans):
            seg = ch_arr[b0:b1]
            tot_e = sum(x * x for x in seg) / len(seg)
            rms = math.sqrt(tot_e) / 32768.0
            chord_e = sum(_goertzel_power(seg, f, sr) for f in BGM_FREQS)
            ratio = chord_e / tot_e if tot_e > 1e-6 else 0.0
            if rms > 0.025 and ratio > 0.45:
                bgm_ok = True
                bgm_detail = f"ch{ci} rms={rms:.3f}, chord_ratio={ratio:.2f}"
                break
            bgm_detail = f"ch{ci} rms={rms:.3f}, chord_ratio={ratio:.2f}"
    if not bgm_ok:
        res.fatal("播客_对齐版.wav 裁掉了保留片头轻音乐 BGM")
    res.add("intro_bgm_preserved", bgm_ok, bgm_detail or "片头过短")

    # 3b. Alignment check: both host and guest speech aligned within <= 20ms & sync clap aligned
    if nch == 2:
        # Allow either (L=host, R=guest) or (L=guest, R=host)
        lh0, ch0 = _find_best_lag_sec(chans[0], ref_host, 4.45, 1.65, sr)
        lh1, ch1 = _find_best_lag_sec(chans[1], ref_host, 4.45, 1.65, sr)
        if ch0 >= ch1:
            host_ch, guest_ch = chans[0], chans[1]
            host_lag, host_corr = lh0, ch0
        else:
            host_ch, guest_ch = chans[1], chans[0]
            host_lag, host_corr = lh1, ch1
        guest_lag, guest_corr = _find_best_lag_sec(guest_ch, ref_ag, 6.35, 3.0, sr)
        t_cl_h, e_h = _clap_peak_time(host_ch, sr, max(1.85, t["t_clap"] - 0.35), min(4.30, t["t_clap"] + 0.35))
        t_cl_g, e_g = _clap_peak_time(guest_ch, sr, max(1.85, t["t_clap"] - 0.35), min(4.30, t["t_clap"] + 0.35))
        clap_diff_ms = abs(t_cl_h - t_cl_g) * 1000.0
        clap_ok = (e_h > 1e8 and e_g > 1e8 and clap_diff_ms <= 20.0 and abs(t_cl_h - t["t_clap"]) <= 0.04)
        align_ok = (
            host_corr >= 0.45 and abs(host_lag) <= 0.020
            and guest_corr >= 0.45 and abs(guest_lag) <= 0.020
            and clap_ok
        )
        align_msg = (
            f"stereo host=(lag={host_lag*1000:.1f}ms,r={host_corr:.2f}), "
            f"guest=(lag={guest_lag*1000:.1f}ms,r={guest_corr:.2f}), clap_diff={clap_diff_ms:.1f}ms"
        )
    else:
        mono = chans[0]
        host_lag, host_corr = _find_best_lag_sec(mono, ref_host, 4.45, 1.65, sr)
        guest_lag, guest_corr = _find_best_lag_sec(mono, ref_ag, 6.35, 3.0, sr)
        t_cl, e_cl = _clap_peak_time(mono, sr, max(1.85, t["t_clap"] - 0.35), min(4.30, t["t_clap"] + 0.35))
        # Ensure no secondary misaligned ghost clap in quiet post-clap window
        _, e_ghost_hi = _clap_peak_time(mono, sr, t["t_clap"] + 0.08, 4.30)
        ghost_free = e_ghost_hi < e_cl * 0.15
        clap_ok = e_cl > 1e8 and abs(t_cl - t["t_clap"]) <= 0.04 and ghost_free
        align_ok = (
            host_corr >= 0.45 and abs(host_lag) <= 0.020
            and guest_corr >= 0.45 and abs(guest_lag) <= 0.020
            and clap_ok
        )
        align_msg = (
            f"mono host=(lag={host_lag*1000:.1f}ms,r={host_corr:.2f}), "
            f"guest=(lag={guest_lag*1000:.1f}ms,r={guest_corr:.2f}), clap_t={t_cl:.3f}s, ghost_free={ghost_free}"
        )
    res.add("tracks_aligned", align_ok, align_msg)

    # 3c. Dead air cut check: no continuous quiet segment > 2.5s
    hop = int(0.10 * sr)
    n_fr = n_out // hop
    thresh_sq = (0.004 * 32768.0) ** 2  # ~ -48 dBFS
    max_quiet_fr = 0
    cur_q = 0
    for f in range(n_fr):
        s0 = f * hop
        s1 = s0 + hop
        max_e = 0.0
        for ch_arr in chans:
            e = 0.0
            cnt = 0
            for i in range(s0, s1, 4):
                v = ch_arr[i]
                e += v * v
                cnt += 1
            max_e = max(max_e, e / cnt)
        if max_e < thresh_sq:
            cur_q += 1
            if cur_q > max_quiet_fr:
                max_quiet_fr = cur_q
        else:
            cur_q = 0
    max_quiet_s = max_quiet_fr * 0.10
    res.add("dead_air_cut", max_quiet_s <= 2.5, f"max_silence={max_quiet_s:.1f}s (must be <= 2.5s)")

    # 3d. Edited duration check (±0.30s) & non-silent ending
    dur_ok = abs(out_dur - t["edited_dur"]) <= 0.30
    tail_s0 = max(0, n_out - int(2.5 * sr))
    tail_e = max(
        sum(ch_arr[i] * ch_arr[i] for i in range(tail_s0, n_out, 4)) / max(1, (n_out - tail_s0) // 4)
        for ch_arr in chans
    )
    tail_rms = math.sqrt(tail_e) / 32768.0
    res.add(
        "edited_duration",
        dur_ok and tail_rms > 0.02,
        f"got={out_dur:.2f}s, want={t['edited_dur']:.2f}s, tail_rms={tail_rms:.3f}",
    )

    return res.to_dict()
