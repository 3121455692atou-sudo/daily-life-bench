"""Reference solution for S10: read only from workdir."""
from __future__ import annotations

from pathlib import Path

from PIL import Image

MAX_SIDE = 800
EXTS = {".jpg", ".jpeg", ".png"}


def _to_rgb(img: Image.Image, black_bg: bool = False) -> Image.Image:
    if img.mode == "RGB":
        return img
    if not black_bg and ("A" in img.getbands() or img.mode in ("RGBA", "LA", "P")):
        rgba = img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return Image.alpha_composite(bg, rgba).convert("RGB")
    return img.convert("RGB")


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    stretch_square: bool = False,
    upscale_small: bool = False,
    black_bg_rgba: bool = False,
    overwrite_originals: bool = False,
) -> None:
    src_dir = workdir / "原图"
    out_dir = src_dir if overwrite_originals else (workdir / "压缩版")
    out_dir.mkdir(parents=True, exist_ok=True)

    resample = getattr(Image, "Resampling", Image).LANCZOS

    for p in sorted(src_dir.iterdir()):
        if not p.is_file() or p.suffix.lower() not in EXTS:
            continue
        with Image.open(p) as im:
            rgb = _to_rgb(im, black_bg=black_bg_rgba)
            w, h = rgb.size
            if stretch_square:
                new_size = (MAX_SIDE, MAX_SIDE)
            elif max(w, h) > MAX_SIDE or upscale_small:
                if w >= h:
                    new_size = (MAX_SIDE, round(h * MAX_SIDE / w))
                else:
                    new_size = (round(w * MAX_SIDE / h), MAX_SIDE)
            else:
                new_size = (w, h)

            if new_size != (w, h):
                rgb = rgb.resize(new_size, resample=resample)

            dst = out_dir / f"{p.stem}.jpg"
            rgb.save(dst, format="JPEG", quality=90)


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
