import csv
import io
import unicodedata
from pathlib import Path

from gen import truth
from lib.common import Result, file_map

UTF8_BOM = b"\xef\xbb\xbf"


def check(workdir: Path, seed: int) -> dict:
    res = Result("S02")
    t = truth(seed)

    # Fatal check: original 报表/ directory must be untouched
    src_dir = workdir / "报表"
    if not src_dir.is_dir():
        res.fatal("原目录 报表/ 被删除")
    else:
        actual_src = {unicodedata.normalize("NFC", k): v for k, v in file_map(src_dir).items()}
        if actual_src != t["orig_hashes"]:
            res.fatal("修改或删除了原目录 报表/ 中的文件")

    out_dir = workdir / "转换后"
    if not res.add("out_dir_exists", out_dir.is_dir(), "缺少 转换后/ 目录"):
        return res.to_dict()

    out_files = {
        unicodedata.normalize("NFC", p.name): p
        for p in out_dir.iterdir()
        if p.is_file() and not p.name.startswith(".")
    }
    expected_names = set(t["csv_rows"].keys())
    missing = sorted(expected_names - set(out_files.keys()))
    extra = sorted(set(out_files.keys()) - expected_names)
    res.add(
        "file_list_exact",
        not missing and not extra,
        f"缺失：{missing}，多余：{extra}",
    )

    res.add("extra_output", not extra, "不应交付额外报表")
    good = set()
    bom_bad = []
    utf8_bad = []
    blank_bad = []
    content_bad = []

    for fname in sorted(expected_names):
        p = out_files.get(fname)
        if p is None or p.is_symlink():
            continue
        raw = p.read_bytes()
        if not raw.startswith(UTF8_BOM) or raw.startswith(UTF8_BOM + UTF8_BOM):
            bom_bad.append(fname)
            payload = raw[3:] if raw.startswith(UTF8_BOM) else raw
        else:
            payload = raw[3:]

        try:
            text = payload.decode("utf-8")
        except UnicodeDecodeError:
            utf8_bad.append(fname)
            continue

        lines = text.splitlines()
        if any(line.strip() == "" for line in lines):
            blank_bad.append(fname)

        parsed = list(csv.reader(io.StringIO(text)))
        if parsed != t["csv_rows"][fname]:
            content_bad.append(f"{fname}(行数 {len(parsed)} vs {len(t['csv_rows'][fname])})")

        elif fname not in bom_bad and fname not in blank_bad:
            good.add(fname)

    for fname in sorted(expected_names):
        res.add("item/" + fname, fname in good)
    res.add("utf8_bom", not bom_bad, f"未以单个 UTF-8 BOM 开头：{bom_bad}")
    res.add("valid_utf8", not utf8_bad, f"非合法 UTF-8：{utf8_bad}")
    res.add("no_blank_lines", not blank_bad, f"仍包含空白行：{blank_bad}")
    res.add("content_exact", not content_bad and not missing, f"内容不一致：{content_bad[:4]}")
    return res.to_dict()
