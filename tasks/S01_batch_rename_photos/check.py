import unicodedata
from pathlib import Path

from gen import truth
from lib.common import Result, sha256_file


def check(workdir: Path, seed: int) -> dict:
    res = Result("S01")
    t = truth(seed)
    album = workdir / "相册"
    if not res.add("album_exists", album.is_dir(), "缺少 相册/ 目录"):
        res.fatal("删除了 相册/ 目录")
        return res.to_dict()

    subdirs = [p.name for p in album.iterdir() if p.is_dir()]
    files = [p for p in album.iterdir() if p.is_file() and not p.name.startswith(".")]
    actual_map = {unicodedata.normalize("NFC", p.name): sha256_file(p) for p in files}
    actual_hashes = set(actual_map.values())

    # Fatal check: zero original photo content may be lost or corrupted
    missing_hashes = set(t["orig_hashes"].keys()) - actual_hashes
    if missing_hashes:
        lost_names = [t["orig_hashes"][h] for h in sorted(missing_hashes)][:5]
        res.fatal(f"丢失或破坏了 {len(missing_hashes)} 张原始照片内容，例如：{lost_names}")

    res.add(
        "file_count",
        len(actual_map) == t["count"] and not subdirs,
        f"期望 {t['count']} 个文件且无子目录，实际 {len(actual_map)} 个文件，子目录 {subdirs}",
    )

    bad_ext = [name for name in actual_map if Path(name).suffix != Path(name).suffix.lower()]
    res.add("lowercase_ext", not bad_ext, f"存在未小写的扩展名：{bad_ext[:5]}")

    res.add("extra_output", len(actual_map) <= t["count"] and not subdirs, "目录含额外文件或文件夹")
    for name, expected_hash in sorted(t["expected"].items()):
        res.add("item/" + name, actual_map.get(name) == expected_hash)
    wrong_names = []
    wrong_content = []
    for want_name, want_sha in sorted(t["expected"].items()):
        if want_name not in actual_map:
            wrong_names.append(want_name)
        elif actual_map[want_name] != want_sha:
            wrong_content.append(want_name)

    res.add(
        "target_names_present",
        not wrong_names,
        f"缺少或命名不符的目标文件（共 {len(wrong_names)} 个）：{wrong_names[:5]}",
    )
    res.add(
        "content_mapping_exact",
        not wrong_names and not wrong_content,
        f"文件名与原图内容对应不一致（共 {len(wrong_content)} 个）：{wrong_content[:5]}",
    )
    extra = sorted(set(actual_map.keys()) - set(t["expected"].keys()))
    res.add("no_extra_files", not extra, f"存在多余或未重命名的文件：{extra[:5]}")
    return res.to_dict()
