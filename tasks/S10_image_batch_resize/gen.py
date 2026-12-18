"""Generator for S10: batch proportional image resize with RGBA PNGs and small images."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
from pathlib import Path

from PIL import Image, ImageDraw

from lib.common import rng

MAX_SIDE = 800


@dataclass(frozen=True)
class ImageSpec:
    stem: str
    ext: str            # ".jpg" or ".png"
    width: int
    height: int
    rgba: bool          # True -> RGBA PNG with transparent background
    bg: tuple[int, int, int]
    fg1: tuple[int, int, int]
    fg2: tuple[int, int, int]
    pattern: int        # deterministic visual motif index

    @property
    def filename(self) -> str:
        return f"{self.stem}{self.ext}"

    @property
    def expected_size(self) -> tuple[int, int]:
        if max(self.width, self.height) <= MAX_SIDE:
            return (self.width, self.height)
        if self.width >= self.height:
            return (MAX_SIDE, round(self.height * MAX_SIDE / self.width))
        return (round(self.width * MAX_SIDE / self.height), MAX_SIDE)


PALETTES = [
    ((235, 190, 140), (190, 65, 55), (50, 95, 150)),
    ((140, 200, 235), (35, 90, 165), (245, 205, 75)),
    ((165, 220, 170), (40, 130, 75), (220, 125, 55)),
    ((225, 175, 215), (125, 55, 150), (245, 220, 110)),
    ((245, 225, 155), (185, 95, 35), (65, 145, 140)),
    ((160, 185, 225), (55, 65, 135), (225, 95, 115)),
    ((215, 235, 165), (75, 125, 45), (175, 75, 95)),
    ((240, 185, 175), (165, 45, 65), (70, 140, 175)),
    ((175, 225, 220), (35, 115, 125), (235, 155, 65)),
    ((205, 195, 235), (85, 65, 160), (215, 135, 75)),
    ((230, 210, 185), (140, 85, 50), (65, 125, 165)),
    ((185, 215, 240), (45, 105, 155), (215, 85, 70)),
]


def specs(seed: int) -> list[ImageSpec]:
    r = rng(seed, "s10_specs")
    pals = list(PALETTES)
    r.shuffle(pals)

    # Parametrized realistic dimensions while guaranteeing all edge cases
    land_sizes = [(1600, 1200), (1920, 1080), (1500, 1000), (1440, 960), (1280, 720)]
    port_sizes = [(1080, 1920), (900, 1200), (1000, 1500), (960, 1440)]
    sq_sizes = [(1200, 1200), (1024, 1024), (1100, 1100)]
    rgba_big_sizes = [(1200, 900), (1000, 1000), (960, 1280)]
    small_rgb_sizes = [(640, 480), (500, 700), (720, 480), (600, 600)]
    small_rgba_sizes = [(520, 680), (600, 450), (560, 560)]

    r.shuffle(land_sizes)
    r.shuffle(port_sizes)
    r.shuffle(sq_sizes)
    r.shuffle(rgba_big_sizes)
    r.shuffle(small_rgb_sizes)
    r.shuffle(small_rgba_sizes)

    n_total = r.randint(10, 12)
    base_defs: list[tuple[str, str, tuple[int, int], bool]] = [
        ("photo_01_travel", ".jpg", land_sizes[0], False),
        ("photo_02_banner", ".jpg", land_sizes[1], False),
        ("scene_03_wide", ".png", land_sizes[2], False),
        ("poster_04_tall", ".jpg", port_sizes[0], False),
        ("portrait_05_card", ".png", port_sizes[1], False),
        ("square_06_cover", ".jpg", sq_sizes[0], False),
        ("logo_07_alpha", ".png", rgba_big_sizes[0], True),
        ("thumb_08_small", ".jpg", small_rgb_sizes[0], False),
        ("sticker_09_small", ".png", small_rgba_sizes[0], True),
        ("snapshot_10_mid", ".jpg", port_sizes[2], False),
        ("exact_11_bound", ".jpg", (800, 600), False),
        ("badge_12_alpha", ".png", rgba_big_sizes[1], True),
    ]
    chosen = base_defs[:n_total]

    out: list[ImageSpec] = []
    for i, (stem, ext, (w, h), is_rgba) in enumerate(chosen):
        bg, fg1, fg2 = pals[i % len(pals)]
        out.append(ImageSpec(
            stem=stem,
            ext=ext,
            width=w,
            height=h,
            rgba=is_rgba,
            bg=bg,
            fg1=fg1,
            fg2=fg2,
            pattern=i % 4,
        ))
    return out


def make_image(spec: ImageSpec) -> Image.Image:
    w, h = spec.width, spec.height
    if spec.rgba:
        # Transparent background (~70% area) with opaque colorful emblem in center
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        cx, cy = w // 2, h // 2
        rx, ry = int(w * 0.28), int(h * 0.28)
        d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=(*spec.fg1, 255))
        ix, iy = int(w * 0.14), int(h * 0.14)
        d.rectangle([cx - ix, cy - iy, cx + ix, cy + iy], fill=(*spec.fg2, 255))
        return img

    img = Image.new("RGB", (w, h), spec.bg)
    d = ImageDraw.Draw(img)
    if spec.pattern == 0:
        # Sky + ground band + sun
        d.rectangle([0, int(h * 0.62), w, h], fill=spec.fg1)
        rad = min(w, h) // 7
        sx, sy = int(w * 0.25), int(h * 0.28)
        d.ellipse([sx - rad, sy - rad, sx + rad, sy + rad], fill=spec.fg2)
    elif spec.pattern == 1:
        # Vertical color blocks + circle
        d.rectangle([0, 0, w // 3, h], fill=spec.fg1)
        d.rectangle([w * 2 // 3, 0, w, h], fill=spec.fg2)
        rad = min(w, h) // 5
        d.ellipse([w // 2 - rad, h // 2 - rad, w // 2 + rad, h // 2 + rad], fill=spec.fg1)
    elif spec.pattern == 2:
        # Diagonal polygon + centered box
        d.polygon([(0, h), (w, 0), (w, h)], fill=spec.fg1)
        d.rectangle([int(w * 0.2), int(h * 0.25), int(w * 0.8), int(h * 0.75)], fill=spec.fg2)
    else:
        # Horizontal stripes + corner circle
        for k in range(0, 6, 2):
            y0 = int(h * k / 6)
            y1 = int(h * (k + 1) / 6)
            d.rectangle([0, y0, w, y1], fill=spec.fg1)
        rad = min(w, h) // 4
        d.ellipse([w // 2 - rad, h // 2 - rad, w // 2 + rad, h // 2 + rad], fill=spec.fg2)
    return img


def mean_rgb(img: Image.Image) -> tuple[float, float, float]:
    rgb = img if img.mode == "RGB" else img.convert("RGB")
    hist = rgb.histogram()
    n = rgb.width * rgb.height
    return tuple(
        round(sum(i * c for i, c in enumerate(hist[ch * 256 : (ch + 1) * 256])) / n, 2)
        for ch in range(3)
    )


def composite_white(img: Image.Image) -> Image.Image:
    if img.mode == "RGB":
        return img
    rgba = img if img.mode == "RGBA" else img.convert("RGBA")
    bg = Image.new("RGB", rgba.size, (255, 255, 255))
    bg.paste(rgba, mask=rgba.getchannel("A"))
    return bg


def encode_image(sp: ImageSpec, img: Image.Image) -> bytes:
    buf = io.BytesIO()
    if sp.ext == ".png":
        img.save(buf, format="PNG", optimize=False, compress_level=1)
    else:
        img.save(buf, format="JPEG", quality=85, optimize=False, subsampling=2)
    return buf.getvalue()


def render(workdir: Path, seed: int) -> None:
    out_dir = workdir / "原图"
    out_dir.mkdir(parents=True, exist_ok=True)
    for sp in specs(seed):
        img = make_image(sp)
        (out_dir / sp.filename).write_bytes(encode_image(sp, img))


def truth(seed: int) -> dict:
    items = []
    orig_hashes: dict[str, str] = {}
    for sp in specs(seed):
        img = make_image(sp)
        data = encode_image(sp, img)
        orig_hashes[f"原图/{sp.filename}"] = hashlib.sha256(data).hexdigest()
        rgb = composite_white(img)
        exp_w, exp_h = sp.expected_size
        items.append({
            "stem": sp.stem,
            "src_name": sp.filename,
            "out_name": f"{sp.stem}.jpg",
            "orig_size": (sp.width, sp.height),
            "expected_size": (exp_w, exp_h),
            "is_small": max(sp.width, sp.height) <= MAX_SIDE,
            "rgba": sp.rgba,
            "mean_rgb": mean_rgb(rgb),
        })
    return {"items": items, "orig_hashes": orig_hashes}
