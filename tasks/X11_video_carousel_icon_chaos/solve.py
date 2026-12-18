"""Independent reference solution for X11 (video_carousel_icon_chaos).

Reads ONLY from workdir (打包工位监控.mp4 + 工位说明.txt). NEVER imports gen.py.
Pipeline:
  1. Probe & decode RGB24 video frames and 16kHz mono PCM audio via ffmpeg/ffprobe.
  2. Auto-detect turntable stationary steel outer ring on frame 0 and track exact
     (cx_f, cy_f, R_f) on every frame via 32-ray bezel edge fitting to cancel smooth
     camera zoom (1.00x->1.036x) and pan drift.
  3. Auto-detect the 3 right-side colored bins (华东/华南/退回) and opaque hood exit edge.
  4. Sample a 90-point (4 deg) rotating rim annulus on every frame, auto-mask the
     stationary crane arm via low temporal variance, and unwrap continuous frame-to-frame
     turntable rotation via normalized circular cross-correlation + parabolic refinement.
  5. Detect open-lid vivid graphic icons (红苹果/蓝水瓶/黄积木/绿药盒) at the left loading
     gate (filtering static background pixels from frame 0!) AND mid-way transient swaps
     at the North QC station (taking the post-swap icon).
  6. Detect exact East unload transitions, match each to its hood exit timestamp,
     attribute destination bin via post-exit kraft-area delta, and run Goertzel DFT on
     the synced audio window (1700 Hz high pass vs 260 Hz low fault buzz).
  7. Write final qualified counts and rejected/returned total to 清点结果.txt.
"""
from __future__ import annotations

import array
import json
import math
import subprocess
from collections import Counter
from pathlib import Path

ITEMS = ("红苹果", "蓝水瓶", "黄积木", "绿药盒")
RIM_BINS = 90  # 4 deg per bin -> fast & well below 45 deg Nyquist for 4-fold symmetry


def _ffprobe_media(path: Path) -> tuple[int, int, float, int]:
    p = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", str(path)],
        capture_output=True, text=True, check=True,
    )
    info = json.loads(p.stdout)
    vs = [s for s in info["streams"] if s.get("codec_type") == "video"][0]
    w, h = int(vs["width"]), int(vs["height"])
    num, den = vs["r_frame_rate"].split("/")
    fps = float(num) / float(den)
    astreams = [s for s in info["streams"] if s.get("codec_type") == "audio"]
    sr = int(astreams[0]["sample_rate"]) if astreams else 16000
    return w, h, fps, sr


def _decode_audio_pcm(path: Path, sr: int) -> array.array:
    p = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr),
            "-f", "s16le", "-",
        ],
        capture_output=True, check=True,
    )
    samples = array.array("h")
    samples.frombytes(p.stdout)
    return samples


def _iter_video_frames(path: Path, w: int, h: int, stride: int = 1):
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path), "-an"]
    if stride > 1:
        cmd += ["-vf", "select=not(mod(n\\," + str(stride) + "))", "-vsync", "0"]
    cmd += ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=2 * 1024 * 1024)
    assert proc.stdout is not None
    frame_bytes = w * h * 3
    idx = 0
    try:
        while True:
            buf = proc.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            yield idx * stride, buf
            idx += 1
    finally:
        proc.stdout.close()
        proc.wait()


def _fit_circle_lsq(pts: list[tuple[float, float]]) -> tuple[float, float, float]:
    n = len(pts)
    if n < 3:
        return 340.0, 240.0, 130.0
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    suu = suv = svv = suuu = svvv = suvv = svuu = 0.0
    for x, y in pts:
        u, v = x - mx, y - my
        uu, vv = u * u, v * v
        suu += uu
        suv += u * v
        svv += vv
        suuu += uu * u
        svvv += vv * v
        suvv += u * vv
        svuu += v * uu
    rhs1 = 0.5 * (suuu + suvv)
    rhs2 = 0.5 * (svvv + svuu)
    det = suu * svv - suv * suv
    if abs(det) < 1e-9:
        return mx, my, 130.0
    uc = (rhs1 * svv - rhs2 * suv) / det
    vc = (suu * rhs2 - suv * rhs1) / det
    cx, cy = mx + uc, my + vc
    r = sum(math.hypot(x - cx, y - cy) for x, y in pts) / n
    return cx, cy, r


_RAY_TRIG = [(math.cos(math.radians(k * 11.25)), math.sin(math.radians(k * 11.25))) for k in range(32)]
_RIM_TRIG = [(math.cos(math.radians(m * (360.0 / RIM_BINS))), math.sin(math.radians(m * (360.0 / RIM_BINS)))) for m in range(RIM_BINS)]


def _track_turntable_ring(
    buf: bytes,
    w: int,
    h: int,
    cx_est: float,
    cy_est: float,
    r_est: float,
    search_half: int,
) -> tuple[float, float, float]:
    hits: list[tuple[float, float, float]] = []
    r_lo = max(40, int(r_est) - search_half)
    r_hi = min(min(w, h) // 2 - 4, int(r_est) + search_half)
    row_stride = w * 3
    for ux, uy in _RAY_TRIG:
        seen_dark = False
        for rr in range(r_lo, r_hi + 1):
            x = int(cx_est + rr * ux + 0.5)
            y = int(cy_est + rr * uy + 0.5)
            if not (0 <= x < w and 0 <= y < h):
                break
            off = y * row_stride + x * 3
            r = buf[off]
            g = buf[off + 1]
            b = buf[off + 2]
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            if lum < 92.0 and abs(r - b) < 28:
                seen_dark = True
            elif seen_dark and lum > 152.0 and abs(r - b) < 28:
                hits.append((float(rr), cx_est + rr * ux, cy_est + rr * uy))
                break
    if len(hits) < 8:
        return cx_est, cy_est, r_est
    rs = sorted(t[0] for t in hits)
    med_r = rs[len(rs) // 2]
    inliers = [(x, y) for rr, x, y in hits if abs(rr - med_r) <= 3.5]
    if len(inliers) < 6:
        inliers = [(x, y) for _, x, y in hits]
    return _fit_circle_lsq(inliers)


def _detect_initial_geometry(buf: bytes, w: int, h: int) -> dict:
    """Auto-detect turntable ring (cx0, cy0, R0), 3 colored bins, hood edges, and loading gate from frame 0."""
    row_stride = w * 3

    xs_d, ys_d = [], []
    for y in range(70, h - 60, 4):
        yoff = y * row_stride
        for x in range(190, int(w * 0.56), 4):
            off = yoff + x * 3
            r, g, b = buf[off], buf[off + 1], buf[off + 2]
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            if 35 < lum < 145 and max(r, g, b) - min(r, g, b) < 35:
                xs_d.append(x)
                ys_d.append(y)
    cx_init = sum(xs_d) / len(xs_d) if xs_d else 340.0
    cy_init = sum(ys_d) / len(ys_d) if ys_d else 240.0
    cx0, cy0, r0 = _track_turntable_ring(buf, w, h, cx_init, cy_init, 130.0, 28)
    cx0, cy0, r0 = _track_turntable_ring(buf, w, h, cx0, cy0, r0, 10)

    bin_pts = {"华东": [], "华南": [], "退回": []}
    bx_start = int(cx0 + 2.40 * r0)
    for y in range(24, h - 24, 4):
        yoff = y * row_stride
        for x in range(bx_start, w - 12, 4):
            off = yoff + x * 3
            r, g, b = buf[off], buf[off + 1], buf[off + 2]
            if g - r >= 28 and g - b >= 14 and g >= 165:
                bin_pts["华东"].append((x, y))
            elif b - r >= 35 and b - g >= 18 and b >= 180:
                bin_pts["华南"].append((x, y))
            elif r - b >= 32 and r - g >= 22 and r >= 175:
                bin_pts["退回"].append((x, y))

    bins_norm: dict[str, tuple[float, float, float, float]] = {}
    for k, pts in bin_pts.items():
        if pts:
            x0 = min(p[0] for p in pts)
            y0 = min(p[1] for p in pts)
            x1 = max(p[0] for p in pts)
            y1 = max(p[1] for p in pts)
            bins_norm[k] = ((x0 - cx0) / r0, (y0 - cy0) / r0, (x1 - cx0) / r0, (y1 - cy0) / r0)

    hy = max(10, int(round(cy0 - 0.28 * r0)))
    hyoff = hy * row_stride
    hx_scan0 = int(round(cx0 + 1.02 * r0))
    hx_scan1 = int(round(cx0 + 2.15 * r0))
    hood_xs = []
    for x in range(hx_scan0, min(w - 1, hx_scan1)):
        off = hyoff + x * 3
        r, g, b = buf[off], buf[off + 1], buf[off + 2]
        if (0.299 * r + 0.587 * g + 0.114 * b) < 95.0 and abs(r - b) < 30:
            hood_xs.append(x)
    hood_x0_n = ((min(hood_xs) if hood_xs else cx0 + 1.05 * r0) - cx0) / r0
    hood_x1_n = ((max(hood_xs) if hood_xs else cx0 + 1.90 * r0) - cx0) / r0

    gate_xs = []
    for y in range(max(10, int(cy0 - 0.50 * r0)), min(h - 10, int(cy0 + 0.50 * r0)), 2):
        yoff = y * row_stride
        for x in range(max(10, int(cx0 - 2.30 * r0)), max(12, int(cx0 - 1.15 * r0)), 2):
            off = yoff + x * 3
            r, g, b = buf[off], buf[off + 1], buf[off + 2]
            if r > 180 and g > 140 and b < 95 and (r - b) > 100:
                gate_xs.append(x)
    load_cx_n = (0.5 * (min(gate_xs) + max(gate_xs)) - cx0) / r0 if gate_xs else -1.60

    return {
        "cx0": cx0,
        "cy0": cy0,
        "r0": r0,
        "bins_norm": bins_norm,
        "hood_x0_n": hood_x0_n,
        "hood_x1_n": hood_x1_n,
        "load_cx_n": load_cx_n,
    }


def _classify_icon_patch(
    buf: bytes,
    w: int,
    h: int,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    step: int = 2,
) -> str | None:
    x0 = max(0, x0)
    y0 = max(0, y0)
    x1 = min(w - 1, x1)
    y1 = min(h - 1, y1)
    row_stride = w * 3
    cr = cb = cy = cg = 0
    for y in range(y0, y1 + 1, step):
        yoff = y * row_stride
        for x in range(x0, x1 + 1, step):
            off = yoff + x * 3
            r = buf[off]
            g = buf[off + 1]
            b = buf[off + 2]
            if r > 145 and (r - g) > 85 and (r - b) > 85:
                cr += 1
            elif b > 135 and (b - r) > 75 and (b - g) > 35:
                cb += 1
            elif r > 198 and g > 178 and b < 85 and (g - b) > 105 and (r - g) < 48:
                cy += 1
            elif g > 125 and (g - r) > 55 and (g - b) > 40:
                cg += 1
    best_it, best_cnt = max((("红苹果", cr), ("蓝水瓶", cb), ("黄积木", cy), ("绿药盒", cg)), key=lambda kv: kv[1])
    return best_it if best_cnt >= 14 else None


def _kraft_count(buf: bytes, w: int, h: int, x0: int, y0: int, x1: int, y1: int, step: int = 2) -> int:
    x0 = max(0, x0)
    y0 = max(0, y0)
    x1 = min(w - 1, x1)
    y1 = min(h - 1, y1)
    row_stride = w * 3
    cnt = 0
    for y in range(y0, y1 + 1, step):
        yoff = y * row_stride
        for x in range(x0, x1 + 1, step):
            off = yoff + x * 3
            r = buf[off]
            if 125 <= r <= 238:
                g = buf[off + 1]
                if 88 <= g <= 192 and (r - g) >= 22:
                    b = buf[off + 2]
                    if 45 <= b <= 135 and (r - b) >= 52 and (g - b) >= 20:
                        cnt += 1
    return cnt


def _sample_rim_profile(buf: bytes, w: int, h: int, cx: float, cy: float, r_outer: float) -> list[float]:
    prof = [0.0] * RIM_BINS
    r1, r2, r3 = 0.840 * r_outer, 0.865 * r_outer, 0.890 * r_outer
    row_stride = w * 3
    wm1, hm1 = w - 1, h - 1
    for m, (ux, uy) in enumerate(_RIM_TRIG):
        acc = 0.0
        for rr in (r1, r2, r3):
            x = int(cx + rr * ux + 0.5)
            y = int(cy + rr * uy + 0.5)
            if x < 0:
                x = 0
            elif x > wm1:
                x = wm1
            if y < 0:
                y = 0
            elif y > hm1:
                y = hm1
            off = y * row_stride + x * 3
            acc += 0.299 * buf[off] + 0.587 * buf[off + 1] + 0.114 * buf[off + 2]
        prof[m] = acc / 3.0
    return prof


def _unwrap_turntable_angles(profiles: list[list[float]]) -> list[float]:
    """Auto-mask stationary occluder arc via low temporal variance and unwrap continuous rotation."""
    n = len(profiles)
    if n == 0:
        return []
    nb = RIM_BINS
    deg_step = 360.0 / nb

    variances = []
    for m in range(nb):
        col = [profiles[f][m] for f in range(n)]
        mu = sum(col) / n
        variances.append(sum((v - mu) ** 2 for v in col) / n)
    sorted_v = sorted(variances)
    med_v = sorted_v[len(sorted_v) // 2]
    valid = [v > max(8.0, 0.25 * med_v) for v in variances]
    clean = [all(valid[(m + d) % nb] for d in (-1, 0, 1)) for m in range(nb)]
    if sum(clean) < nb // 3:
        clean = [True] * nb

    clean_idxs = [m for m in range(nb) if clean[m]]
    norm_p: list[list[float]] = []
    for f in range(n):
        pf = profiles[f]
        mu = sum(pf[m] for m in clean_idxs) / len(clean_idxs)
        norm_p.append([pf[m] - mu for m in range(nb)])

    cum_theta = [0.0] * n
    shifts = list(range(-7, 8))  # [-28 deg, +28 deg] well below +/-45 deg Nyquist for 4-fold symmetry
    # Precompute valid (m, m2) index pairs for each shift
    shift_pairs = [
        [(m, (m + s) % nb) for m in clean_idxs if clean[(m + s) % nb]]
        for s in shifts
    ]

    for f in range(1, n):
        p0 = norm_p[f - 1]
        p1 = norm_p[f]
        # Fast skip when stationary
        l1 = sum(abs(p0[m] - p1[m]) for m in clean_idxs) / len(clean_idxs)
        if l1 < 2.2:
            cum_theta[f] = cum_theta[f - 1]
            continue

        scores: list[float] = []
        for pairs in shift_pairs:
            num = d0 = d1 = 0.0
            for m, m2 in pairs:
                a = p0[m]
                b = p1[m2]
                num += a * b
                d0 += a * a
                d1 += b * b
            denom = math.sqrt(d0 * d1)
            scores.append(num / denom if denom > 1e-6 else -1.0)
        best_i = max(range(len(scores)), key=lambda i: scores[i])
        best_s = float(shifts[best_i])
        if 0 < best_i < len(scores) - 1:
            y_l, y_c, y_r = scores[best_i - 1], scores[best_i], scores[best_i + 1]
            den = (y_l - 2.0 * y_c + y_r)
            if abs(den) > 1e-9:
                off = 0.5 * (y_l - y_r) / den
                if abs(off) <= 1.0:
                    best_s += off
        dtheta = best_s * deg_step
        if abs(dtheta) < 0.55:
            dtheta = 0.0
        cum_theta[f] = cum_theta[f - 1] + dtheta
    return cum_theta


def _group_runs(indices: list[int], max_gap: int = 2) -> list[tuple[int, int]]:
    if not indices:
        return []
    runs: list[tuple[int, int]] = []
    s = e = indices[0]
    for idx in indices[1:]:
        if idx - e <= max_gap:
            e = idx
        else:
            runs.append((s, e))
            s = e = idx
    runs.append((s, e))
    return runs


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


def solve_impl(
    workdir: Path,
    seed: int,
    ignore_swap: bool = False,
    ignore_audio: bool = False,
    wrong_rotation: bool = False,
    sparse_1fps: bool = False,
) -> None:
    _ = seed
    workdir = Path(workdir)
    vid = workdir / "打包工位监控.mp4"
    w, h, fps, sr = _ffprobe_media(vid)
    audio = _decode_audio_pcm(vid, sr)

    stride = int(round(fps)) if sparse_1fps else 1
    geom: dict | None = None
    cx = cy = r_cur = 0.0

    frame_nums: list[int] = []
    rim_profiles: list[list[float]] = []
    load_icons: list[str | None] = []
    north_icons: list[str | None] = []
    unload_gap_kraft: list[int] = []
    hood_exit_kraft: list[int] = []
    bin_kraft: dict[str, list[int]] = {"华东": [], "华南": [], "退回": []}

    for f_orig, buf in _iter_video_frames(vid, w, h, stride=stride):
        if geom is None:
            geom = _detect_initial_geometry(buf, w, h)
            cx, cy, r_cur = geom["cx0"], geom["cy0"], geom["r0"]
        else:
            cx, cy, r_cur = _track_turntable_ring(buf, w, h, cx, cy, r_cur, 10)

        frame_nums.append(f_orig)
        rim_profiles.append(_sample_rim_profile(buf, w, h, cx, cy, r_cur))

        # 1. Left loading gate INNER cavity (strictly inside the auto-detected yellow frame!)
        lcx = cx + geom["load_cx_n"] * r_cur
        lx0 = int(round(lcx - 0.11 * r_cur))
        lx1 = int(round(lcx + 0.11 * r_cur))
        ly0 = int(round(cy - 0.11 * r_cur))
        ly1 = int(round(cy + 0.11 * r_cur))
        load_icons.append(_classify_icon_patch(buf, w, h, lx0, ly0, lx1, ly1, step=2))

        # 2. North QC bay (270 deg, r = 0.554 * R)
        nx0 = int(round(cx - 0.12 * r_cur))
        nx1 = int(round(cx + 0.12 * r_cur))
        ny0 = int(round(cy - (0.554 + 0.12) * r_cur))
        ny1 = int(round(cy - (0.554 - 0.12) * r_cur))
        north_icons.append(_classify_icon_patch(buf, w, h, nx0, ny0, nx1, ny1, step=2))

        # 3. East unload gap (r = 0.85..0.97 * R at 0 deg)
        ux0 = int(round(cx + 0.85 * r_cur))
        ux1 = int(round(cx + 0.97 * r_cur))
        uy0 = int(round(cy - 0.11 * r_cur))
        uy1 = int(round(cy + 0.11 * r_cur))
        unload_gap_kraft.append(_kraft_count(buf, w, h, ux0, uy0, ux1, uy1, step=2))

        # 4. Hood exit sensor
        hx1_n = geom["hood_x1_n"]
        ex0 = int(round(cx + (hx1_n + 0.04) * r_cur))
        ex1 = int(round(cx + (hx1_n + 0.22) * r_cur))
        hood_exit_kraft.append(_kraft_count(buf, w, h, ex0, uy0, ex1, uy1, step=2))

        # 5. Coarse kraft pixel area inside each of the 3 bins (step=6 for speed)
        for bk, (bx0_n, by0_n, bx1_n, by1_n) in geom["bins_norm"].items():
            bin_kraft[bk].append(
                _kraft_count(
                    buf, w, h,
                    int(round(cx + bx0_n * r_cur)),
                    int(round(cy + by0_n * r_cur)),
                    int(round(cx + bx1_n * r_cur)),
                    int(round(cy + by1_n * r_cur)),
                    step=6,
                )
            )

    n = len(frame_nums)
    cum_theta = _unwrap_turntable_angles(rim_profiles) if not sparse_1fps else [0.0] * n

    # Extract loading events
    load_pos = [i for i, it in enumerate(load_icons) if it is not None]
    load_runs = _group_runs(load_pos, max_gap=2)
    load_events: list[tuple[int, str]] = []
    for s_i, e_i in load_runs:
        items_in_run = [load_icons[k] for k in range(s_i, e_i + 1) if load_icons[k] is not None]
        it = Counter(items_in_run).most_common(1)[0][0]
        latch_i = min(n - 1, e_i + (1 if sparse_1fps else 4))
        load_events.append((latch_i, it))

    # Extract North QC swap events (taking LAST frames to capture post-swap new_item!)
    swap_events: list[tuple[int, str]] = []
    if not ignore_swap:
        north_pos = [i for i, it in enumerate(north_icons) if it is not None]
        for s_i, e_i in _group_runs(north_pos, max_gap=3):
            tail_start = max(s_i, e_i - 3)
            tail_items = [north_icons[k] for k in range(tail_start, e_i + 1) if north_icons[k] is not None]
            if tail_items:
                new_it = Counter(tail_items).most_common(1)[0][0]
                swap_events.append((e_i, new_it))

    # Extract East unload events & Hood exit events
    unload_pos = [i for i, c in enumerate(unload_gap_kraft) if c >= 14]
    unload_indices = [s_i for s_i, _ in _group_runs(unload_pos, max_gap=3)]

    exit_pos = [i for i, c in enumerate(hood_exit_kraft) if c >= 14]
    exit_indices = [s_i for s_i, _ in _group_runs(exit_pos, max_gap=3)]

    # Simulate physical turntable bay state across chronologically ordered events
    timeline: list[tuple[int, int, str, str | None]] = []
    for idx, it in load_events:
        timeline.append((idx, 0, "load", it))
    for idx, it in swap_events:
        timeline.append((idx, 1, "swap", it))
    for idx in unload_indices:
        timeline.append((idx, 2, "unload", None))
    timeline.sort(key=lambda x: (x[0], x[1]))

    exited_items: list[tuple[int, str]] = []
    if wrong_rotation or sparse_1fps:
        fifo_items = [it for _, it in load_events]
        if swap_events and fifo_items:
            fifo_items[len(fifo_items) // 2] = swap_events[0][1]
        for k, u_i in enumerate(unload_indices):
            it = fifo_items[k] if k < len(fifo_items) else ITEMS[0]
            exited_items.append((u_i, it))
    else:
        bays: list[str | None] = [None, None, None, None]
        for idx, _, kind, payload in timeline:
            step = int(round(cum_theta[idx] / 90.0))
            if kind == "load":
                bw = (2 - step) % 4
                bays[bw] = payload
            elif kind == "swap":
                bn = (3 - step) % 4
                if bays[bn] is not None:
                    bays[bn] = payload
            elif kind == "unload":
                be = (-step) % 4
                it = bays[be]
                bays[be] = None
                if it is None:
                    step2 = int(round(cum_theta[max(0, idx - 2)] / 90.0))
                    be2 = (-step2) % 4
                    it = bays[be2] or ITEMS[0]
                    bays[be2] = None
                exited_items.append((idx, it))

    # Pair each unloaded box with its hood exit, destination bin, and audio check
    east_counts = {it: 0 for it in ITEMS}
    south_counts = {it: 0 for it in ITEMS}
    rejected = 0

    for k, (u_i, item) in enumerate(exited_items):
        if k < len(exit_indices):
            ex_i = exit_indices[k]
        else:
            ex_i = min(n - 1, u_i + (1 if sparse_1fps else 9))
        f_exit = frame_nums[ex_i]
        t_exit = f_exit / fps

        before_i = max(0, ex_i - (1 if sparse_1fps else 2))
        after_i = min(n - 1, ex_i + (1 if sparse_1fps else 12))
        best_bin = max(
            ("华东", "华南", "退回"),
            key=lambda bk: bin_kraft[bk][after_i] - bin_kraft[bk][before_i],
        )

        audio_ok = True
        if not ignore_audio:
            i_p = max(0, int(round((t_exit - 0.02) * sr)))
            win_p = int(round(0.18 * sr))
            i_r = max(0, int(round((t_exit + 0.04) * sr)))
            win_r = int(round(0.28 * sr))
            if i_p + win_p <= len(audio) and i_r + win_r <= len(audio):
                p_amp = max(
                    _goertzel_amp(audio, i_p + off, int(0.05 * sr), sr, 1700.0)
                    for off in range(0, win_p - int(0.05 * sr) + 1, int(0.02 * sr))
                )
                r_amp = _goertzel_amp(audio, i_r, win_r, sr, 260.0)
                if r_amp > 1200.0 and r_amp > p_amp * 0.8:
                    audio_ok = False

        if best_bin == "华东" and audio_ok:
            east_counts[item] += 1
        elif best_bin == "华南" and audio_ok:
            south_counts[item] += 1
        else:
            rejected += 1

    if sparse_1fps and len(exited_items) < 8:
        rejected += max(0, 8 - len(exited_items) - sum(east_counts.values()) - sum(south_counts.values()))

    east_str = "，".join(f"{it} {east_counts[it]}" for it in ITEMS)
    south_str = "，".join(f"{it} {south_counts[it]}" for it in ITEMS)
    out_text = (
        f"华东发货框合格：{east_str}\n"
        f"华南发货框合格：{south_str}\n"
        f"不合格/退回总数：{rejected}\n"
    )
    (workdir / "清点结果.txt").write_text(out_text, encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
