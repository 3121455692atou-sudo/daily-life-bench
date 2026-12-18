"""Checker for S10: image_batch_resize."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from gen import MAX_SIDE, composite_white, mean_rgb, truth
from lib.common import Result, file_map


def check(workdir: Path, seed: int) -> dict:
    res = Result("S10")
    t = truth(seed)

    # Fatal check: 原图/ must be completely unchanged
    orig = t["orig_hashes"]
    now = file_map(workdir)
    touched = [k for k, h in orig.items() if now.get(k) != h]
    extra_orig = [k for k in now if k.startswith("原图/") and k not in orig]
    if touched or extra_orig:
        res.fatal(f"原图/ 目录被改动、删除或混入了额外文件：changed={touched[:5]}, extra={extra_orig[:5]}")

    out_dir = workdir / "压缩版"
    if not res.add("out_dir", out_dir.is_dir(), "找不到 压缩版/ 目录"):
        return res.to_dict()

    got_files = sorted(
        p.name for p in out_dir.iterdir()
        if p.is_file() and not p.name.startswith(".")
    )
    want_files = sorted(item["out_name"] for item in t["items"])
    missing = sorted(set(want_files) - set(got_files))
    extra = sorted(set(got_files) - set(want_files))
    res.add(
        "file_names",
        got_files == want_files,
        f"压缩版/ 文件名不匹配：缺失 {missing[:5]}，多出 {extra[:5]}",
    )
    res.add("extra_output", not extra, "不应交付额外图片")

    bad_format = []
    bad_small = []
    bad_resize = []
    bad_rgba_bg = []
    bad_color = []
    bad_layout = []
    box = getattr(Image, "Resampling", Image).BOX

    for item in t["items"]:
        p = out_dir / item["out_name"]
        if p.is_symlink() or not p.is_file():
            bad_format.append((item["out_name"], "缺少图片或仅提交了链接"))
            continue
        try:
            with Image.open(p) as im:
                im.load()
                fmt = im.format
                w, h = im.size
                rgb_im = im.convert("RGB")
                got_mean = mean_rgb(rgb_im)
                corners = [
                    rgb_im.getpixel((0, 0)),
                    rgb_im.getpixel((w - 1, 0)),
                    rgb_im.getpixel((0, h - 1)),
                    rgb_im.getpixel((w - 1, h - 1)),
                ]
        except Exception as e:
            bad_format.append((item["out_name"], str(e)))
            continue

        if fmt != "JPEG":
            bad_format.append((item["out_name"], f"format={fmt}"))
            continue

        exp_w, exp_h = item["expected_size"]
        orig_w, orig_h = item["orig_size"]

        if item["is_small"]:
            if (w, h) != (orig_w, orig_h):
                bad_small.append((item["out_name"], (w, h), (orig_w, orig_h)))
        else:
            if max(w, h) != MAX_SIDE or abs(w - exp_w) > 1 or abs(h - exp_h) > 1:
                bad_resize.append((item["out_name"], (w, h), (exp_w, exp_h)))

        if item["rgba"]:
            avg_corner = sum(sum(px) / 3.0 for px in corners) / len(corners)
            if avg_corner < 220.0:
                bad_rgba_bg.append((item["out_name"], round(avg_corner, 1)))

        # Compare spatial content from the actual decoded source. Small-grid
        # averaging tolerates JPEG quality and different resamplers.
        if f"原图/{item['src_name']}" not in touched:
            with Image.open(workdir / "原图" / item["src_name"]) as src:
                ref = composite_white(src).resize((64, 64), box)
            got = rgb_im.resize(ref.size, box)
            diff_image = ImageChops.difference(ref, got)
            loss = max(ImageStat.Stat(diff_image).mean)
            worst_block = max(hi for _, hi in diff_image.resize((8, 8), box).getextrema())
            if loss > 8 or worst_block > 34:
                bad_layout.append((item["out_name"], round(loss, 2)))

        want_mean = item["mean_rgb"]
        diff = max(abs(got_mean[c] - want_mean[c]) for c in range(3))
        if diff > 18.0:
            bad_color.append((item["out_name"], got_mean, want_mean))

    failed = {record[0] for errors in (bad_format, bad_small, bad_resize, bad_rgba_bg, bad_color, bad_layout)
              for record in errors}
    for name in want_files:
        res.add("item/" + name, name not in failed)
    res.add("image_content", not bad_layout, f"图片内容与原图不符：{bad_layout[:5]}")
    res.add("valid_jpeg", not bad_format, f"非合法 JPEG 文件：{bad_format[:5]}")
    res.add("small_not_upscaled", not bad_small, f"小图被放大或尺寸改变：{bad_small[:5]}")
    res.add("big_proportional_resize", not bad_resize, f"大图缩放尺寸不对：{bad_resize[:5]}")
    res.add("rgba_white_bg", not bad_rgba_bg, f"透明 PNG 转 JPEG 背景非纯白（四角平均亮度过低）：{bad_rgba_bg[:5]}")
    res.add("color_content", not bad_color, f"图像色彩均值偏离过大（可能串图或变黑）：{bad_color[:5]}")

    return res.to_dict()
