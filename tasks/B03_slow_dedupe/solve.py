"""Reference solution for B03: O(n) exact-byte optimization of tools/merge_contacts.py."""
from __future__ import annotations

from pathlib import Path

OPTIMIZED_MERGE_CONTACTS_PY = r'''"""Merge and deduplicate exported contact CSV files (O(n) optimized).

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


def merge_contacts_file(input_path: str | Path, output_path: str | Path) -> int:
    """Read input_path CSV, deduplicate/merge contacts in O(n), write to output_path.

    Preserves byte-for-byte identical output to the original implementation.
    """
    with open(input_path, "r", encoding="utf-8-sig", newline="") as fin:
        reader = csv.reader(fin)
        try:
            header = next(reader)
        except StopIteration:
            with open(output_path, "w", encoding="utf-8-sig", newline="") as fout:
                w = csv.writer(fout, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
                w.writerow(FIELDNAMES)
            return 0

        col_idx = {name: i for i, name in enumerate(header)}
        i_id = col_idx["id"]
        i_name = col_idx["name"]
        i_phone = col_idx["phone"]
        i_email = col_idx["email"]
        i_company = col_idx["company"]
        i_tags = col_idx["tags"]
        i_upd = col_idx["updated_at"]
        i_notes = col_idx["notes"]
        same_order = (header == FIELDNAMES)

        # Output slots in first-appearance order:
        # Either (True, raw_row_list) for empty phone, or (False, state_list) for keyed phone.
        # state = [win_row, win_rank, email_val, email_rank, comp_val, comp_rank, notes_val, notes_rank, tags_list, tags_set]
        slots: list[tuple[bool, list]] = []
        by_key: dict[str, list] = {}
        norm_cache: dict[str, str] = {}
        tag_split = _TAG_SPLIT_RE.split

        for idx, raw_row in enumerate(reader):
            if same_order:
                row = raw_row
            else:
                row = [
                    raw_row[i_id],
                    raw_row[i_name],
                    raw_row[i_phone],
                    raw_row[i_email],
                    raw_row[i_company],
                    raw_row[i_tags],
                    raw_row[i_upd],
                    raw_row[i_notes],
                ]

            raw_phone = row[2]
            key = norm_cache.get(raw_phone)
            if key is None:
                key = normalize_phone(raw_phone)
                norm_cache[raw_phone] = key

            if not key:
                slots.append((True, row))
                continue

            rank = (row[6], idx)
            st = by_key.get(key)
            if st is None:
                tags_list: list[str] = []
                tags_set: set[str] = set()
                t_raw = row[5]
                if t_raw:
                    for part in tag_split(t_raw):
                        t = part.strip()
                        if t and t not in tags_set:
                            tags_set.add(t)
                            tags_list.append(t)
                e_val = row[3]
                e_rank = rank if e_val.strip() else None
                c_val = row[4]
                c_rank = rank if c_val.strip() else None
                n_val = row[7]
                n_rank = rank if n_val.strip() else None
                st = [row, rank, e_val, e_rank, c_val, c_rank, n_val, n_rank, tags_list, tags_set]
                by_key[key] = st
                slots.append((False, st))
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
                t_raw = row[5]
                if t_raw:
                    tags_list = st[8]
                    tags_set = st[9]
                    for part in tag_split(t_raw):
                        t = part.strip()
                        if t and t not in tags_set:
                            tags_set.add(t)
                            tags_list.append(t)

    with open(output_path, "w", encoding="utf-8-sig", newline="") as fout:
        writer = csv.writer(fout, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
        writer.writerow(FIELDNAMES)
        for is_empty, payload in slots:
            if is_empty:
                writer.writerow(payload)
            else:
                win = payload[0]
                email = win[3] if win[3].strip() else (payload[2] if payload[3] is not None else win[3])
                comp = win[4] if win[4].strip() else (payload[4] if payload[5] is not None else win[4])
                notes = win[7] if win[7].strip() else (payload[6] if payload[7] is not None else win[7])
                writer.writerow([
                    win[0],
                    win[1],
                    win[2],
                    email,
                    comp,
                    ";".join(payload[8]),
                    win[6],
                    notes,
                ])

    return len(slots)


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


def solve(workdir: Path, seed: int) -> None:
    (Path(workdir) / "tools" / "merge_contacts.py").write_text(
        OPTIMIZED_MERGE_CONTACTS_PY, encoding="utf-8"
    )
