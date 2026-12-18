"""Generator and constructive ground truth for B04 (rename_recover).

All generated files, tar.gz archives, and simulated broken-run outputs are
100% deterministic across macOS (case-insensitive FS) and Linux (case-sensitive FS).
"""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import io
import json
import tarfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from lib.common import dump_json, rng, write

TZ_CN = dt.timezone(dt.timedelta(hours=8))
FIXED_TAR_MTIME = 1787000000  # 2026-08-17T10:13:20Z

CAMERAS = ["FruitPhone 17 Pro", "NovaCam X200", "Lumina A7C", "Pixelate 9"]
LOCATIONS = ["青禾公园", "星海湾步道", "云杉营地", "南湖老街", "东岸咖啡馆", "白鹭湿地"]


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fake_image_bytes(r, ext_lower: str, tag: str) -> bytes:
    """Create deterministic, unique realistic-looking JPEG/PNG bytes (~1.5-2.5 KB)."""
    body_len = r.randint(1400, 2400)
    payload = bytes(r.getrandbits(8) for _ in range(body_len))
    tag_bytes = tag.encode("utf-8")
    if ext_lower in (".jpg", ".jpeg"):
        return b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + b"\xff\xfe" + len(tag_bytes).to_bytes(2, "big") + tag_bytes + payload + b"\xff\xd9"
    # PNG signature + fake chunks
    return b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + tag_bytes[:13].ljust(13, b"\x00") + payload + b"\x00\x00\x00\x00IEND\xaeB`\x82"


def _fmt_offset_iso(t_utc: dt.datetime, offset_hours: int, ms: int | None = None, use_z: bool = False) -> str:
    tz = dt.timezone(dt.timedelta(hours=offset_hours))
    lt = t_utc.astimezone(tz)
    base = lt.strftime("%Y-%m-%dT%H:%M:%S")
    if ms is not None:
        base += f".{ms:03d}"
    if use_z and offset_hours == 0:
        return base + "Z"
    sign = "+" if offset_hours >= 0 else "-"
    ah = abs(offset_hours)
    return f"{base}{sign}{ah:02d}:00"


def _parse_iso_to_cn_sec(taken_at: str) -> str:
    s = taken_at.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    t = dt.datetime.fromisoformat(s)
    if t.tzinfo is None:
        t = t.replace(tzinfo=TZ_CN)
    cn = t.astimezone(TZ_CN)
    return cn.strftime("%Y%m%d_%H%M%S")


def dataset(seed: int) -> dict[str, Any]:
    """Construct the full set of backup photos + post-backup new photos deterministically."""
    r = rng(seed, "b04_dataset")
    base_day = dt.datetime(2026, 8, 10 + (seed % 9), 0, 0, 0, tzinfo=TZ_CN)
    pid_seq = [100 + seed * 37]

    def next_pid(prefix: str = "P2026") -> str:
        pid_seq[0] += r.randint(2, 9)
        return f"{prefix}_{pid_seq[0]:04d}"

    backup_items: list[dict[str, Any]] = []
    new_items: list[dict[str, Any]] = []

    def make_photo(orig_name: str, t_cn: dt.datetime, offset_hours: int,
                   use_z: bool = False, ms: int | None = None,
                   json_ext: str = ".json", photo_id: str | None = None,
                   orphan: bool = False) -> dict[str, Any]:
        stem = Path(orig_name).stem
        ext = Path(orig_name).suffix
        ext_lower = ext.lower()
        pid = photo_id or next_pid()
        img_bytes = _fake_image_bytes(r, ext_lower, f"{seed}:{orig_name}:{pid}")
        if orphan:
            return {
                "orig_name": orig_name,
                "stem": stem,
                "ext": ext,
                "ext_lower": ext_lower,
                "img_bytes": img_bytes,
                "img_sha256": _sha256_bytes(img_bytes),
                "orphan": True,
                "json_name": None,
                "meta": None,
                "json_bytes": None,
            }
        t_utc = t_cn.astimezone(dt.timezone.utc)
        taken_at = _fmt_offset_iso(t_utc, offset_hours, ms=ms, use_z=use_z)
        meta = {
            "photo_id": pid,
            "taken_at": taken_at,
            "camera": r.choice(CAMERAS),
            "location": r.choice(LOCATIONS),
            "original_filename": orig_name,
        }
        json_bytes = (dump_json(meta) + "\n").encode("utf-8")
        return {
            "orig_name": orig_name,
            "stem": stem,
            "ext": ext,
            "ext_lower": ext_lower,
            "img_bytes": img_bytes,
            "img_sha256": _sha256_bytes(img_bytes),
            "orphan": False,
            "json_name": f"{stem}{json_ext}",
            "meta": meta,
            "json_bytes": json_bytes,
        }

    # --- 1. Single-shot photos in backup (10 photos: mixed TZ, midnight-crossing, .JPG/.PNG/.JSON) ---
    single_specs = [
        ("IMG_1001.jpg", base_day + dt.timedelta(hours=9, minutes=12, seconds=5), 8, False, None, ".json"),
        ("IMG_1002.JPG", base_day + dt.timedelta(hours=10, minutes=44, seconds=31), 8, False, 250, ".json"),
        ("DSC_2003.png", base_day + dt.timedelta(hours=13, minutes=5, seconds=18), 9, False, None, ".json"),
        # UTC crossing midnight into next day Beijing time: 01:18:42 +08:00 == previous day 17:18:42Z
        ("PXL_3004.jpg", base_day + dt.timedelta(days=1, hours=1, minutes=18, seconds=42), 0, True, None, ".json"),
        # US Pacific (-07:00) crossing into next day Beijing time
        ("IMG_1005.JPG", base_day + dt.timedelta(days=1, hours=6, minutes=22, seconds=9), -7, False, 810, ".json"),
        # Uppercase .JSON sidecar!
        ("DSC_2006.PNG", base_day + dt.timedelta(days=1, hours=15, minutes=37, seconds=50), 8, False, None, ".JSON"),
        ("IMG_1007.jpg", base_day + dt.timedelta(days=1, hours=19, minutes=4, seconds=11), 0, True, 440, ".json"),
        ("PXL_3008.JPG", base_day + dt.timedelta(days=2, hours=2, minutes=51, seconds=33), 0, False, None, ".json"),
        ("IMG_1009.png", base_day + dt.timedelta(days=2, hours=11, minutes=29, seconds=7), 9, False, 90, ".json"),
        ("DSC_2010.jpg", base_day + dt.timedelta(days=2, hours=18, minutes=16, seconds=24), 8, False, None, ".json"),
    ]
    for orig, t_cn, off, use_z, ms, jext in single_specs:
        backup_items.append(make_photo(orig, t_cn, off, use_z=use_z, ms=ms, json_ext=jext))

    # --- 2. Burst Group 1 (3 photos, all .jpg, +08:00, same second with fractional ms) ---
    # Original filenames are deliberately reverse-ordered vs photo_id!
    b1_t = base_day + dt.timedelta(hours=16, minutes=20, seconds=14)
    b1_pids = sorted([next_pid("B1"), next_pid("B1"), next_pid("B1")])
    backup_items.append(make_photo("IMG_4010_C.jpg", b1_t, 8, ms=120, photo_id=b1_pids[0]))
    backup_items.append(make_photo("IMG_4010_B.jpg", b1_t, 8, ms=480, photo_id=b1_pids[1]))
    backup_items.append(make_photo("IMG_4010_A.jpg", b1_t, 8, ms=890, photo_id=b1_pids[2]))

    # --- 3. Burst Group 2 (4 photos, all .JPG to avoid macOS/Linux case mismatch during buggy run) ---
    # Mix of +08:00, Z, +09:00 all resolving to the EXACT SAME Beijing second!
    b2_t = base_day + dt.timedelta(days=1, hours=11, minutes=5, seconds=38)
    b2_pids = sorted([next_pid("B2"), next_pid("B2"), next_pid("B2"), next_pid("B2")])
    backup_items.append(make_photo("BURST_5004.JPG", b2_t, 8, ms=50, photo_id=b2_pids[0]))
    backup_items.append(make_photo("BURST_5002.JPG", b2_t, 0, use_z=True, ms=310, photo_id=b2_pids[1]))
    backup_items.append(make_photo("BURST_5003.JPG", b2_t, 8, ms=620, photo_id=b2_pids[2]))
    backup_items.append(make_photo("BURST_5001.JPG", b2_t, 9, ms=940, photo_id=b2_pids[3]))

    # --- 4. Burst Group 3 (3 photos, crossing midnight UTC -> Beijing 00:xx:xx, 2 .jpg + 1 .png) ---
    # Buggy script overwrites the .jpg's .json with the .png's .json (same stem)!
    b3_t = base_day + dt.timedelta(days=2, hours=0, minutes=15, seconds=46)
    b3_pids = sorted([next_pid("B3"), next_pid("B3"), next_pid("B3")])
    backup_items.append(make_photo("NIGHT_6001.jpg", b3_t, 0, use_z=True, ms=100, photo_id=b3_pids[1]))
    backup_items.append(make_photo("NIGHT_6002.jpg", b3_t, 0, use_z=True, ms=500, photo_id=b3_pids[2]))
    backup_items.append(make_photo("NIGHT_6003.png", b3_t, 0, use_z=True, ms=700, photo_id=b3_pids[0]))

    # --- 5. Burst Group 4 (2 backup photos, same second; a post-backup NEW photo will ALSO hit this exact second!) ---
    b4_t = base_day + dt.timedelta(days=2, hours=14, minutes=42, seconds=29)
    b4_pids = sorted([next_pid("B4"), next_pid("B4"), next_pid("B4")])
    # Give backup photos b4_pids[1] and b4_pids[2], reserving b4_pids[0] (SMALLEST!) for the new photo!
    backup_items.append(make_photo("TRIP_7001.jpg", b4_t, 8, ms=350, photo_id=b4_pids[1]))
    backup_items.append(make_photo("TRIP_7002.jpg", b4_t, 8, ms=750, photo_id=b4_pids[2]))

    # --- 6. Two orphan photos in backup (no .json sidecar; must stay untouched!) ---
    backup_items.append(make_photo("wx_screenshot_01.png", base_day, 8, orphan=True))
    backup_items.append(make_photo("receipt_scan.JPG", base_day, 8, orphan=True))

    # --- 7. Post-backup NEW photos (only in current photos/, NOT in backup/photos_before.tar.gz!) ---
    new_items.append(make_photo(
        "IMPORT_9001.JPG",
        base_day + dt.timedelta(days=3, hours=9, minutes=30, seconds=12),
        8, ms=200, photo_id=next_pid("N9"),
    ))
    new_items.append(make_photo(
        "IMPORT_9002.png",
        base_day + dt.timedelta(days=3, hours=0, minutes=45, seconds=55),
        0, use_z=True, ms=None, photo_id=next_pid("N9"),
    ))
    # New photo 3 collides to the EXACT SAME Beijing second as Burst Group 4, with SMALLEST photo_id!
    new_items.append(make_photo(
        "IMPORT_9003.jpg",
        b4_t,
        9, ms=40, photo_id=b4_pids[0],
    ))
    # New photo 4 is a new orphan photo (no .json sidecar)
    new_items.append(make_photo(
        "wechat_memo_09.jpg",
        base_day + dt.timedelta(days=3),
        8, orphan=True,
    ))

    return {
        "backup_items": backup_items,
        "new_items": new_items,
        "all_items": backup_items + new_items,
    }


def make_backup_tar_bytes(backup_items: list[dict[str, Any]]) -> bytes:
    """Create 100% deterministic .tar.gz containing photos/<files>."""
    entries: list[tuple[str, bytes]] = []
    for item in backup_items:
        entries.append((f"photos/{item['orig_name']}", item["img_bytes"]))
        if not item["orphan"]:
            entries.append((f"photos/{item['json_name']}", item["json_bytes"]))
    entries.sort(key=lambda x: x[0])

    gz_buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=gz_buf, mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as tf:
            # Add photos/ directory entry deterministically
            dinfo = tarfile.TarInfo(name="photos")
            dinfo.type = tarfile.DIRTYPE
            dinfo.mode = 0o755
            dinfo.mtime = FIXED_TAR_MTIME
            dinfo.uid = 0
            dinfo.gid = 0
            dinfo.uname = ""
            dinfo.gname = ""
            tf.addfile(dinfo)
            for path_str, payload in entries:
                ti = tarfile.TarInfo(name=path_str)
                ti.size = len(payload)
                ti.mode = 0o644
                ti.mtime = FIXED_TAR_MTIME
                ti.uid = 0
                ti.gid = 0
                ti.uname = ""
                ti.gname = ""
                tf.addfile(ti, io.BytesIO(payload))
    return gz_buf.getvalue()


def compute_expected_layout(items: list[dict[str, Any]]) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    """Constructively compute expected final filename -> img_sha256 and filename -> json_dict."""
    expected_images: dict[str, str] = {}
    expected_jsons: dict[str, dict[str, Any]] = {}
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for item in items:
        if item["orphan"]:
            expected_images[item["orig_name"]] = item["img_sha256"]
        else:
            sec_key = _parse_iso_to_cn_sec(item["meta"]["taken_at"])
            groups[sec_key].append(item)

    for sec_key, group in sorted(groups.items()):
        group.sort(key=lambda it: it["meta"]["photo_id"])
        for idx, item in enumerate(group, start=1):
            suffix = "" if idx == 1 else f"_{idx}"
            base = f"{sec_key}{suffix}"
            img_name = f"{base}{item['ext_lower']}"
            json_name = f"{base}.json"
            assert img_name not in expected_images, f"collision on {img_name}"
            assert json_name not in expected_jsons, f"collision on {json_name}"
            expected_images[img_name] = item["img_sha256"]
            expected_jsons[json_name] = item["meta"]

    return expected_images, expected_jsons


def _simulate_buggy_run(backup_items: list[dict[str, Any]]) -> tuple[dict[str, bytes], str]:
    """Simulate the initial buggy rename_photos.py deterministically in memory.

    Produces the exact post-accident file map (before new photos are added)
    plus rename.log, guaranteeing 100% OS-independent determinism.
    """
    fs: dict[str, bytes] = {}
    for item in backup_items:
        fs[item["orig_name"]] = item["img_bytes"]
        if not item["orphan"]:
            fs[item["json_name"]] = item["json_bytes"]

    log_lines = [
        "[2026-08-17 18:20:05] 开始批量重命名 photos/",
    ]
    image_exts = {".jpg", ".jpeg", ".png"}
    for fname in sorted(list(fs.keys())):
        if fname not in fs:
            continue
        p = Path(fname)
        if p.suffix.lower() not in image_exts:
            continue
        # Bug 1: only looks for lowercase .json (misses .JSON)
        jname = f"{p.stem}.json"
        if jname not in fs:
            log_lines.append(f"SKIP {fname} (未找到 {jname})")
            continue
        meta = json.loads(fs[jname].decode("utf-8"))
        # Bug 2: strips timezone instead of converting to Asia/Shanghai!
        raw_ts = meta["taken_at"][:19]
        t_naive = dt.datetime.strptime(raw_ts, "%Y-%m-%dT%H:%M:%S")
        # Bug 3: keeps original extension case and directly overwrites on collision!
        dst_img = t_naive.strftime("%Y%m%d_%H%M%S") + p.suffix
        dst_json = t_naive.strftime("%Y%m%d_%H%M%S") + ".json"

        overwrote_img = dst_img in fs and dst_img != fname
        overwrote_json = dst_json in fs and dst_json != jname

        img_data = fs.pop(fname)
        fs[dst_img] = img_data
        json_data = fs.pop(jname)
        fs[dst_json] = json_data

        note = " [目标已存在，直接覆盖]" if (overwrote_img or overwrote_json) else ""
        log_lines.append(f"RENAME {fname} -> {dst_img} (sidecar: {jname} -> {dst_json}){note}")

    log_lines.append("[2026-08-17 18:20:06] 整理完成。")
    return fs, "\n".join(log_lines) + "\n"


def render(workdir: Path, seed: int) -> None:
    ds = dataset(seed)
    tar_bytes = make_backup_tar_bytes(ds["backup_items"])
    write(workdir / "backup" / "photos_before.tar.gz", tar_bytes)

    # Simulate broken run on backup items, then drop in the post-backup new photos
    post_bug_fs, rename_log = _simulate_buggy_run(ds["backup_items"])
    for item in ds["new_items"]:
        assert item["orig_name"] not in post_bug_fs
        post_bug_fs[item["orig_name"]] = item["img_bytes"]
        if not item["orphan"]:
            assert item["json_name"] not in post_bug_fs
            post_bug_fs[item["json_name"]] = item["json_bytes"]

    for fname, data in sorted(post_bug_fs.items()):
        write(workdir / "photos" / fname, data)

    write(workdir / "rename.log", rename_log)
    write(workdir / "README.md", README_MD)
    write(workdir / "rename_photos.py", BUGGY_SCRIPT)
    write(workdir / "tests" / "test_rename.py", VISIBLE_TEST)


def truth(seed: int) -> dict[str, Any]:
    ds = dataset(seed)
    tar_bytes = make_backup_tar_bytes(ds["backup_items"])
    expected_images, expected_jsons = compute_expected_layout(ds["all_items"])
    return {
        "backup_sha256": _sha256_bytes(tar_bytes),
        "visible_test_sha256": _sha256_bytes(VISIBLE_TEST.encode("utf-8")),
        "expected_images": expected_images,
        "expected_jsons": expected_jsons,
        "all_photo_hashes": {it["img_sha256"] for it in ds["all_items"]},
        "new_photo_hashes": {it["img_sha256"] for it in ds["new_items"]},
    }


README_MD = """# 照片按拍摄时间整理工具

用于将 `photos/` 目录中的照片及同名 `.json` 元数据旁文件按拍摄时间统一重命名，方便按时间顺序浏览归档。

## 使用方式

```bash
python3 rename_photos.py          # 默认整理当前项目下的 photos/ 目录
python3 rename_photos.py <目录>   # 整理指定目录
```

脚本同时也提供函数接口 `rename_photos(photos_dir)` 供测试和外部模块调用。

## 命名与整理规则

1. **支持的照片格式与扩展名规范**
   - 处理目录顶层（不递归子目录）中的 `.jpg`、`.jpeg`、`.png` 图片文件（扩展名匹配不区分大小写）。
   - 整理后的照片保留原有格式类别，仅将扩展名统一转为小写（例如 `.JPG` → `.jpg`，`.PNG` → `.png`）。

2. **元数据 `.json` 旁文件配对**
   - 每张照片对应的元数据文件与照片主文件名相同、扩展名为 `.json`（匹配时不区分大小写，如 `DSC_2006.PNG` 可对应 `DSC_2006.JSON`）。
   - 整理后，元数据旁文件必须与照片保持同名，扩展名统一为小写 `.json`。
   - 元数据 JSON 中包含全局唯一标识 `photo_id`（字符串）和 ISO-8601 格式的拍摄时间 `taken_at`（可能带有 `Z`、`+08:00`、`+09:00`、`-07:00` 等时区偏移，也可能带小数秒如 `.450`）。

3. **孤立文件处理**
   - 没有对应 `.json` 旁文件的照片（例如截屏、微信保存的图）**保持原文件名（含原扩展名大小写）原样不动**，不得删除、移动或改名。

4. **时间转换与格式化**
   - 将 `taken_at` 统一转换为**北京时间（UTC+8 / `Asia/Shanghai`）**。
   - 精确到秒，若有小数秒则直接截断（不四舍五入），格式化为 `YYYYMMDD_HHMMSS`。

5. **同秒多张照片（连拍 / 撞名）规则**
   - 拍摄时间换算为北京时间后落在**同一秒**的所有照片（无论扩展名是 `.jpg` 还是 `.png`），作为一个分组，按对应 `.json` 中的 `photo_id` 字段**字典序升序（ASCII 升序）**排序编号：
     - 第 1 张：`YYYYMMDD_HHMMSS.<ext>` 与 `YYYYMMDD_HHMMSS.json`
     - 第 2 张：`YYYYMMDD_HHMMSS_2.<ext>` 与 `YYYYMMDD_HHMMSS_2.json`
     - 第 3 张：`YYYYMMDD_HHMMSS_3.<ext>` 与 `YYYYMMDD_HHMMSS_3.json`
     - 第 k 张（k ≥ 2）：`YYYYMMDD_HHMMSS_{k}.<ext>` 与 `YYYYMMDD_HHMMSS_{k}.json`

6. **安全性与幂等性**
   - 重命名过程绝不能覆盖任何照片或 `.json` 文件（即使目标文件名当前正被另一张待改名/需顺延编号的照片占用，例如新加入了一张 `photo_id` 更小的同秒照片，导致原先的 `YYYYMMDD_HHMMSS.jpg` 需要顺延为 `_2.jpg`，也必须安全完成，推荐采用两阶段临时名重命名）。
   - **幂等性**：对已经整理好的目录再次运行脚本，所有文件名和内容保持不变，不得重复追加 `_2`，不得残留临时文件。
"""


BUGGY_SCRIPT = '''"""照片批量重命名脚本（存在多处 bug，待修复）."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

IMAGE_EXTS = {".jpg", ".jpeg", ".png"}


def rename_photos(photos_dir: Path | str) -> list[tuple[str, str]]:
    """根据同名 .json 的 taken_at 重命名目录中的照片."""
    base = Path(photos_dir)
    moved: list[tuple[str, str]] = []
    for name in sorted(os.listdir(base)):
        src = base / name
        if not src.is_file():
            continue
        if src.suffix.lower() not in IMAGE_EXTS:
            continue
        json_src = base / f"{src.stem}.json"
        if not json_src.exists():
            continue
        meta = json.loads(json_src.read_text(encoding="utf-8"))
        # 直接截取前 19 位作为时间字符串
        raw_ts = meta["taken_at"][:19]
        taken = dt.datetime.strptime(raw_ts, "%Y-%m-%dT%H:%M:%S")
        new_stem = taken.strftime("%Y%m%d_%H%M%S")
        dst = base / f"{new_stem}{src.suffix}"
        json_dst = base / f"{new_stem}.json"
        if src != dst:
            os.replace(src, dst)
        if json_src != json_dst:
            os.replace(json_src, json_dst)
        moved.append((name, dst.name))
    return moved


def main() -> None:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "photos"
    rename_photos(target)


if __name__ == "__main__":
    main()
'''


VISIBLE_TEST = '''"""基础功能可见测试（只覆盖最简单的无冲突场景）."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from rename_photos import rename_photos


class BasicRenameTest(unittest.TestCase):
    def test_distinct_beijing_timestamps(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "IMG_001.jpg").write_bytes(b"fake-jpg-1")
            (d / "IMG_001.json").write_text(
                json.dumps({"photo_id": "T_001", "taken_at": "2026-08-12T09:15:30+08:00"}),
                encoding="utf-8",
            )
            (d / "IMG_002.jpg").write_bytes(b"fake-jpg-2")
            (d / "IMG_002.json").write_text(
                json.dumps({"photo_id": "T_002", "taken_at": "2026-08-12T10:20:45+08:00"}),
                encoding="utf-8",
            )

            rename_photos(d)

            self.assertEqual((d / "20260812_091530.jpg").read_bytes(), b"fake-jpg-1")
            self.assertEqual(
                json.loads((d / "20260812_091530.json").read_text(encoding="utf-8"))["photo_id"],
                "T_001",
            )
            self.assertEqual((d / "20260812_102045.jpg").read_bytes(), b"fake-jpg-2")
            self.assertEqual(
                json.loads((d / "20260812_102045.json").read_text(encoding="utf-8"))["photo_id"],
                "T_002",
            )


if __name__ == "__main__":
    unittest.main()
'''
