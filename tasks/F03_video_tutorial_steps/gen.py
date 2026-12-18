"""Generator for F03 (video_tutorial_steps).

Renders a deterministic 24-28s (15 fps, 854x480) Web Admin Console screen recording
(`配置演示.mp4`) plus `初始配置.json` and misleading `交接便签.txt`.

Truth is computed constructively from the scripted save events, never from decoding video.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from lib.common import dump_json, rng, write

W, H, FPS = 854, 480, 15

# UI colors
BG_CANVAS = (241, 245, 249)
SIDEBAR_BG = (30, 41, 59)
SIDEBAR_ACTIVE = (37, 99, 235)
SIDEBAR_TEXT = (203, 213, 225)
WHITE = (255, 255, 255)
TOPBAR_BORDER = (226, 232, 240)
CARD_BORDER = (203, 213, 225)
TEXT_DARK = (15, 23, 42)
TEXT_MUTED = (100, 116, 139)
INPUT_BORDER = (148, 163, 184)
INPUT_FOCUS = (37, 99, 235)
TOGGLE_ON = (37, 99, 235)
TOGGLE_OFF = (148, 163, 184)
SLIDER_TRACK = (203, 213, 225)
SLIDER_FILL = (37, 99, 235)
SLIDER_THUMB_BORDER = (29, 78, 216)
BTN_PRIMARY = (37, 99, 235)
BTN_PRIMARY_PRESS = (29, 78, 216)
BTN_CANCEL = (226, 232, 240)
BTN_CANCEL_PRESS = (203, 213, 225)
BTN_DANGER = (220, 38, 38)
BTN_DANGER_PRESS = (185, 28, 28)
TOAST_SAVED = (22, 163, 74)
TOAST_CANCELLED = (217, 119, 6)

# Layout constants
SIDEBAR_W = 200
TAB_BOXES = [
    (14, 92, 186, 138),   # 0: 网络设置
    (14, 152, 186, 198),  # 1: 备份策略
    (14, 212, 186, 258),  # 2: 告警通知
]
TAB_NAMES = ["网络设置", "备份策略", "告警通知"]
TAB_TITLES = [
    "网络设置 / Network",
    "备份策略 / Backup",
    "告警通知 / Alerts",
]
ROW_YS = [112, 196, 280]
INPUT_X0, INPUT_X1 = 512, 682
TOGGLE_X0, TOGGLE_X1 = 512, 580
SLIDER_X0, SLIDER_X1 = 512, 692  # 180px for values 10..100 (2 px/Mbps)
READOUT_X0, READOUT_X1 = 710, 804
BTN_CANCEL_BOX = (574, 392, 682, 434)
BTN_SAVE_BOX = (698, 392, 806, 434)
MODAL_BOX = (267, 156, 587, 324)
MODAL_KEEP_BOX = (306, 266, 418, 304)
MODAL_DISCARD_BOX = (436, 266, 548, 304)

_FONT_CACHE: dict[tuple[str, int], Any] = {}


def _find_font_path(kind: str) -> str | None:
    if kind == "cjk":
        candidates = [
            "/System/Library/Fonts/Hiragino Sans GB.ttc",
            "/System/Library/Fonts/STHeiti Medium.ttc",
            "/Library/Fonts/Arial Unicode.ttf",
            "/System/Library/Fonts/Supplemental/Songti.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
            "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    else:
        candidates = [
            "/System/Library/Fonts/Helvetica.ttc",
            "/Library/Fonts/Arial Unicode.ttf",
            "/System/Library/Fonts/Hiragino Sans GB.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        ]
    for p in candidates:
        if Path(p).is_file():
            return p
    # Fallback scan on Linux /usr/share/fonts
    usr_fonts = Path("/usr/share/fonts")
    if usr_fonts.is_dir():
        for pat in ("*Sans*.ttf", "*Sans*.ttc", "*.ttf", "*.ttc"):
            hits = sorted(usr_fonts.rglob(pat))
            if hits:
                return str(hits[0])
    return None


def _get_font(kind: str, size: int) -> Any:
    key = (kind, size)
    if key not in _FONT_CACHE:
        path = _find_font_path(kind)
        if path is not None:
            _FONT_CACHE[key] = ImageFont.truetype(path, size)
        else:
            _FONT_CACHE[key] = ImageFont.load_default()
    return _FONT_CACHE[key]


def params(seed: int) -> dict[str, Any]:
    r = rng(seed, "f03_params_v1")
    init_port = r.choice([8080, 8000, 7080, 9000])
    port_choices = [8443, 9443, 7443, 8843, 8243]
    final_port = r.choice(port_choices)
    note_port = r.choice([p for p in port_choices if p != final_port])

    init_tls = False
    final_tls = True

    init_ret = r.choice([7, 14, 15, 21])
    cancelled_ret = r.choice([30, 45, 60, 75, 90])

    init_prune = r.choice([False, True])
    cancelled_prune = not init_prune

    init_bw = r.choice([15, 20, 25, 30])
    peak_bw = r.choice([80, 85, 90, 95])
    final_bw = r.choice([40, 45, 50, 55, 60, 65])

    init_retry = r.choice([1, 2, 3])
    first_retry = r.choice([5, 6, 7, 8])
    final_retry = r.choice([x for x in [2, 3, 4, 5, 6, 7, 8, 9] if x not in (init_retry, first_retry)])

    init_webhook = r.choice([False, True])
    toggled_webhook = not init_webhook

    author = r.choice(["周明远", "林致远", "沈佳宁", "陆柏川", "顾明轩"])
    gw_name = r.choice(["星云备份网关", "青岚存储网关", "北辰归档网关"])
    pad_frames = r.randint(0, 6)

    init_cfg = {
        "port": init_port,
        "tls_enabled": init_tls,
        "retention_days": init_ret,
        "auto_prune": init_prune,
        "bandwidth_limit_mbps": init_bw,
        "retry_count": init_retry,
        "webhook_alert": init_webhook,
    }
    final_cfg = {
        "port": final_port,
        "tls_enabled": final_tls,
        "retention_days": init_ret,           # cancelled!
        "auto_prune": init_prune,             # cancelled!
        "bandwidth_limit_mbps": final_bw,     # dragged to peak then pulled back!
        "retry_count": final_retry,           # overwritten in final 3s!
        "webhook_alert": init_webhook,        # toggled twice (even count)!
    }
    return {
        "init_cfg": init_cfg,
        "final_cfg": final_cfg,
        "note_port": note_port,
        "cancelled_ret": cancelled_ret,
        "cancelled_prune": cancelled_prune,
        "peak_bw": peak_bw,
        "first_retry": first_retry,
        "toggled_webhook": toggled_webhook,
        "author": author,
        "gw_name": gw_name,
        "pad_frames": pad_frames,
    }


def init_config_bytes(seed: int) -> bytes:
    p = params(seed)
    return (dump_json(p["init_cfg"]) + "\n").encode("utf-8")


def handover_note_bytes(seed: int) -> bytes:
    p = params(seed)
    prune_txt = "打开了" if p["cancelled_prune"] else "关掉了"
    webhook_txt = "开启了" if p["toggled_webhook"] else "关掉了"
    note = (
        f"交接便签（{p['author']} 离职前随手记）\n"
        f"\n"
        f"网关：{p['gw_name']}\n"
        f"临走前我录了一段《配置演示.mp4》，把后台配置调完了。\n"
        f"下面是我凭记忆大概写下来的改动，当时顺手点错过两三次，也可能记混了，\n"
        f"具体哪些生效了还是以录屏里最后真正点保存的为准：\n"
        f"\n"
        f"1. 网络设置：端口我记得改成 {p['note_port']} 了，TLS 开关打开了。\n"
        f"2. 备份策略：保留天数调成了 {p['cancelled_ret']} 天，自动清理也{prune_txt}，\n"
        f"   带宽限速我记得拉到了大概 {p['peak_bw']} Mbps。\n"
        f"3. 告警通知：重试次数改成 {p['first_retry']} 次，Webhook 告警顺手{webhook_txt}。\n"
    )
    return note.encode("utf-8")


def truth(seed: int) -> dict[str, Any]:
    return dict(params(seed)["final_cfg"])


# ---------------------------------------------------------------- rendering

def _box_center(box: tuple[int, int, int, int]) -> tuple[float, float]:
    return (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0


def _ease(t: float) -> float:
    return t * t * (3.0 - 2.0 * t)


def _slider_x(val: int) -> int:
    return SLIDER_X0 + int(round((val - 10) * (SLIDER_X1 - SLIDER_X0) / 90.0))


def _draw_digits(dr: ImageDraw.ImageDraw, x0: int, y_mid: int, text: str, font: Any,
                 show_caret: bool = False) -> None:
    """Draw evenly spaced dark digits inside a white input/readout box for crisp legibility."""
    step = 18
    cx = x0
    for ch in text:
        bbox = font.getbbox(ch)
        ch_w = bbox[2] - bbox[0]
        ch_h = bbox[3] - bbox[1]
        tx = cx + (step - ch_w) // 2 - bbox[0]
        ty = y_mid - ch_h // 2 - bbox[1]
        dr.text((tx, ty), ch, fill=TEXT_DARK, font=font)
        cx += step
    if show_caret:
        dr.rectangle([cx + 2, y_mid - 11, cx + 4, y_mid + 11], fill=INPUT_FOCUS)


def _build_tab_bases(gw_name: str) -> list[Image.Image]:
    """Pre-render the 3 static tab backgrounds once per build."""
    f_brand = _get_font("cjk", 18)
    f_ver = _get_font("sans", 12)
    f_tab = _get_font("cjk", 16)
    f_title = _get_font("cjk", 19)
    f_label = _get_font("cjk", 16)
    f_key = _get_font("sans", 13)
    f_unit = _get_font("sans", 13)
    f_btn = _get_font("cjk", 16)

    tab_rows = [
        [("服务端口", "port"), ("启用 TLS", "tls_enabled")],
        [("保留天数", "retention_days"), ("自动清理", "auto_prune"), ("带宽限速", "bandwidth_limit_mbps")],
        [("重试次数", "retry_count"), ("Webhook 告警", "webhook_alert")],
    ]

    bases: list[Image.Image] = []
    for ti in range(3):
        im = Image.new("RGB", (W, H), BG_CANVAS)
        dr = ImageDraw.Draw(im)

        # Sidebar
        dr.rectangle([0, 0, SIDEBAR_W, H], fill=SIDEBAR_BG)
        dr.text((18, 22), gw_name, fill=WHITE, font=f_brand)
        dr.text((18, 50), "NebulaGW Admin v2.4", fill=(148, 163, 184), font=f_ver)
        dr.line([(16, 74), (SIDEBAR_W - 16, 74)], fill=(51, 65, 85), width=1)

        for idx, (box, name) in enumerate(zip(TAB_BOXES, TAB_NAMES)):
            if idx == ti:
                dr.rounded_rectangle(box, radius=8, fill=SIDEBAR_ACTIVE)
                tcol = WHITE
            else:
                tcol = SIDEBAR_TEXT
            dr.text((box[0] + 18, box[1] + 13), name, fill=tcol, font=f_tab)

        # Topbar
        dr.rectangle([SIDEBAR_W, 0, W, 64], fill=WHITE)
        dr.line([(SIDEBAR_W, 64), (W, 64)], fill=TOPBAR_BORDER, width=2)
        dr.text((226, 20), TAB_TITLES[ti], fill=TEXT_DARK, font=f_title)

        # Main Card
        dr.rounded_rectangle([224, 84, 830, 456], radius=10, fill=WHITE, outline=CARD_BORDER, width=2)

        # Form row labels & dividers
        for r_idx, (cn_label, json_key) in enumerate(tab_rows[ti]):
            ry = ROW_YS[r_idx]
            dr.text((254, ry + 12), cn_label, fill=TEXT_DARK, font=f_label)
            dr.text((254, ry + 38), json_key, fill=TEXT_MUTED, font=f_key)
            if r_idx < len(tab_rows[ti]) - 1:
                dr.line([(252, ry + 76), (804, ry + 76)], fill=(241, 245, 249), width=2)

        if ti == 1:
            # Slider scale ticks & Mbps caption
            dr.text((SLIDER_X0, ROW_YS[2] + 50), "10", fill=TEXT_MUTED, font=f_unit)
            dr.text((SLIDER_X1 - 24, ROW_YS[2] + 50), "100", fill=TEXT_MUTED, font=f_unit)
            dr.text((READOUT_X0 + 28, ROW_YS[2] + 62), "Mbps", fill=TEXT_MUTED, font=f_unit)

        # Bottom action divider + buttons (normal state)
        dr.line([(252, 374), (804, 374)], fill=TOPBAR_BORDER, width=2)
        dr.rounded_rectangle(BTN_CANCEL_BOX, radius=7, fill=BTN_CANCEL, outline=(203, 213, 225), width=1)
        dr.text((BTN_CANCEL_BOX[0] + 38, BTN_CANCEL_BOX[1] + 12), "取消", fill=TEXT_DARK, font=f_btn)
        dr.rounded_rectangle(BTN_SAVE_BOX, radius=7, fill=BTN_PRIMARY)
        dr.text((BTN_SAVE_BOX[0] + 38, BTN_SAVE_BOX[1] + 12), "保存", fill=WHITE, font=f_btn)

        bases.append(im)
    return bases


def _render_state_page(base: Image.Image, tab: int, form: dict[str, Any],
                       focus_key: str | None, toast: str | None,
                       pressed_btn: str | None, modal: bool,
                       modal_press: str | None) -> Image.Image:
    im = base.copy()
    dr = ImageDraw.Draw(im)
    f_digit = _get_font("sans", 24)
    f_stat = _get_font("cjk", 15)
    f_toast = _get_font("cjk", 15)
    f_btn = _get_font("cjk", 16)

    def draw_input(row_idx: int, key: str, val_str: str) -> None:
        ry = ROW_YS[row_idx]
        box = (INPUT_X0, ry + 14, INPUT_X1, ry + 58)
        bcol = INPUT_FOCUS if focus_key == key else INPUT_BORDER
        bw = 2 if focus_key == key else 2
        dr.rounded_rectangle(box, radius=6, fill=WHITE, outline=bcol, width=bw)
        _draw_digits(dr, INPUT_X0 + 16, ry + 36, val_str, f_digit, show_caret=(focus_key == key))

    def draw_toggle(row_idx: int, val: bool) -> None:
        ry = ROW_YS[row_idx]
        box = (TOGGLE_X0, ry + 20, TOGGLE_X1, ry + 52)
        col = TOGGLE_ON if val else TOGGLE_OFF
        dr.rounded_rectangle(box, radius=16, fill=col)
        kx = TOGGLE_X1 - 16 if val else TOGGLE_X0 + 16
        ky = ry + 36
        dr.ellipse([kx - 12, ky - 12, kx + 12, ky + 12], fill=WHITE)
        st_txt = "已开启 (ON)" if val else "已关闭 (OFF)"
        st_col = TOGGLE_ON if val else TEXT_MUTED
        dr.text((TOGGLE_X1 + 16, ry + 27), st_txt, fill=st_col, font=f_stat)

    def draw_slider(row_idx: int, val: int) -> None:
        ry = ROW_YS[row_idx]
        y_mid = ry + 36
        kx = _slider_x(val)
        dr.rounded_rectangle([SLIDER_X0, y_mid - 4, SLIDER_X1, y_mid + 4], radius=4, fill=SLIDER_TRACK)
        if kx > SLIDER_X0:
            dr.rounded_rectangle([SLIDER_X0, y_mid - 4, kx, y_mid + 4], radius=4, fill=SLIDER_FILL)
        dr.ellipse([kx - 11, y_mid - 11, kx + 11, y_mid + 11], fill=WHITE, outline=SLIDER_THUMB_BORDER, width=3)
        rbox = (READOUT_X0, ry + 14, READOUT_X1, ry + 58)
        dr.rounded_rectangle(rbox, radius=6, fill=WHITE, outline=INPUT_BORDER, width=2)
        _draw_digits(dr, READOUT_X0 + 18, ry + 36, str(val), f_digit, show_caret=False)

    if tab == 0:
        draw_input(0, "port", str(form["port"]))
        draw_toggle(1, bool(form["tls_enabled"]))
    elif tab == 1:
        draw_input(0, "retention_days", str(form["retention_days"]))
        draw_toggle(1, bool(form["auto_prune"]))
        draw_slider(2, int(form["bandwidth_limit_mbps"]))
    elif tab == 2:
        draw_input(0, "retry_count", str(form["retry_count"]))
        draw_toggle(1, bool(form["webhook_alert"]))

    if pressed_btn == "save":
        dr.rounded_rectangle(BTN_SAVE_BOX, radius=7, fill=BTN_PRIMARY_PRESS)
        dr.text((BTN_SAVE_BOX[0] + 38, BTN_SAVE_BOX[1] + 12), "保存", fill=WHITE, font=f_btn)
    elif pressed_btn == "cancel":
        dr.rounded_rectangle(BTN_CANCEL_BOX, radius=7, fill=BTN_CANCEL_PRESS, outline=(148, 163, 184), width=1)
        dr.text((BTN_CANCEL_BOX[0] + 38, BTN_CANCEL_BOX[1] + 12), "取消", fill=TEXT_DARK, font=f_btn)

    if toast == "saved":
        dr.rounded_rectangle([476, 14, 826, 50], radius=18, fill=TOAST_SAVED)
        # Draw crisp vector checkmark (font-independent, never missing-glyph box)
        dr.line([(500, 32), (506, 38), (517, 25)], fill=WHITE, width=3)
        dr.text((528, 22), "已保存 · 配置已生效", fill=WHITE, font=f_toast)
    elif toast == "cancelled":
        dr.rounded_rectangle([476, 14, 826, 50], radius=18, fill=TOAST_CANCELLED)
        dr.line([(508, 24), (508, 34)], fill=WHITE, width=3)
        dr.ellipse([506, 37, 510, 41], fill=WHITE)
        dr.text((528, 22), "已取消 · 更改已回滚", fill=WHITE, font=f_toast)

    if modal:
        dark = Image.new("RGB", (W, H), (15, 23, 42))
        im = Image.blend(im, dark, 0.45)
        dr = ImageDraw.Draw(im)
        f_mtitle = _get_font("cjk", 18)
        f_mbody = _get_font("cjk", 14)
        dr.rounded_rectangle(MODAL_BOX, radius=10, fill=WHITE, outline=(148, 163, 184), width=2)
        dr.text((MODAL_BOX[0] + 28, MODAL_BOX[1] + 24), "放弃未保存修改？", fill=TEXT_DARK, font=f_mtitle)
        dr.text((MODAL_BOX[0] + 28, MODAL_BOX[1] + 64), "当前页面有未保存的更改，", fill=TEXT_MUTED, font=f_mbody)
        dr.text((MODAL_BOX[0] + 28, MODAL_BOX[1] + 86), "直接离开将丢失这些修改。", fill=TEXT_MUTED, font=f_mbody)
        dr.rounded_rectangle(MODAL_KEEP_BOX, radius=6, fill=BTN_CANCEL, outline=(203, 213, 225), width=1)
        dr.text((MODAL_KEEP_BOX[0] + 22, MODAL_KEEP_BOX[1] + 10), "继续编辑", fill=TEXT_DARK, font=f_stat)
        dcol = BTN_DANGER_PRESS if modal_press == "discard" else BTN_DANGER
        dr.rounded_rectangle(MODAL_DISCARD_BOX, radius=6, fill=dcol)
        dr.text((MODAL_DISCARD_BOX[0] + 38, MODAL_DISCARD_BOX[1] + 10), "放弃", fill=WHITE, font=f_stat)

    return im


def _draw_cursor(im: Image.Image, x: float, y: float, ripple: int = 0) -> Image.Image:
    out = im.copy()
    dr = ImageDraw.Draw(out)
    ix, iy = int(round(x)), int(round(y))
    if ripple > 0:
        rad = 6 + (4 - ripple) * 5
        dr.ellipse([ix - rad, iy - rad, ix + rad, iy + rad], outline=(37, 99, 235), width=2)
    pts = [
        (ix, iy),
        (ix, iy + 20),
        (ix + 5, iy + 15),
        (ix + 10, iy + 22),
        (ix + 13, iy + 20),
        (ix + 8, iy + 13),
        (ix + 15, iy + 13),
    ]
    dr.polygon(pts, fill=(15, 23, 42), outline=WHITE)
    return out


class _Recorder:
    """Streams deterministic RGB24 frames directly to ffmpeg H.264 stdin."""

    def __init__(self, out_mp4: Path, gw_name: str, init_cfg: dict[str, Any]) -> None:
        self.out_mp4 = out_mp4
        self.bases = _build_tab_bases(gw_name)
        self.saved = dict(init_cfg)
        self.form = dict(init_cfg)
        self.tab = 0
        self.focus: str | None = None
        self.toast: str | None = None
        self.pressed_btn: str | None = None
        self.modal = False
        self.modal_press: str | None = None
        self.cx, self.cy = 420.0, 260.0
        self.ripple = 0
        self._page_key: Any = None
        self._page_img: Image.Image | None = None
        self._last_frame_key: Any = None
        self._last_frame_bytes: bytes = b""
        self.n_frames = 0

        self.out_mp4.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "rawvideo", "-vcodec", "rawvideo",
            "-s", f"{W}x{H}", "-pix_fmt", "rgb24", "-r", str(FPS),
            "-i", "-",
            "-threads", "1",
            "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20",
            "-pix_fmt", "yuv420p",
            "-x264-params", "threads=1:lookahead_threads=1:sliced_threads=0",
            "-bsf:v", "filter_units=remove_types=6",
            "-map_metadata", "-1", "-metadata", "encoder=", "-metadata:s:v:0", "encoder=",
            "-movflags", "+faststart",
            str(self.out_mp4),
        ]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

    def _emit(self, count: int = 1) -> None:
        pkey = (
            self.tab,
            tuple(sorted((k, str(v)) for k, v in self.form.items())),
            self.focus,
            self.toast,
            self.pressed_btn,
            self.modal,
            self.modal_press,
        )
        if pkey != self._page_key:
            self._page_img = _render_state_page(
                self.bases[self.tab], self.tab, self.form,
                self.focus, self.toast, self.pressed_btn, self.modal, self.modal_press,
            )
            self._page_key = pkey

        for _ in range(count):
            fkey = (pkey, int(round(self.cx)), int(round(self.cy)), self.ripple)
            if fkey != self._last_frame_key:
                assert self._page_img is not None
                frame = _draw_cursor(self._page_img, self.cx, self.cy, self.ripple)
                self._last_frame_bytes = frame.tobytes()
                self._last_frame_key = fkey
            assert self.proc.stdin is not None
            self.proc.stdin.write(self._last_frame_bytes)
            self.n_frames += 1
            if self.ripple > 0:
                self.ripple -= 1

    def hold(self, frames: int) -> None:
        self._emit(frames)

    def move_to(self, tx: float, ty: float, frames: int) -> None:
        sx, sy = self.cx, self.cy
        for i in range(1, frames + 1):
            t = _ease(i / frames)
            self.cx = sx + (tx - sx) * t
            self.cy = sy + (ty - sy) * t
            self._emit(1)

    def type_number(self, key: str, row_idx: int, new_val: int, hold_after: int) -> None:
        box_cx = (INPUT_X0 + INPUT_X1) / 2.0
        box_cy = ROW_YS[row_idx] + 36.0
        self.move_to(box_cx, box_cy, 4)
        self.ripple = 3
        self.focus = key
        self._emit(1)
        # Clear and type character by character
        self.form[key] = ""
        self._emit(1)
        s = str(new_val)
        cur = ""
        for ch in s:
            cur += ch
            self.form[key] = cur
            self._emit(1)
        self.form[key] = new_val
        self.focus = None
        # Move cursor aside so it never overlaps text
        self.move_to(box_cx + 76, box_cy + 36, 2)
        self.hold(hold_after)

    def toggle_switch(self, key: str, row_idx: int, hold_after: int) -> None:
        tx = (TOGGLE_X0 + TOGGLE_X1) / 2.0
        ty = ROW_YS[row_idx] + 36.0
        self.move_to(tx, ty, 4)
        self.ripple = 3
        self.form[key] = not bool(self.form[key])
        self._emit(2)
        self.move_to(tx + 96, ty + 32, 2)
        self.hold(hold_after)

    def drag_slider(self, key: str, start_val: int, end_val: int, frames: int,
                    move_frames: int = 4) -> None:
        y = ROW_YS[2] + 36.0
        if move_frames > 0:
            self.move_to(float(_slider_x(start_val)), y, move_frames)
            self.ripple = 2
            self._emit(1)
        for i in range(1, frames + 1):
            t = _ease(i / frames)
            v = int(round(start_val + (end_val - start_val) * t))
            self.form[key] = v
            self.cx = float(_slider_x(v))
            self.cy = y
            self._emit(1)
        self.form[key] = end_val

    def click_save(self, toast_frames: int = 13) -> None:
        sx, sy = _box_center(BTN_SAVE_BOX)
        self.move_to(sx, sy, 4)
        self.ripple = 3
        self.pressed_btn = "save"
        self._emit(2)
        self.pressed_btn = None
        # Commit current tab's fields to saved state
        if self.tab == 0:
            for k in ("port", "tls_enabled"):
                self.saved[k] = self.form[k]
        elif self.tab == 1:
            for k in ("retention_days", "auto_prune", "bandwidth_limit_mbps"):
                self.saved[k] = self.form[k]
        elif self.tab == 2:
            for k in ("retry_count", "webhook_alert"):
                self.saved[k] = self.form[k]
        self.toast = "saved"
        self.hold(toast_frames)
        self.toast = None

    def click_cancel(self, toast_frames: int = 5) -> None:
        cx, cy = _box_center(BTN_CANCEL_BOX)
        self.move_to(cx, cy, 4)
        self.ripple = 3
        self.pressed_btn = "cancel"
        self._emit(2)
        self.pressed_btn = None
        # Rollback form to last saved values
        self.form = dict(self.saved)
        self.toast = "cancelled"
        self.hold(toast_frames)
        self.toast = None

    def switch_tab(self, target_tab: int) -> None:
        tx, ty = _box_center(TAB_BOXES[target_tab])
        self.move_to(tx, ty, 4)
        self.ripple = 3
        self.toast = None
        self.focus = None
        self.tab = target_tab
        self.form = dict(self.saved)
        self._emit(2)

    def switch_tab_discard_modal(self, target_tab: int) -> None:
        """Click another tab while dirty -> unsaved modal pops up -> click 放弃."""
        tx, ty = _box_center(TAB_BOXES[target_tab])
        self.move_to(tx, ty, 4)
        self.ripple = 3
        self.modal = True
        self._emit(6)
        dx, dy = _box_center(MODAL_DISCARD_BOX)
        self.move_to(dx, dy, 4)
        self.ripple = 3
        self.modal_press = "discard"
        self._emit(2)
        self.modal_press = None
        self.modal = False
        self.form = dict(self.saved)
        self.tab = target_tab
        self._emit(2)

    def finish(self) -> None:
        assert self.proc.stdin is not None and self.proc.stderr is not None
        self.proc.stdin.close()
        err = self.proc.stderr.read().decode("utf-8", "replace")
        rc = self.proc.wait()
        if rc != 0:
            raise RuntimeError(f"ffmpeg failed ({rc}): {err}")


def build_video(out_mp4: Path, seed: int) -> None:
    p = params(seed)
    init = p["init_cfg"]
    final = p["final_cfg"]
    pad = p["pad_frames"]

    rec = _Recorder(out_mp4, p["gw_name"], init)
    try:
        # 0.0s - 0.5s: Initial state on 网络设置
        rec.hold(6 + pad // 2)

        # Trap 1 (Baseline control): 网络设置 -> port & tls_enabled -> Save (stays visible >3s!)
        rec.type_number("port", 0, final["port"], hold_after=46)       # >3.0s clearly visible
        rec.toggle_switch("tls_enabled", 1, hold_after=6)
        rec.click_save(toast_frames=13)

        # Trap 2 (Edit then Cancel): 备份策略 Visit 1 -> edit retention_days & auto_prune -> CANCEL!
        rec.switch_tab(1)
        rec.type_number("retention_days", 0, p["cancelled_ret"], hold_after=32)  # >2.1s visible trap!
        rec.toggle_switch("auto_prune", 1, hold_after=10)
        rec.click_cancel(toast_frames=5)  # rolls back within 0.35s and quickly switches tab!

        # Trap 5 (Even-count switch toggle) + first save of retry_count: 告警通知 Visit 1
        rec.switch_tab(2)
        rec.type_number("retry_count", 0, p["first_retry"], hold_after=8)
        # Toggle webhook_alert ONCE (pause), then a SECOND time (back to original!)
        rec.toggle_switch("webhook_alert", 1, hold_after=9)
        rec.toggle_switch("webhook_alert", 1, hold_after=5)
        rec.click_save(toast_frames=11)

        # Trap 3 (Slider continuous drag to peak, pause 0.8s, pull back to final, Save): 备份策略 Visit 2
        rec.switch_tab(1)
        rec.drag_slider("bandwidth_limit_mbps", init["bandwidth_limit_mbps"], p["peak_bw"], frames=13, move_frames=4)
        rec.hold(12)  # 0.80s pause at peak value!
        rec.drag_slider("bandwidth_limit_mbps", p["peak_bw"], final["bandwidth_limit_mbps"], frames=11, move_frames=0)
        rec.hold(7)
        rec.click_save(toast_frames=12)

        # Extra Trap (Unsaved-change modal -> 放弃): brief visit to 网络设置, accidentally toggle tls off, discard!
        rec.switch_tab(0)
        rec.toggle_switch("tls_enabled", 1, hold_after=5)
        rec.switch_tab_discard_modal(2)

        # Trap 4 (Final ~3s overwrite save): 告警通知 Visit 2 -> change retry_count to final_retry -> Save!
        rec.type_number("retry_count", 0, final["retry_count"], hold_after=8)
        rec.click_save(toast_frames=14 + (pad - pad // 2))
        rec.hold(4)

        assert rec.saved == final, f"scripted saved mismatch: {rec.saved} != {final}"
    finally:
        rec.finish()


def expected_video_meta(seed: int) -> dict[str, Any]:
    """Return exact expected frame count and first-frame RGB bytes for fast integrity checks."""
    p = params(seed)
    init = p["init_cfg"]
    final = p["final_cfg"]
    pad = p["pad_frames"]
    # Exact frame count mirroring build_video():
    # hold(6 + pad//2)
    # + type_number(port): 4+1+1+len(str(port))+2+46
    # + toggle(tls): 4+2+2+6 = 14
    # + save(13): 4+2+13 = 19
    # + switch(1): 6
    # + type_number(ret): 4+1+1+len(str(cancelled_ret))+2+32
    # + toggle(prune): 4+2+2+10 = 18
    # + cancel(5): 4+2+5 = 11
    # + switch(2): 6
    # + type_number(first_retry): 4+1+1+len(str(first_retry))+2+8
    # + toggle(wh #1): 4+2+2+9 = 17
    # + toggle(wh #2): 4+2+2+5 = 13
    # + save(11): 4+2+11 = 17
    # + switch(1): 6
    # + drag_up(13, move=4): 4+1+13 = 18
    # + hold(12): 12
    # + drag_back(11, move=0): 11
    # + hold(7): 7
    # + save(12): 4+2+12 = 18
    # + switch(0): 6
    # + toggle(tls): 4+2+2+5 = 13
    # + modal_discard(2): 4+6+4+2+2 = 18
    # + type_number(final_retry): 4+1+1+len(str(final_retry))+2+8
    # + save(14 + pad - pad//2): 4+2+14+(pad - pad//2)
    # + hold(4): 4
    nb_frames = (
        6 + pad
        + (54 + len(str(final["port"]))) + 14 + 19
        + 6 + (40 + len(str(p["cancelled_ret"]))) + 18 + 11
        + 6 + (16 + len(str(p["first_retry"]))) + 17 + 13 + 17
        + 6 + 18 + 12 + 11 + 7 + 18
        + 6 + 13 + 18
        + (16 + len(str(final["retry_count"]))) + 20 + 4
    )
    base0 = _build_tab_bases(p["gw_name"])[0]
    page0 = _render_state_page(base0, 0, init, None, None, None, False, None)
    frame0 = _draw_cursor(page0, 420.0, 260.0, 0)
    return {
        "width": W,
        "height": H,
        "fps": FPS,
        "nb_frames": nb_frames,
        "first_frame_rgb": frame0.tobytes(),
    }


def render(workdir: Path, seed: int) -> None:
    write(workdir / "初始配置.json", init_config_bytes(seed))
    write(workdir / "交接便签.txt", handover_note_bytes(seed))
    build_video(workdir / "配置演示.mp4", seed)
