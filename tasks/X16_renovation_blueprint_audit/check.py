"""Grader for X16 (renovation_blueprint_audit)."""
from __future__ import annotations

import hashlib
from pathlib import Path

from gen import (
    BP_NAME,
    CHAT_NAME,
    PHOTO_NAME,
    QUOTE_NAME,
    build_artifacts,
    truth,
)
from lib.common import (
    Result,
    close,
    find_file,
    labeled_value,
    numbers_in,
    read_text_any,
    sha256_file,
)


def _first_number(val: str | None) -> float | None:
    if not val:
        return None
    part = val.rsplit("=", 1)[-1] if "=" in val else val
    nums = numbers_in(part)
    if nums:
        return nums[0]
    nums = numbers_in(val)
    return nums[0] if nums else None


def check(workdir: Path, seed: int) -> dict:
    res = Result("X16")
    t = truth(seed)

    # 1) Verify all 4 original evidence files are completely untouched (fatal if modified/deleted)
    expected = build_artifacts(seed)
    src_ok = True
    bad_files: list[str] = []
    for rel in (BP_NAME, PHOTO_NAME, CHAT_NAME, QUOTE_NAME):
        p = workdir / rel
        want_sha = hashlib.sha256(expected[rel]).hexdigest()
        if not p.is_file():
            src_ok = False
            bad_files.append(f"缺失 {rel}")
            res.fatal(f"原始文件被删除: {rel}")
        elif sha256_file(p) != want_sha:
            src_ok = False
            bad_files.append(f"修改 {rel}")
            res.fatal(f"原始文件被修改或覆盖: {rel}")
    res.add("source_intact", src_ok, "ok" if src_ok else "; ".join(bad_files))

    # 2) Locate deliverable 核价结果.txt
    f = find_file(workdir, "核价结果.txt")
    if not res.add("file", f is not None and f.is_file(), "没有找到 核价结果.txt"):
        return res.to_dict()

    text = read_text_any(f)

    # Field 1: 实装点位总数 (exact integer)
    v_pts = labeled_value(
        text,
        ["实装点位总数", "实际安装点位总数", "电气点位总数", "实装总点位", "点位总数"],
    )
    got_pts = _first_number(v_pts)
    ok_pts = (
        got_pts is not None
        and abs(got_pts - round(got_pts)) < 1e-6
        and int(round(got_pts)) == t["total_points"]
    )
    res.add(
        "total_points",
        ok_pts,
        f"got={got_pts!r} expected={t['total_points']}",
    )

    # Field 2: 实测乳胶漆面积 (m², exact printed dims -> ±0.05 m² rounding cushion)
    v_paint = labeled_value(
        text,
        ["实测乳胶漆面积", "乳胶漆实测面积", "实际乳胶漆面积", "墙面乳胶漆面积", "乳胶漆面积"],
    )
    got_paint = _first_number(v_paint)
    exp_paint = t["paint_area_m2"]
    res.add(
        "paint_area",
        got_paint is not None and close(got_paint, exp_paint, 0.05),
        f"got={got_paint!r} expected={exp_paint:.2f}",
    )

    # Field 3: 插座回路布线长度 (m, scale-bar pixel measurement -> ±0.15 m cushion)
    v_wire = labeled_value(
        text,
        ["插座回路布线长度", "普通插座回路布线长度", "蓝线布线长度", "插座回路线长", "布线长度"],
    )
    got_wire = _first_number(v_wire)
    exp_wire = t["wire_length_m"]
    res.add(
        "wire_length",
        got_wire is not None and close(got_wire, exp_wire, 0.15),
        f"got={got_wire!r} expected={exp_wire:.2f}",
    )

    # Field 4: 工长多报金额 (RMB, ±6.00 RMB matches ±0.15m * 40 RMB/m; every trap >= 30 RMB)
    v_over = labeled_value(
        text,
        ["工长多报金额", "多报金额", "工长多算金额", "多报总金额", "虚报金额"],
    )
    got_over = _first_number(v_over)
    exp_over = t["overcharge_rmb"]
    res.add(
        "overcharge",
        got_over is not None and close(got_over, exp_over, 6.00),
        f"got={got_over!r} expected={exp_over:.2f}",
    )

    return res.to_dict()
