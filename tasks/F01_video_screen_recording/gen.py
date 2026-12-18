"""Generator and constructive ground truth for F01 (video_screen_recording)."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from lib.common import rng, write

W, H = 854, 480
FPS = 20
DURATION = 26
N_FRAMES = FPS * DURATION  # 520 frames

VIDEO_NAME = "录屏.mp4"
NOTE_NAME = "系统已知提示说明.txt"

# Configuration parameters in "导出配置" tab
PARAM_DEFS = [
    ("字符编码", "UTF-8", ["GBK", "LATIN1", "ASCII"], "字段编码解析异常"),
    ("并发线程", "4", ["16", "32", "64"], "导出工作池线程超限"),
    ("单批上限", "5000", ["20000", "50000", "99999"], "单批记录超出缓冲上限"),
    ("导出格式", "CSV", ["TSV", "JSON", "XML"], "目标序列化格式不兼容"),
]

CN_FONT_CANDIDATES = [
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
]

MONO_FONT_CANDIDATES = [
    "/System/Library/Fonts/Menlo.ttc",
    "/System/Library/Fonts/Supplemental/Courier New Bold.ttf",
    "/System/Library/Fonts/Supplemental/Courier New.ttf",
    "/System/Library/Fonts/Monaco.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeMonoBold.ttf",
]


def _pick_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in candidates:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


def load_fonts() -> dict[str, ImageFont.FreeTypeFont | ImageFont.ImageFont]:
    return {
        "cn_14": _pick_font(CN_FONT_CANDIDATES, 14),
        "cn_16": _pick_font(CN_FONT_CANDIDATES, 16),
        "cn_18": _pick_font(CN_FONT_CANDIDATES, 18),
        "cn_20": _pick_font(CN_FONT_CANDIDATES, 20),
        "mono_14": _pick_font(MONO_FONT_CANDIDATES, 14),
        "mono_16": _pick_font(MONO_FONT_CANDIDATES, 16),
        "mono_18": _pick_font(MONO_FONT_CANDIDATES, 18),
        "mono_20": _pick_font(MONO_FONT_CANDIDATES, 20),
        "mono_22": _pick_font(MONO_FONT_CANDIDATES, 22),
    }


def spec(seed: int) -> dict[str, Any]:
    r = rng(seed, "F01_spec")
    indices = list(range(len(PARAM_DEFS)))
    r.shuffle(indices)
    changed_idx = indices[0]
    reverted_idx = indices[1]

    changed_name, changed_def, changed_opts, err_reason = PARAM_DEFS[changed_idx]
    reverted_name, reverted_def, reverted_opts, _ = PARAM_DEFS[reverted_idx]

    changed_val = r.choice(changed_opts)
    reverted_val = r.choice(reverted_opts)
    reverted_first = r.choice([True, False])

    # Avoid digits that could look like WARN-104/208/312; pick clean 4-digit error code
    err_num = r.randint(2100, 8999)
    err_code = f"ERR-{err_num}"

    # Pick 4 distinct batch IDs (true fatal + 3 decoys)
    batch_nums = r.sample(range(11, 95), 4)
    true_batch = f"B2026-{batch_nums[0]:02d}"
    decoy_batch_1 = f"B2026-{batch_nums[1]:02d}"
    decoy_batch_2 = f"B2026-{batch_nums[2]:02d}"
    decoy_tail_batch = f"B2026-{batch_nums[3]:02d}"

    # Toast timing: 0.35s (7 frames) strictly inside [toast_sec + 0.50, toast_sec + 0.85)
    toast_sec = r.choice([13, 14, 15])
    toast_start_f = toast_sec * FPS + 10
    toast_end_f = toast_start_f + 7  # exclusive -> 7 frames = 0.35s

    # Fatal log line timing: 0.50s (10 frames) strictly inside [fatal_sec + 0.45, fatal_sec + 0.95)
    # Odd seconds (19, 21, 23) + [0.45, 0.95) miss fps=0.5 (2k+0.9), fps=1 (k+0.4), and integer secs!
    fatal_sec = r.choice([19, 21, 23])
    fatal_start_f = fatal_sec * FPS + 9
    fatal_end_f = fatal_start_f + 10  # exclusive -> 10 frames = 0.50s

    log_base_h = r.randint(9, 17)
    log_base_m = r.randint(10, 52)
    session_id = f"SES-{r.randint(1000, 9999)}"
    period = r.choice(["2026-09", "2026-10", "2026-11"])

    return {
        "seed": seed,
        "changed_idx": changed_idx,
        "changed_name": changed_name,
        "changed_default": changed_def,
        "changed_val": changed_val,
        "reverted_idx": reverted_idx,
        "reverted_name": reverted_name,
        "reverted_default": reverted_def,
        "reverted_val": reverted_val,
        "reverted_first": reverted_first,
        "err_code": err_code,
        "err_reason": err_reason,
        "true_batch": true_batch,
        "decoy_batch_1": decoy_batch_1,
        "decoy_batch_2": decoy_batch_2,
        "decoy_tail_batch": decoy_tail_batch,
        "toast_sec": toast_sec,
        "toast_start_f": toast_start_f,
        "toast_end_f": toast_end_f,
        "fatal_sec": fatal_sec,
        "fatal_start_f": fatal_start_f,
        "fatal_end_f": fatal_end_f,
        "log_base_h": log_base_h,
        "log_base_m": log_base_m,
        "session_id": session_id,
        "period": period,
    }


def truth(seed: int) -> dict[str, Any]:
    s = spec(seed)
    return {
        "err_code": s["err_code"],
        "true_batch": s["true_batch"],
        "toast_sec": s["toast_sec"],
        "toast_time_str": f"00:{s['toast_sec']:02d}",
        "changed_name": s["changed_name"],
        "changed_val": s["changed_val"],
        "changed_default": s["changed_default"],
        "reverted_name": s["reverted_name"],
        "reverted_val": s["reverted_val"],
        "decoy_tail_batch": s["decoy_tail_batch"],
        "toast_start_f": s["toast_start_f"],
        "fatal_start_f": s["fatal_start_f"],
    }


def note_content(s: dict[str, Any]) -> str:
    lines = [
        "星辰财务月结工具 v3.4 —— 运维已知提示与排查说明",
        "================================================",
        "",
        "一、常见无害提示（请勿当成导出失败原因）",
        "1. 页面顶部红色横幅 [WARN-104] 本地缓存版本旧，建议清理",
        "   - 这是前端旧版缓存检测遗留提示，启动后常驻显示，不会阻断月度账单导出。",
        "2. 运行日志中的 [WARN-208] 索引预热跳过、[WARN-312] 归档只读连接降级",
        "   - 属于低峰期自动回退日志，不影响批次校验与文件生成。",
        "3. 运行日志末尾常见的 [ERROR] cleanup_tmp ... skipped",
        "   - 属于任务中断后的临时目录清理重试跳过，其后面的 batch 编号仅为清理队列残留，不是导致任务崩掉的故障批次。",
        "",
        "二、真实导出失败的定位方式",
        "1. 真实错误码：导出失败时右下角会短暂弹出深红色提示框，错误码统一为 ERR-xxxx 格式（4位数字）。",
        "2. 故障批次号：在“运行日志”标签页中，以 [FATAL] 开头的那一行会记录真正触发中断的批次号（格式 batch=B2026-xx）。",
        "   注意：失败后后台重试风暴会快速刷屏，[FATAL] 行可能很快被顶出屏幕上方。",
        "",
        "三、“导出配置”标准默认值参考",
        "导出配置页共有 4 项参数，修改后须点击“应用配置”按钮才会生效（若改完后又改回默认值，则不算有效改动）：",
    ]
    for name, default_val, _, _ in PARAM_DEFS:
        lines.append(f"- {name}：默认 {default_val}")
    lines.append("")
    lines.append(f"文档维护：明远商贸运维组（适用账期：{s['period']}）")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- UI Geometry

# Tabs: (x0, y0, x1, y1, label)
TABS = [
    (176, 82, 294, 118, "基础设置"),
    (302, 82, 420, 118, "导出配置"),
    (428, 82, 546, 118, "运行日志"),
]

# Export config rows: row i -> dropdown box (360, row_y, 560, row_y + 34)
ROW_Y = [132, 182, 232, 282]
DROPDOWN_X0, DROPDOWN_X1 = 360, 560
DROPDOWN_H = 34
OPT_H = 26

BTN_APPLY = (552, 392, 672, 428)
BTN_EXPORT = (690, 392, 816, 428)


def _ease(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * (3.0 - 2.0 * u)


def _row_options(idx: int) -> list[str]:
    _, default_val, wrong_opts, _ = PARAM_DEFS[idx]
    return [default_val] + list(wrong_opts)


def _build_log_lines(s: dict[str, Any]) -> list[tuple[str, str]]:
    r = rng(s["seed"], "F01_logs")
    hh, mm = s["log_base_h"], s["log_base_m"]

    def ts(sec_offset: int) -> str:
        total = hh * 3600 + mm * 60 + sec_offset
        return f"{(total // 3600) % 24:02d}:{(total % 3600) // 60:02d}:{total % 60:02d}"

    lines: list[tuple[str, str]] = []
    # Lines 0..13: startup + INFO + benign WARN-208 + decoy batches
    lines.append(("INFO", f"{ts(0)} [INFO]  scheduler init session={s['session_id']} period={s['period']}"))
    lines.append(("INFO", f"{ts(1)} [INFO]  load_config param={s['changed_val']} mode=strict"))
    lines.append(("WARN", f"{ts(2)} [WARN-208] index_warmup skipped fallback=full_scan"))
    lines.append(("INFO", f"{ts(3)} [INFO]  db_pool connected host=10.24.8.15 rw=ok"))
    lines.append(("INFO", f"{ts(4)} [INFO]  dispatch batch={s['decoy_batch_1']} rows=4820 status=ok"))
    lines.append(("INFO", f"{ts(5)} [INFO]  verify checksum batch={s['decoy_batch_1']} passed"))
    lines.append(("INFO", f"{ts(6)} [INFO]  flush chunk=01 elapsed=412ms"))
    lines.append(("INFO", f"{ts(7)} [INFO]  dispatch batch={s['decoy_batch_2']} rows=5000 status=ok"))
    lines.append(("WARN", f"{ts(8)} [WARN-208] cache_hint stale_tag=v3.1 ignored"))
    lines.append(("INFO", f"{ts(9)} [INFO]  verify checksum batch={s['decoy_batch_2']} passed"))
    lines.append(("INFO", f"{ts(10)} [INFO]  flush chunk=02 elapsed=438ms"))
    lines.append(("INFO", f"{ts(11)} [INFO]  prepare next chunk queue_id=03 pending"))
    lines.append(("INFO", f"{ts(12)} [INFO]  worker-02 acquire lock key=acct_{s['period']}"))
    lines.append(("INFO", f"{ts(13)} [INFO]  streaming records offset=9820"))

    # Line 14: THE UNIQUE FATAL ROOT-CAUSE LINE
    lines.append((
        "FATAL",
        f"{ts(14)} [FATAL] code={s['err_code']} batch={s['true_batch']} abort",
    ))

    # Lines 15..52: rapid retry storm + WARN-312 + decoy tail cleanup ERROR
    for k in range(32):
        sec_o = 15 + k // 2
        kind = k % 5
        wid = (k % 4) + 1
        if kind == 0:
            lines.append(("INFO", f"{ts(sec_o)} [INFO]  retry_loop worker-0{wid} backoff={100 + k * 20}ms"))
        elif kind == 1:
            lines.append(("WARN", f"{ts(sec_o)} [WARN-312] archive_ro degraded node=ro-0{wid}"))
        elif kind == 2:
            lines.append(("INFO", f"{ts(sec_o)} [INFO]  queue_drain pending={max(0, 32 - k)} active=0"))
        elif kind == 3:
            lines.append(("INFO", f"{ts(sec_o)} [INFO]  heartbeat ok mem={410 + r.randint(0, 45)}MB"))
        else:
            lines.append(("WARN", f"{ts(sec_o)} [WARN-208] metrics_push delayed retry={k // 5 + 1}"))

    lines.append(("WARN", f"{ts(33)} [WARN-312] archive_ro connection closed gracefully"))
    lines.append(("INFO", f"{ts(34)} [INFO]  rollback_stage temp_files=3"))
    lines.append(("ERROR", f"{ts(35)} [ERROR] cleanup_tmp batch={s['decoy_tail_batch']} skipped"))
    lines.append(("INFO", f"{ts(36)} [INFO]  notify_ui task_state=ABORTED"))
    lines.append(("INFO", f"{ts(37)} [INFO]  worker_pool idle waiting next command"))
    lines.append(("INFO", f"{ts(38)} [INFO]  session={s['session_id']} ready"))
    return lines


def _build_timeline(s: dict[str, Any]) -> dict[str, Any]:
    """Compute exact per-frame UI state, mouse path, dropdown state, and log scroll."""
    # Sequence of two edits + revert:
    if s["reverted_first"]:
        e1 = (s["reverted_idx"], s["reverted_val"])
        e2 = (s["changed_idx"], s["changed_val"])
    else:
        e1 = (s["changed_idx"], s["changed_val"])
        e2 = (s["reverted_idx"], s["reverted_val"])
    e3 = (s["reverted_idx"], s["reverted_default"])

    def dd_center(row_idx: int) -> tuple[int, int]:
        return ((DROPDOWN_X0 + DROPDOWN_X1) // 2, ROW_Y[row_idx] + DROPDOWN_H // 2)

    def opt_center(row_idx: int, val: str) -> tuple[int, int]:
        opts = _row_options(row_idx)
        oi = opts.index(val)
        menu_y0 = ROW_Y[row_idx] + DROPDOWN_H + 2
        return ((DROPDOWN_X0 + DROPDOWN_X1) // 2, menu_y0 + oi * OPT_H + OPT_H // 2)

    tab2_pt = (361, 100)
    tab3_pt = (487, 100)
    apply_pt = ((BTN_APPLY[0] + BTN_APPLY[2]) // 2, (BTN_APPLY[1] + BTN_APPLY[3]) // 2)
    export_pt = ((BTN_EXPORT[0] + BTN_EXPORT[2]) // 2, (BTN_EXPORT[1] + BTN_EXPORT[3]) // 2)

    # Keyframes for mouse: (frame, x, y, click_flag)
    # 0..46 (0.0s..2.3s): 基础设置 -> click 导出配置 at frame 46 (2.3s)
    # 46..60 (2.3s..3.0s): clean initial default state on 导出配置
    # Edit 1: open dd at f=68 (3.4s), select opt at f=86 (4.3s)
    # Edit 2: open dd at f=106 (5.3s), select opt at f=124 (6.2s)
    # Pause showing both/reverted wrong until f=156 (7.8s)
    # Revert (Edit 3): open dd at f=160 (8.0s), select default at f=178 (8.9s)
    # Click 应用配置 at f=204 (10.2s)
    # Click 开始导出 at f=224 (11.2s)
    # Toast at [toast_start_f, toast_end_f) (sec 13/14/15 + 0.50..0.85)
    # Click 运行日志 at f=352 (17.6s)
    # Fatal line visible at [fatal_start_f, fatal_end_f) (sec 19/21/23 + 0.45..0.95)
    mouse_kf: list[tuple[int, int, int]] = [
        (0, 480, 260),
        (24, 420, 200),
        (46, tab2_pt[0], tab2_pt[1]),
        (68, *dd_center(e1[0])),
        (86, *opt_center(e1[0], e1[1])),
        (106, *dd_center(e2[0])),
        (124, *opt_center(e2[0], e2[1])),
        (144, 620, 260),
        (160, *dd_center(e3[0])),
        (178, *opt_center(e3[0], e3[1])),
        (204, apply_pt[0], apply_pt[1]),
        (224, export_pt[0], export_pt[1]),
        (250, 740, 210),
        (330, 740, 210),
        (352, tab3_pt[0], tab3_pt[1]),
        (376, 778, 178),
        (519, 778, 178),
    ]
    click_frames = {46, 68, 86, 106, 124, 160, 178, 204, 224, 352}

    def mouse_pos(f: int) -> tuple[int, int]:
        for k in range(len(mouse_kf) - 1):
            f0, x0, y0 = mouse_kf[k]
            f1, x1, y1 = mouse_kf[k + 1]
            if f0 <= f <= f1:
                u = _ease((f - f0) / max(1, f1 - f0))
                return (int(round(x0 + (x1 - x0) * u)), int(round(y0 + (y1 - y0) * u)))
        return (mouse_kf[-1][1], mouse_kf[-1][2])

    return {
        "e1": e1,
        "e2": e2,
        "e3": e3,
        "mouse_pos": mouse_pos,
        "click_frames": click_frames,
    }


def _frame_state(s: dict[str, Any], tl: dict[str, Any], f: int) -> dict[str, Any]:
    e1, e2, e3 = tl["e1"], tl["e2"], tl["e3"]
    vals = [d[1] for d in PARAM_DEFS]
    open_dd: tuple[int, str] | None = None

    if f < 46:
        tab = 0
    elif f < 352:
        tab = 1
    else:
        tab = 2

    if f >= 86:
        vals[e1[0]] = e1[1]
    if f >= 124:
        vals[e2[0]] = e2[1]
    if f >= 178:
        vals[e3[0]] = e3[1]

    if 68 <= f < 86:
        open_dd = (e1[0], e1[1])
    elif 106 <= f < 124:
        open_dd = (e2[0], e2[1])
    elif 160 <= f < 178:
        open_dd = (e3[0], e3[1])

    if f < 86:
        cfg_status = "default"
    elif f < 204:
        cfg_status = "dirty"
    else:
        cfg_status = "applied"

    if f < 224:
        export_phase = "idle"
        progress = 0
    elif f < s["toast_start_f"]:
        export_phase = "running"
        frac = (f - 224) / max(1, s["toast_start_f"] - 224)
        progress = min(78, int(frac * 78))
    elif f < s["toast_end_f"]:
        export_phase = "toast"
        progress = 78
    else:
        export_phase = "aborted"
        progress = 78

    # Log scroll top_line (viewport shows 11 lines: top_line .. top_line + 10)
    # Line 14 is [FATAL]. It is visible iff 4 <= top_line <= 14.
    # Make it visible for EXACTLY frames [fatal_start_f, fatal_end_f) (10 frames = 0.50s):
    fs, fe = s["fatal_start_f"], s["fatal_end_f"]
    if f < 352:
        top_line = 0
    elif f < fs:
        # Slowly advance from 0 to 3 so line 14 (index 14) has not entered yet (max visible = 13)
        frac = (f - 352) / max(1, fs - 352)
        top_line = min(3, int(frac * 4))
    elif f < fe:
        # Smooth scroll across 10 frames: top_line = 5..14 (line 14 sweeps from row 9 to row 0)
        top_line = 5 + (f - fs)
    else:
        # Rapid retry burst pushes line 14 completely off-screen immediately (top_line >= 15)
        burst_frames = 28
        frac = min(1.0, (f - fe) / burst_frames)
        top_line = 15 + int(round(frac * (42 - 15)))

    mx, my = tl["mouse_pos"](f)
    click_age = -1
    for cf in tl["click_frames"]:
        if 0 <= f - cf <= 4:
            click_age = f - cf
            break

    return {
        "tab": tab,
        "vals": tuple(vals),
        "open_dd": open_dd,
        "cfg_status": cfg_status,
        "export_phase": export_phase,
        "progress": progress,
        "top_line": top_line,
        "mx": mx,
        "my": my,
        "click_age": click_age,
        "sec": f // FPS,
    }


def _make_cursor_sprite() -> Image.Image:
    cur = Image.new("RGBA", (22, 26), (0, 0, 0, 0))
    d = ImageDraw.Draw(cur)
    poly = [(2, 2), (2, 20), (7, 15), (11, 23), (14, 21), (10, 14), (17, 14)]
    d.polygon(poly, fill=(15, 23, 42, 255), outline=(255, 255, 255, 255))
    return cur


class _Renderer:
    def __init__(self, s: dict[str, Any]) -> None:
        self.s = s
        self.fonts = load_fonts()
        self.tl = _build_timeline(s)
        self.log_lines = _build_log_lines(s)
        self.cursor = _make_cursor_sprite()
        self.base_chrome = self._build_chrome()
        self.tab_bases = [self._build_tab_base(i) for i in range(3)]
        self.log_strip = self._build_log_strip()
        self.toast_img = self._build_toast()
        self._cfg_cache: dict[tuple, Image.Image] = {}
        self._status_cache: dict[tuple[str, int], Image.Image] = {}

    def _build_chrome(self) -> Image.Image:
        img = Image.new("RGB", (W, H), (22, 30, 44))
        d = ImageDraw.Draw(img)
        # Subtle desktop grid texture outside window
        for gx in range(0, W, 24):
            d.line([(gx, 0), (gx, H)], fill=(28, 38, 54), width=1)
        for gy in range(0, H, 24):
            d.line([(0, gy), (W, gy)], fill=(28, 38, 54), width=1)

        # Window frame
        d.rectangle([12, 10, 842, 470], fill=(248, 250, 252), outline=(71, 85, 105), width=2)

        # Title bar
        d.rectangle([14, 12, 840, 42], fill=(30, 41, 59))
        for ci, col in enumerate(((239, 68, 68), (245, 158, 11), (34, 197, 94))):
            cx = 28 + ci * 18
            d.ellipse([cx - 5, 22, cx + 5, 32], fill=col)
        d.text((88, 19), "星辰财务月结工具 v3.4  -  月度账单导出", fill=(241, 245, 249), font=self.fonts["cn_16"])
        d.text((712, 19), self.s["session_id"], fill=(148, 163, 184), font=self.fonts["mono_14"])

        # Persistent RED HERRING Banner (frames 0..539!)
        d.rectangle([14, 42, 840, 80], fill=(204, 24, 24))
        d.rectangle([14, 78, 840, 80], fill=(153, 27, 27))
        d.rectangle([26, 51, 48, 71], fill=(254, 226, 226), outline=(255, 255, 255))
        d.text((33, 52), "!", fill=(185, 28, 28), font=self.fonts["mono_16"])
        d.text(
            (58, 51),
            "警告: [WARN-104] 本地缓存版本旧，建议清理",
            fill=(255, 255, 255),
            font=self.fonts["cn_18"],
        )

        # Left sidebar
        d.rectangle([14, 80, 164, 442], fill=(38, 50, 68))
        nav_items = ["概览首页", "月度账单", "凭证核对", "历史归档", "系统设置"]
        for i, label in enumerate(nav_items):
            ny = 98 + i * 44
            if i == 1:
                d.rectangle([20, ny - 6, 158, ny + 28], fill=(37, 99, 235))
                d.text((34, ny + 2), label, fill=(255, 255, 255), font=self.fonts["cn_16"])
            else:
                d.text((34, ny + 2), label, fill=(203, 213, 225), font=self.fonts["cn_16"])
        d.line([(24, 388), (154, 388)], fill=(71, 85, 105), width=1)
        d.ellipse([28, 404, 38, 414], fill=(34, 197, 94))
        d.text((44, 401), "数据库已连接", fill=(148, 163, 184), font=self.fonts["cn_14"])

        # Top tab strip background
        d.rectangle([164, 80, 840, 118], fill=(226, 232, 240))
        d.line([(164, 118), (840, 118)], fill=(203, 213, 225), width=1)

        # Status bar background
        d.rectangle([14, 442, 840, 468], fill=(30, 41, 59))
        return img

    def _build_tab_base(self, active_tab: int) -> Image.Image:
        img = self.base_chrome.copy()
        d = ImageDraw.Draw(img)

        for idx, (x0, y0, x1, y1, label) in enumerate(TABS):
            if idx == active_tab:
                d.rectangle([x0, y0, x1, y1], fill=(248, 250, 252), outline=(203, 213, 225))
                d.rectangle([x0, y1 - 3, x1, y1], fill=(37, 99, 235))
                d.text((x0 + 22, y0 + 10), label, fill=(15, 23, 42), font=self.fonts["cn_16"])
            else:
                d.rectangle([x0, y0 + 2, x1, y1 - 1], fill=(203, 213, 225))
                d.text((x0 + 22, y0 + 10), label, fill=(71, 85, 105), font=self.fonts["cn_16"])

        # Content background
        if active_tab == 0:
            d.rectangle([164, 119, 840, 441], fill=(248, 250, 252))
            d.text((196, 144), "月度账单基础参数", fill=(15, 23, 42), font=self.fonts["cn_18"])
            d.line([(196, 174), (808, 174)], fill=(226, 232, 240), width=1)
            rows = [
                ("所属账期", self.s["period"]),
                ("结算中心", "明远商贸华东结算中心"),
                ("导出目录", f"/data/export/monthly_{self.s['period'].replace('-', '')}"),
                ("任务模板", "STANDARD_MONTHLY_V3"),
            ]
            for i, (k, v) in enumerate(rows):
                ry = 194 + i * 48
                d.text((204, ry + 6), k, fill=(71, 85, 105), font=self.fonts["cn_16"])
                d.rectangle([340, ry, 760, ry + 34], fill=(241, 245, 249), outline=(203, 213, 225))
                fnt = self.fonts["cn_16"] if any(ord(c) > 127 for c in v) else self.fonts["mono_16"]
                d.text((352, ry + 7), v, fill=(30, 41, 59), font=fnt)
            # Export button
            d.rectangle(BTN_EXPORT, fill=(37, 99, 235))
            d.text((BTN_EXPORT[0] + 28, BTN_EXPORT[1] + 9), "开始导出", fill=(255, 255, 255), font=self.fonts["cn_16"])
        elif active_tab == 1:
            d.rectangle([164, 119, 840, 441], fill=(248, 250, 252))
            # Draw the 4 parameter labels cleanly on the left
            for i, (name, default_val, _, _) in enumerate(PARAM_DEFS):
                ry = ROW_Y[i]
                d.text((204, ry + 7), name, fill=(15, 23, 42), font=self.fonts["cn_18"])
                d.text((580, ry + 9), "默认:", fill=(100, 116, 139), font=self.fonts["cn_14"])
                d.text((620, ry + 9), default_val, fill=(100, 116, 139), font=self.fonts["mono_14"])
            d.line([(190, 366), (818, 366)], fill=(226, 232, 240), width=1)
        else:
            d.rectangle([164, 119, 840, 441], fill=(241, 245, 249))
            d.rectangle([176, 130, 828, 430], fill=(15, 23, 42), outline=(51, 65, 85), width=2)
        return img

    def _build_log_strip(self) -> Image.Image:
        line_h = 25
        strip_w = 636
        strip_h = len(self.log_lines) * line_h + 20
        strip = Image.new("RGB", (strip_w, strip_h), (15, 23, 42))
        d = ImageDraw.Draw(strip)
        color_map = {
            "INFO": (203, 213, 225),
            "WARN": (251, 191, 36),
            "ERROR": (251, 146, 60),
            "FATAL": (255, 92, 92),
        }
        for i, (lvl, txt) in enumerate(self.log_lines):
            y = 6 + i * line_h
            if lvl == "FATAL":
                d.rectangle([0, y - 2, strip_w, y + line_h - 3], fill=(69, 14, 24))
            d.text((8, y + 2), txt, fill=color_map[lvl], font=self.fonts["mono_16"])
        return strip

    def _build_toast(self) -> Image.Image:
        tw, th = 368, 92
        t = Image.new("RGB", (tw, th), (153, 27, 27))
        d = ImageDraw.Draw(t)
        d.rectangle([0, 0, tw - 1, th - 1], outline=(252, 165, 165), width=2)
        d.text((16, 10), "[!] 导出失败", fill=(254, 240, 138), font=self.fonts["cn_16"])
        d.text((16, 36), "错误码:", fill=(254, 226, 226), font=self.fonts["cn_16"])
        d.text((92, 33), self.s["err_code"], fill=(255, 255, 255), font=self.fonts["mono_22"])
        d.text((16, 66), f"原因: {self.s['err_reason']}", fill=(254, 202, 202), font=self.fonts["cn_14"])
        return t

    def _get_cfg_image(self, st: dict[str, Any]) -> Image.Image:
        key = (st["vals"], st["open_dd"], st["cfg_status"], st["export_phase"], st["progress"] // 4)
        cached = self._cfg_cache.get(key)
        if cached is not None:
            return cached

        img = self.tab_bases[1].copy()
        d = ImageDraw.Draw(img)
        vals = st["vals"]
        open_dd = st["open_dd"]

        # Draw dropdown boxes
        for i in range(len(PARAM_DEFS)):
            ry = ROW_Y[i]
            is_open = open_dd is not None and open_dd[0] == i
            border = (37, 99, 235) if is_open else (148, 163, 184)
            d.rectangle([DROPDOWN_X0, ry, DROPDOWN_X1, ry + DROPDOWN_H], fill=(255, 255, 255), outline=border, width=2)
            d.text((DROPDOWN_X0 + 14, ry + 6), vals[i], fill=(15, 23, 42), font=self.fonts["mono_20"])
            # Down arrow triangle
            ax, ay = DROPDOWN_X1 - 18, ry + 14
            d.polygon([(ax - 5, ay), (ax + 5, ay), (ax, ay + 7)], fill=(100, 116, 139))

        # Status badge + buttons
        if st["cfg_status"] == "default":
            d.text((204, 401), "配置状态: 默认", fill=(100, 116, 139), font=self.fonts["cn_16"])
        elif st["cfg_status"] == "dirty":
            d.text((204, 401), "配置状态: 有未保存更改", fill=(217, 119, 6), font=self.fonts["cn_16"])
        else:
            d.text((204, 401), "配置状态: 已生效", fill=(21, 128, 61), font=self.fonts["cn_16"])

        d.rectangle(BTN_APPLY, fill=(226, 232, 240), outline=(148, 163, 184), width=1)
        d.text((BTN_APPLY[0] + 24, BTN_APPLY[1] + 9), "应用配置", fill=(15, 23, 42), font=self.fonts["cn_16"])

        exp_fill = (100, 116, 139) if st["export_phase"] == "running" else (37, 99, 235)
        d.rectangle(BTN_EXPORT, fill=exp_fill)
        d.text((BTN_EXPORT[0] + 28, BTN_EXPORT[1] + 9), "开始导出", fill=(255, 255, 255), font=self.fonts["cn_16"])

        # Export progress bar area (when exporting or aborted)
        if st["export_phase"] in ("running", "toast", "aborted"):
            d.rectangle([196, 354, 520, 382], fill=(226, 232, 240), outline=(203, 213, 225))
            if st["export_phase"] == "aborted":
                d.rectangle([198, 356, 198 + int(320 * 0.78), 380], fill=(220, 38, 38))
                d.text((206, 360), "导出任务已中断，请查看运行日志", fill=(255, 255, 255), font=self.fonts["cn_14"])
            else:
                pw = int(320 * st["progress"] / 100)
                d.rectangle([198, 356, 198 + max(4, pw), 380], fill=(37, 99, 235))
                d.text((206, 360), f"正在导出月度账单... {st['progress']}%", fill=(15, 23, 42) if pw < 180 else (255, 255, 255), font=self.fonts["cn_14"])

        # Open dropdown floating menu (drawn last so it overlays rows below)
        if open_dd is not None:
            r_idx, hi_val = open_dd
            opts = _row_options(r_idx)
            menu_y0 = ROW_Y[r_idx] + DROPDOWN_H + 2
            menu_h = len(opts) * OPT_H + 4
            d.rectangle(
                [DROPDOWN_X0, menu_y0, DROPDOWN_X1, menu_y0 + menu_h],
                fill=(255, 255, 255),
                outline=(37, 99, 235),
                width=2,
            )
            for oi, oval in enumerate(opts):
                oy = menu_y0 + 2 + oi * OPT_H
                if oval == hi_val:
                    d.rectangle([DROPDOWN_X0 + 2, oy, DROPDOWN_X1 - 2, oy + OPT_H - 2], fill=(219, 234, 254))
                d.text((DROPDOWN_X0 + 14, oy + 2), oval, fill=(15, 23, 42), font=self.fonts["mono_18"])

        self._cfg_cache[key] = img
        return img

    def render_frame(self, f: int) -> Image.Image:
        st = _frame_state(self.s, self.tl, f)
        tab = st["tab"]
        if tab == 0:
            img = self.tab_bases[0].copy()
        elif tab == 1:
            img = self._get_cfg_image(st).copy()
        else:
            img = self.tab_bases[2].copy()
            # Paste scrolled terminal window (exact 11 lines = 275px)
            y_off = 4 + st["top_line"] * 25
            crop = self.log_strip.crop((0, y_off, 636, y_off + 275))
            img.paste(crop, (180, 140))
            # Scrollbar thumb
            d_sb = ImageDraw.Draw(img)
            d_sb.rectangle([818, 136, 824, 424], fill=(30, 41, 59))
            max_top = max(1, len(self.log_lines) - 11)
            thumb_y = 136 + int((st["top_line"] / max_top) * (288 - 46))
            d_sb.rectangle([818, thumb_y, 824, thumb_y + 46], fill=(100, 116, 139))

        # Transient dark-red Error Toast (0.35s = 7 frames!)
        if st["export_phase"] == "toast":
            img.paste(self.toast_img, (458, 344))

        # Status bar text + exact playback MM:SS clock (cached per (status, sec))
        if st["export_phase"] == "running":
            status_txt = "状态: 正在导出..."
        elif st["export_phase"] in ("toast", "aborted"):
            status_txt = "状态: 导出中断"
        elif st["cfg_status"] == "applied":
            status_txt = "状态: 配置已更新"
        else:
            status_txt = "状态: 就绪"
        sec = st["sec"]
        sb_key = (status_txt, sec)
        sb = self._status_cache.get(sb_key)
        if sb is None:
            sb = Image.new("RGB", (826, 26), (30, 41, 59))
            sd = ImageDraw.Draw(sb)
            sd.text((10, 5), status_txt, fill=(203, 213, 225), font=self.fonts["cn_14"])
            sd.text((682, 5), "录屏时间", fill=(203, 213, 225), font=self.fonts["cn_14"])
            sd.text((750, 5), f"00:{sec:02d}", fill=(241, 245, 249), font=self.fonts["mono_14"])
            self._status_cache[sb_key] = sb
        img.paste(sb, (14, 442))

        # Click ripple
        if st["click_age"] >= 0:
            d = ImageDraw.Draw(img)
            rad = 6 + st["click_age"] * 4
            mx, my = st["mx"], st["my"]
            d.ellipse([mx - rad, my - rad, mx + rad, my + rad], outline=(59, 130, 246), width=2)

        # Mouse cursor
        img.paste(self.cursor, (st["mx"], st["my"]), self.cursor)
        return img


def render_frames(seed: int, frame_indices: list[int]) -> list[Image.Image]:
    s = spec(seed)
    r = _Renderer(s)
    return [r.render_frame(fi) for fi in frame_indices]


def render_single_frame(seed: int, frame_idx: int) -> Image.Image:
    return render_frames(seed, [frame_idx])[0]


def render(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    s = spec(seed)
    write(workdir / NOTE_NAME, note_content(s))

    out_mp4 = workdir / VIDEO_NAME
    renderer = _Renderer(s)

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
        "-i", "pipe:0",
        "-threads", "1", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-x264-params", "threads=1:lookahead_threads=1:sliced_threads=0",
        "-bsf:v", "filter_units=remove_types=6",
        "-fflags", "+bitexact", "-flags:v", "+bitexact",
        "-map_metadata", "-1", "-metadata", "encoder=",
        "-movflags", "+faststart",
        str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        prev_key: tuple | None = None
        prev_raw: bytes = b""
        for f in range(N_FRAMES):
            st = _frame_state(s, renderer.tl, f)
            key = (
                st["tab"], st["vals"], st["open_dd"], st["cfg_status"],
                st["export_phase"], st["progress"] // 4, st["top_line"],
                st["mx"], st["my"], st["click_age"], st["sec"],
            )
            if key != prev_key:
                prev_raw = renderer.render_frame(f).tobytes()
                prev_key = key
            proc.stdin.write(prev_raw)
        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"ffmpeg failed (rc={rc}): {stderr}")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
