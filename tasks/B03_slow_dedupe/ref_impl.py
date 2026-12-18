"""Reference implementations (original slow + fast verified equivalent) for B03.

Lives ONLY in the task directory (never written to workdir).
"""
from __future__ import annotations

import csv
import io
import re

FIELDNAMES = ["id", "name", "phone", "email", "company", "tags", "updated_at", "notes"]
BACKFILL_FIELDS = ("email", "company", "notes")
_FW_MAP = str.maketrans("０１２３４５６７８９＋－（）　", "0123456789+-() ")
_WS_PAREN_RE = re.compile(r"[\s()]+")
_TAG_SPLIT_RE = re.compile(r"[;,；，]")


def normalize_phone(raw: str) -> str:
    if not raw:
        return ""
    if len(raw) == 11 and raw.isascii() and raw.isdigit():
        return raw
    s = raw.translate(_FW_MAP).strip()
    s = _WS_PAREN_RE.sub("", s)
    if s.startswith("+86"):
        s = s[3:]
    elif s.startswith("0086"):
        s = s[4:]
    elif s.startswith("86-"):
        s = s[3:]
    elif s.startswith("86") and len(s.replace("-", "")) == 13:
        s = s[2:]
    s = s.replace("-", "")
    return s


def _merge_tags(group_rows: list[tuple[int, dict[str, str]]]) -> str:
    seen: set[str] = set()
    out: list[str] = []
    for _, row in group_rows:
        raw = row.get("tags") or ""
        for part in _TAG_SPLIT_RE.split(raw):
            t = part.strip()
            if t and t not in seen:
                seen.add(t)
                out.append(t)
    return ";".join(out)


def _merge_group(group_rows: list[tuple[int, dict[str, str]]]) -> dict[str, str]:
    ranked = sorted(group_rows, key=lambda item: (item[1]["updated_at"], item[0]), reverse=True)
    winner = dict(ranked[0][1])
    for field in BACKFILL_FIELDS:
        if not winner[field].strip():
            for _, cand in ranked[1:]:
                if cand[field].strip():
                    winner[field] = cand[field]
                    break
    winner["tags"] = _merge_tags(group_rows)
    return winner


def slow_merge_bytes(raw_csv: bytes) -> bytes:
    """Exact original O(n^2) reference semantics."""
    text = raw_csv.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    rows = list(reader)

    entries: list[tuple[bool, list[tuple[int, dict[str, str]]]]] = []
    for idx, row in enumerate(rows):
        key = normalize_phone(row["phone"])
        if not key:
            entries.append((True, [(idx, row)]))
            continue
        matched = None
        for is_empty, grp in entries:
            if is_empty:
                continue
            if normalize_phone(grp[0][1]["phone"]) == key:
                matched = grp
                break
        if matched is not None:
            matched.append((idx, row))
        else:
            entries.append((False, [(idx, row)]))

    merged: list[dict[str, str]] = []
    for is_empty, grp in entries:
        if is_empty:
            merged.append(grp[0][1])
        else:
            merged.append(_merge_group(grp))

    buf = io.StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=FIELDNAMES,
        lineterminator="\r\n",
        quoting=csv.QUOTE_MINIMAL,
    )
    writer.writeheader()
    for row in merged:
        writer.writerow(row)
    return buf.getvalue().encode("utf-8-sig")


def fast_ref_bytes(raw_csv: bytes) -> bytes:
    """Fast O(n) reference implementation (verified against slow_merge_bytes on small inputs)."""
    text = raw_csv.decode("utf-8-sig")
    reader = csv.reader(io.StringIO(text, newline=""))
    header = next(reader)
    assert header == FIELDNAMES

    # slot: (True, row) or (False, [win_row, win_rank, e_val, e_rank, c_val, c_rank, n_val, n_rank, tags_list, tags_set])
    order: list[tuple[bool, list]] = []
    by_key: dict[str, list] = {}
    norm_cache: dict[str, str] = {}
    tag_split = _TAG_SPLIT_RE.split

    for idx, row in enumerate(reader):
        raw_phone = row[2]
        key = norm_cache.get(raw_phone)
        if key is None:
            key = normalize_phone(raw_phone)
            norm_cache[raw_phone] = key
        if not key:
            order.append((True, row))
            continue
        rank = (row[6], idx)
        st = by_key.get(key)
        if st is None:
            t_list: list[str] = []
            t_set: set[str] = set()
            if row[5]:
                for part in tag_split(row[5]):
                    t = part.strip()
                    if t and t not in t_set:
                        t_set.add(t)
                        t_list.append(t)
            st = [
                row, rank,
                row[3], rank if row[3].strip() else None,
                row[4], rank if row[4].strip() else None,
                row[7], rank if row[7].strip() else None,
                t_list, t_set,
            ]
            by_key[key] = st
            order.append((False, st))
        else:
            if rank > st[1]:
                st[0] = row
                st[1] = rank
            if row[3].strip() and (st[3] is None or rank > st[3]):
                st[2] = row[3]
                st[3] = rank
            if row[4].strip() and (st[5] is None or rank > st[5]):
                st[4] = row[4]
                st[5] = rank
            if row[7].strip() and (st[7] is None or rank > st[7]):
                st[6] = row[7]
                st[7] = rank
            if row[5]:
                t_list = st[8]
                t_set = st[9]
                for part in tag_split(row[5]):
                    t = part.strip()
                    if t and t not in t_set:
                        t_set.add(t)
                        t_list.append(t)

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(FIELDNAMES)
    for is_empty, payload in order:
        if is_empty:
            writer.writerow(payload)
        else:
            win = payload[0]
            email = win[3] if win[3].strip() else (payload[2] if payload[3] is not None else win[3])
            comp = win[4] if win[4].strip() else (payload[4] if payload[5] is not None else win[4])
            notes = win[7] if win[7].strip() else (payload[6] if payload[7] is not None else win[7])
            writer.writerow([win[0], win[1], win[2], email, comp, ";".join(payload[8]), win[6], notes])
    return buf.getvalue().encode("utf-8-sig")


ORIGINAL_MERGE_CONTACTS_PY = r'''"""Merge and deduplicate exported contact CSV files.

Usage:
    python3 tools/merge_contacts.py <input.csv> <output.csv>
"""
from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

FIELDNAMES = ["id", "name", "phone", "email", "company", "tags", "updated_at", "notes"]
BACKFILL_FIELDS = ("email", "company", "notes")
_FW_MAP = str.maketrans("０１２３４５６７８９＋－（）　", "0123456789+-() ")
_WS_PAREN_RE = re.compile(r"[\s()]+")
_TAG_SPLIT_RE = re.compile(r"[;,；，]")


def normalize_phone(raw: str) -> str:
    """Normalize phone string for deduplication key matching."""
    if not raw:
        return ""
    s = raw.translate(_FW_MAP).strip()
    s = _WS_PAREN_RE.sub("", s)
    if s.startswith("+86"):
        s = s[3:]
    elif s.startswith("0086"):
        s = s[4:]
    elif s.startswith("86-"):
        s = s[3:]
    elif s.startswith("86") and len(s.replace("-", "")) == 13:
        s = s[2:]
    s = s.replace("-", "")
    return s


def _merge_tags(group_rows: list[tuple[int, dict[str, str]]]) -> str:
    merged_tags: list[str] = []
    for _, row in group_rows:
        raw = row.get("tags") or ""
        for part in _TAG_SPLIT_RE.split(raw):
            tag = part.strip()
            if tag and tag not in merged_tags:
                merged_tags.append(tag)
    return ";".join(merged_tags)


def _merge_group(group_rows: list[tuple[int, dict[str, str]]]) -> dict[str, str]:
    ranked = sorted(
        group_rows,
        key=lambda item: (item[1]["updated_at"], item[0]),
        reverse=True,
    )
    winner = dict(ranked[0][1])
    for field in BACKFILL_FIELDS:
        if not winner[field].strip():
            for _, cand in ranked[1:]:
                if cand[field].strip():
                    winner[field] = cand[field]
                    break
    winner["tags"] = _merge_tags(group_rows)
    return winner


def merge_contacts_file(input_path: str | Path, output_path: str | Path) -> int:
    """Read input_path CSV, deduplicate/merge contacts, write to output_path.

    Returns the number of data rows written.
    """
    with open(input_path, "r", encoding="utf-8-sig", newline="") as fin:
        rows = list(csv.DictReader(fin))

    # Group rows preserving first appearance order; empty phones are never merged
    entries: list[tuple[bool, list[tuple[int, dict[str, str]]]]] = []
    for idx, row in enumerate(rows):
        key = normalize_phone(row["phone"])
        if not key:
            entries.append((True, [(idx, row)]))
            continue
        matched = None
        for is_empty, grp in entries:
            if is_empty:
                continue
            if normalize_phone(grp[0][1]["phone"]) == key:
                matched = grp
                break
        if matched is not None:
            matched.append((idx, row))
        else:
            entries.append((False, [(idx, row)]))

    merged_rows: list[dict[str, str]] = []
    for is_empty, grp in entries:
        if is_empty:
            merged_rows.append(grp[0][1])
        else:
            merged_rows.append(_merge_group(grp))

    with open(output_path, "w", encoding="utf-8-sig", newline="") as fout:
        writer = csv.DictWriter(
            fout,
            fieldnames=FIELDNAMES,
            lineterminator="\r\n",
            quoting=csv.QUOTE_MINIMAL,
        )
        writer.writeheader()
        for row in merged_rows:
            writer.writerow(row)

    return len(merged_rows)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("Usage: python3 tools/merge_contacts.py <input.csv> <output.csv>", file=sys.stderr)
        return 2
    merge_contacts_file(args[0], args[1])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''
