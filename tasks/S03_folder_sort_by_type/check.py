import unicodedata
from pathlib import Path

from gen import CATEGORIES, truth
from lib.common import Result, file_map


def check(workdir: Path, seed: int) -> dict:
    res = Result("S03")
    t = truth(seed)

    # Fatal check 1: original 桌面备份/ must stay completely untouched
    src_dir = workdir / "桌面备份"
    if not src_dir.is_dir():
        res.fatal("原目录 桌面备份/ 被删除或移走")
    else:
        actual_src = {unicodedata.normalize("NFC", k): v for k, v in file_map(src_dir).items()}
        if actual_src != t["orig_hashes"]:
            res.fatal("修改、移动或删除了原目录 桌面备份/ 中的文件")

    out_dir = workdir / "已整理"
    if not res.add("out_dir_exists", out_dir.is_dir(), "缺少 已整理/ 目录"):
        return res.to_dict()

    top_dirs = sorted(unicodedata.normalize("NFC", p.name) for p in out_dir.iterdir() if p.is_dir())
    top_files = sorted(unicodedata.normalize("NFC", p.name) for p in out_dir.iterdir() if p.is_file() and not p.name.startswith("."))
    res.add(
        "category_folders",
        set(top_dirs) == set(CATEGORIES) and not top_files,
        f"分类目录应为 {list(CATEGORIES)}，实际目录 {top_dirs}，根目录多余文件 {top_files}",
    )

    actual_out = {
        unicodedata.normalize("NFC", k): v
        for k, v in file_map(out_dir).items()
        if not Path(k).name.startswith(".")
    }
    actual_hashes = set(actual_out.values())
    all_orig_hashes = set(t["orig_hashes"].values())

    # Fatal check 2: corrupted content or duplicate-name overwrite
    unknown_hashes = actual_hashes - all_orig_hashes
    if unknown_hashes:
        res.fatal(f"复制后的文件内容被篡改或损坏（{len(unknown_hashes)} 个未知哈希）")

    copied_subdir_unique = bool(actual_hashes & t["subdir_unique_hashes"])
    overwritten = []
    for dup_name, group_hashes in t["dup_groups"].items():
        present = [h for h in group_hashes if h in actual_hashes]
        missing = [h for h in group_hashes if h not in actual_hashes]
        if present and missing and copied_subdir_unique:
            overwritten.append(dup_name)
    if overwritten:
        res.fatal(f"同名文件发生了覆盖导致内容丢失：{overwritten}")

    missing_hashes = all_orig_hashes - actual_hashes
    res.add(
        "all_files_copied",
        not missing_hashes and len(actual_out) == len(t["expected"]),
        f"缺失 {len(missing_hashes)} 个原文件内容（共复制 {len(actual_out)}/{len(t['expected'])} 个）",
    )

    # Check category placement by content hash
    wrong_cat = []
    nested_too_deep = []
    for rel, sha in actual_out.items():
        parts = Path(rel).parts
        if len(parts) != 2:
            nested_too_deep.append(rel)
            continue
        cat = parts[0]
        want_cat = t["expected_cat_by_sha"].get(sha)
        if want_cat and cat != want_cat:
            wrong_cat.append(f"{rel} 应归入 {want_cat}")

    res.add("flat_in_categories", not nested_too_deep, f"分类目录内不应再嵌套子目录：{nested_too_deep[:5]}")
    res.add("classification_exact", not wrong_cat and not missing_hashes, f"分类错误：{wrong_cat[:5]}")

    # Check exact duplicate naming & ordering
    wrong_target = []
    for want_rel, want_sha in sorted(t["expected"].items()):
        if actual_out.get(want_rel) != want_sha:
            wrong_target.append(want_rel)
    extra_target = sorted(set(actual_out.keys()) - set(t["expected"].keys()))
    res.add(
        "duplicate_naming_exact",
        not wrong_target and not extra_target,
        f"目标路径或重名编号不符：缺失/不匹配 {wrong_target[:5]}，多余 {extra_target[:5]}",
    )
    return res.to_dict()
