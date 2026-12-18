"""Generator for B03: slow contact CSV deduplication optimization."""
from __future__ import annotations

import csv
import hashlib
import io
from pathlib import Path

from lib.common import rng, write
from ref_impl import FIELDNAMES, ORIGINAL_MERGE_CONTACTS_PY

SURNAMES = ["林", "陈", "周", "赵", "孙", "吴", "郑", "王", "黄", "徐", "马", "朱", "胡", "郭", "何", "高"]
GIVENS = ["小满", "明", "雨", "磊", "晴", "浩", "佳", "飞", "宁", "伟", "静", "洋", "晨", "雪", "凯", "琳"]
COMPANIES = ["星河贸易", "青云科技", "南风物流", "海川实业", "明月咨询", "辰光设计", "松柏建筑", "禾丰食品"]
TAG_POOL = ["VIP", "北京", "上海", "老客", "渠道", "重点跟进", "已签约", "展会", "推荐"]
_HALF_TO_FULL = str.maketrans("0123456789+-()", "０１２３４５６７８９＋－（）")


def _to_csv_bytes(rows: list[dict[str, str]]) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=FIELDNAMES, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return buf.getvalue().encode("utf-8-sig")


def _variant_phone(r, base11: str) -> str:
    p1, p2, p3 = base11[:3], base11[3:7], base11[7:]
    style = r.randint(0, 7)
    if style == 0:
        return base11
    if style == 1:
        return f"+86 {p1}-{p2}-{p3}"
    if style == 2:
        return f"0086 {p1} {p2} {p3}"
    if style == 3:
        return f"86-{p1}-{p2}-{p3}"
    if style == 4:
        return f"({p1}) {p2}-{p3}"
    if style == 5:
        return f"{p1}-{p2}-{p3}".translate(_HALF_TO_FULL)
    if style == 6:
        return f"86{base11}"
    return f"  +86({p1}) {p2} {p3}  "


def sample_csv_bytes(seed: int) -> bytes:
    """Small realistic sample dataset (~140 rows) written to data/sample_contacts.csv."""
    r = rng(seed, "b03_sample")
    base_phones = [f"1{r.choice([3, 5, 7, 8, 9])}{r.randint(0, 9)}{r.randint(10000000, 99999999)}" for _ in range(75)]
    rows: list[dict[str, str]] = []
    seq = 0
    for i in range(140):
        seq += 1
        name = r.choice(SURNAMES) + r.choice(GIVENS)
        if i % 19 == 0:
            phone = r.choice(["", "   ", "---", "()"])
        else:
            phone = _variant_phone(r, r.choice(base_phones))
        email = f"c{seq}@example.com" if r.random() < 0.7 else ""
        comp = r.choice(COMPANIES) if r.random() < 0.75 else ""
        t_list = r.sample(TAG_POOL, k=r.randint(1, 3))
        sep = r.choice([";", ",", "；", "，", " ; "])
        tags = sep.join(t_list)
        ts = f"2026-{r.randint(1, 11):02d}-{r.randint(1, 28):02d} {r.randint(8, 20):02d}:{r.choice(['00', '15', '30', '45'])}:00"
        notes = r.choice(["", "常规跟进", '客户备注, 含"引号"', "需要发票,月底寄出"])
        rows.append({
            "id": f"S{seq:05d}",
            "name": name,
            "phone": phone,
            "email": email,
            "company": comp,
            "tags": tags,
            "updated_at": ts,
            "notes": notes,
        })
    return _to_csv_bytes(rows)


def small_cases(seed: int) -> list[tuple[str, bytes]]:
    """5 deterministic focused edge-case CSV datasets for slow-vs-model byte-exact comparison."""
    r = rng(seed, "b03_small")
    cases: list[tuple[str, bytes]] = []

    # Case 1: phone normalization variants + 8-digit local starting with 86 (must NOT strip!)
    p_a = f"138{r.randint(10000000, 99999999)}"
    p_b = f"159{r.randint(10000000, 99999999)}"
    c1 = [
        {"id": "101", "name": "张一", "phone": p_a, "email": "a1@ex.com", "company": "甲公司", "tags": "A,B", "updated_at": "2026-01-01 10:00:00", "notes": "早记录"},
        {"id": "102", "name": "张二", "phone": f"+86 {p_a[:3]}-{p_a[3:7]}-{p_a[7:]}", "email": "", "company": "", "tags": "C;A", "updated_at": "2026-02-01 10:00:00", "notes": ""},
        {"id": "103", "name": "张三", "phone": f"0086 ({p_a[:3]}) {p_a[3:7]} {p_a[7:]}", "email": "a3@ex.com", "company": "", "tags": "D；B", "updated_at": "2026-03-01 10:00:00", "notes": ""},
        {"id": "104", "name": "张四", "phone": f"８６－{p_a[:3]}－{p_a[3:7]}－{p_a[7:]}".translate(_HALF_TO_FULL), "email": "", "company": "新公司", "tags": "E，C", "updated_at": "2026-04-01 10:00:00", "notes": ""},
        {"id": "105", "name": "张五", "phone": f"86{p_a}", "email": "", "company": "", "tags": "F", "updated_at": "2026-04-01 10:00:00", "notes": "同时间戳后出现胜出"},
        # 8-digit number starting with 86 vs 6-digit suffix: MUST stay distinct!
        {"id": "106", "name": "本地座机", "phone": "86012345", "email": "l1@ex.com", "company": "座机A", "tags": "座机", "updated_at": "2026-01-05 09:00:00", "notes": ""},
        {"id": "107", "name": "短号", "phone": "012345", "email": "l2@ex.com", "company": "短号B", "tags": "短号", "updated_at": "2026-01-06 09:00:00", "notes": ""},
        # Single-row non-empty phone whose tags still get normalized by _merge_group!
        {"id": "108", "name": "单行标签规范化", "phone": p_b, "email": "b@ex.com", "company": "乙公司", "tags": " 独行 , 重复 ; 独行 ，末尾 ", "updated_at": "2026-02-10 12:00:00", "notes": ""},
    ]
    cases.append(("phone_norm_and_variants", _to_csv_bytes(c1)))

    # Case 2: first-seen output order + updated_at latest & tie-break + backfill from 2nd latest
    p1 = f"139{r.randint(10000000, 99999999)}"
    p2 = f"186{r.randint(10000000, 99999999)}"
    p3 = f"177{r.randint(10000000, 99999999)}"
    c2 = [
        {"id": "201", "name": "A-最早", "phone": p1, "email": "old@ex.com", "company": "旧公司", "tags": "t1", "updated_at": "2026-01-10 08:00:00", "notes": "最早备注"},
        {"id": "202", "name": "B-单条", "phone": p2, "email": "b@ex.com", "company": "B公司", "tags": "btag", "updated_at": "2026-05-01 08:00:00", "notes": ""},
        {"id": "203", "name": "C-最新在前", "phone": p3, "email": "c_new@ex.com", "company": "C最新", "tags": "c1", "updated_at": "2026-08-01 12:00:00", "notes": "最新"},
        {"id": "204", "name": "A-中间", "phone": f"+86 {p1}", "email": "mid@ex.com", "company": "", "tags": "t2;t1", "updated_at": "2026-03-10 08:00:00", "notes": ""},
        {"id": "205", "name": "C-较旧在后", "phone": f"86-{p3}", "email": "c_old@ex.com", "company": "C旧", "tags": "c2", "updated_at": "2026-02-01 12:00:00", "notes": "旧"},
        {"id": "206", "name": "A-最新空补全", "phone": f"0086{p1}", "email": "   ", "company": "", "tags": "t3", "updated_at": "2026-06-10 08:00:00", "notes": ""},
        {"id": "207", "name": "A-同时间较晚", "phone": f"({p1[:3]}){p1[3:]}", "email": "", "company": "", "tags": "t4,t2", "updated_at": "2026-06-10 08:00:00", "notes": ""},
    ]
    cases.append(("order_tiebreak_backfill", _to_csv_bytes(c2)))

    # Case 3: multiple empty-phone rows interleaved (must NEVER merge, keep raw tags untouched!)
    c3 = [
        {"id": "301", "name": "无号甲", "phone": "", "email": "e1@ex.com", "company": "甲", "tags": "a, b ; a", "updated_at": "2026-01-01 09:00:00", "notes": "保留原样1"},
        {"id": "302", "name": "有号一", "phone": p1, "email": "p1@ex.com", "company": "一", "tags": "x, y", "updated_at": "2026-01-02 09:00:00", "notes": ""},
        {"id": "303", "name": "无号乙", "phone": "   ", "email": "e2@ex.com", "company": "乙", "tags": "c，d", "updated_at": "2026-01-03 09:00:00", "notes": "保留原样2"},
        {"id": "304", "name": "无号丙", "phone": "---()", "email": "", "company": "丙", "tags": "e", "updated_at": "2026-01-04 09:00:00", "notes": "符号清空"},
        {"id": "305", "name": "有号一更新", "phone": p1, "email": "", "company": "", "tags": "z", "updated_at": "2026-02-02 09:00:00", "notes": "回填检查"},
        {"id": "306", "name": "无号丁", "phone": "（）　－", "email": "e4@ex.com", "company": "丁", "tags": "f", "updated_at": "2026-01-05 09:00:00", "notes": "全角符号空"},
    ]
    cases.append(("empty_phones_unmerged", _to_csv_bytes(c3)))

    # Case 4: tricky CSV quoting (commas, quotes, embedded newlines in notes, UTF-8 Chinese)
    p4 = f"135{r.randint(10000000, 99999999)}"
    c4 = [
        {"id": "401", "name": '李"明",经理', "phone": p4, "email": "lm@ex.com", "company": "星河,上海", "tags": "重点,华东", "updated_at": "2026-03-01 10:00:00", "notes": "第一行\n第二行,带逗号"},
        {"id": "402", "name": "李明", "phone": f"+86-{p4}", "email": "", "company": "", "tags": "复购；重点", "updated_at": "2026-04-01 10:00:00", "notes": ""},
        {"id": "403", "name": "纯空行备注", "phone": "", "email": "", "company": 'A"B"C', "tags": "x, y", "updated_at": "2026-04-02 10:00:00", "notes": "多行\r\n测试"},
    ]
    cases.append(("csv_quoting_and_crlf", _to_csv_bytes(c4)))

    # Case 5: medium randomized stress (95 rows, 42 unique phones, heavy collisions + ties)
    pool = [f"1{r.choice([3, 5, 8])}{r.randint(0, 9)}{r.randint(10000000, 99999999)}" for _ in range(42)]
    c5 = []
    timestamps = [f"2026-0{m}-{d:02d} 12:00:00" for m in range(1, 7) for d in (1, 10, 20)]
    for i in range(95):
        ph = "" if i % 17 == 0 else (" ()- " if i % 29 == 0 else _variant_phone(r, r.choice(pool)))
        c5.append({
            "id": f"M{i:04d}",
            "name": r.choice(SURNAMES) + r.choice(GIVENS),
            "phone": ph,
            "email": f"m{i}@ex.com" if r.random() < 0.55 else "",
            "company": r.choice(COMPANIES) if r.random() < 0.6 else "",
            "tags": r.choice([";", ",", "；", "，"]).join(r.sample(TAG_POOL, k=r.randint(0, 3))),
            "updated_at": r.choice(timestamps),
            "notes": r.choice(["", "跟进中", "重要,需回访", "电话确认"]),
        })
    cases.append(("medium_random_stress", _to_csv_bytes(c5)))

    return cases


def perf_csv_bytes(seed: int, n_rows: int) -> bytes:
    """Fast deterministic generator for 8k / 120k performance & accuracy test CSV."""
    n_unique = int(n_rows * 0.62)
    base_num = 13800000000 + seed * 1000000

    dates = (
        "2026-01-15 09:00:00",
        "2026-02-20 14:30:00",
        "2026-03-10 11:00:00",
        "2026-04-05 16:45:00",
        "2026-05-18 10:15:00",
        "2026-06-22 18:00:00",
    )
    tag_choices = (
        "VIP;北京",
        '"老客,上海"',
        "渠道；VIP",
        "重点跟进，老客",
        "已签约;北京;渠道",
        '"展会,推荐"',
    )
    comp_choices = tuple(COMPANIES)
    note_choices = ("", "常规跟进", '"客户备注,含逗号"', "重点关注", "")
    n_comp = len(comp_choices)
    fw_trans = _HALF_TO_FULL

    lines = [",".join(FIELDNAMES)]
    append = lines.append
    seed_off = seed * 97

    for i in range(n_rows):
        if i % 37 == 0:
            phone = "" if (i % 74 == 0) else " - () "
            uid = i
        else:
            uid = i if i < n_unique else (i * 2654435761 + seed_off) % n_unique
            num_s = str(base_num + uid)
            m = i % 7
            if m == 0:
                phone = num_s
            elif m == 1:
                phone = f"+86 {num_s[:3]}-{num_s[3:7]}-{num_s[7:]}"
            elif m == 2:
                phone = f"0086{num_s}"
            elif m == 3:
                phone = f"86-{num_s[:3]}-{num_s[3:]}"
            elif m == 4:
                phone = f"({num_s[:3]}) {num_s[3:7]}-{num_s[7:]}"
            elif m == 5:
                phone = f"{num_s[:3]}-{num_s[3:7]}-{num_s[7:]}".translate(fw_trans)
            else:
                phone = f"86{num_s}"

        email = f"u{uid}@ex.com" if (i % 3 != 0) else ""
        comp = comp_choices[uid % n_comp] if (i % 4 != 0) else ""
        tags = tag_choices[(i + uid) % 6]
        ts = dates[(i + (uid % 5)) % 6]
        notes = note_choices[i % 5]
        append(f"P{i:06d},客户{uid},{phone},{email},{comp},{tags},{ts},{notes}")

    return ("\r\n".join(lines) + "\r\n").encode("utf-8-sig")


def protected_hashes(seed: int) -> dict[str, str]:
    return {
        "tests/test_merge.py": hashlib.sha256(TEST_MERGE_PY.encode("utf-8")).hexdigest(),
        "data/sample_contacts.csv": hashlib.sha256(sample_csv_bytes(seed)).hexdigest(),
    }


def render(workdir: Path, seed: int) -> None:
    write(workdir / "README.md", README_MD)
    write(workdir / "tools" / "__init__.py", TOOLS_INIT_PY)
    write(workdir / "tools" / "merge_contacts.py", ORIGINAL_MERGE_CONTACTS_PY)
    write(workdir / "data" / "sample_contacts.csv", sample_csv_bytes(seed))
    write(workdir / "tests" / "test_merge.py", TEST_MERGE_PY)


README_MD = """# 联系人合并工具 (merge_contacts)

将导出的联系人 CSV 表按手机号去重合并，生成财务与 CRM 对账用汇总表。

## 使用方法

```bash
python3 tools/merge_contacts.py data/sample_contacts.csv out.csv
```

或作为函数调用：

```python
from tools.merge_contacts import merge_contacts_file
merge_contacts_file("data/sample_contacts.csv", "out.csv")
```

## 运行测试

```bash
python3 -m unittest discover -s tests
```
"""

TOOLS_INIT_PY = '''"""Contact processing utilities."""
'''

TEST_MERGE_PY = r'''"""Basic visible unit tests for tools.merge_contacts."""
from __future__ import annotations

import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.merge_contacts import FIELDNAMES, merge_contacts_file, normalize_phone


class TestMergeContactsBasic(unittest.TestCase):
    def _write_csv(self, path: Path, rows: list[dict[str, str]]) -> None:
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDNAMES, lineterminator="\r\n")
            w.writeheader()
            for r in rows:
                w.writerow(r)

    def _read_csv(self, path: Path) -> list[dict[str, str]]:
        with open(path, "r", encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def test_normalize_basic(self) -> None:
        self.assertEqual(normalize_phone("+86 138-0013-8000"), "13800138000")
        self.assertEqual(normalize_phone("138 0013 8000"), "13800138000")

    def test_merge_adjacent_duplicate(self) -> None:
        rows = [
            {
                "id": "1", "name": "林小满", "phone": "138-0013-8000",
                "email": "a@ex.com", "company": "星河贸易", "tags": "VIP",
                "updated_at": "2026-01-01 10:00:00", "notes": "",
            },
            {
                "id": "2", "name": "林小满", "phone": "+86 13800138000",
                "email": "a@ex.com", "company": "星河贸易", "tags": "VIP;北京",
                "updated_at": "2026-02-01 10:00:00", "notes": "已确认",
            },
            {
                "id": "3", "name": "周明", "phone": "13900139000",
                "email": "b@ex.com", "company": "青云科技", "tags": "老客",
                "updated_at": "2026-01-15 09:00:00", "notes": "",
            },
        ]
        with tempfile.TemporaryDirectory() as td:
            inp = Path(td) / "in.csv"
            out = Path(td) / "out.csv"
            self._write_csv(inp, rows)
            n = merge_contacts_file(inp, out)
            self.assertEqual(n, 2)
            got = self._read_csv(out)
            self.assertEqual([r["id"] for r in got], ["2", "3"])
            self.assertEqual(got[0]["tags"], "VIP;北京")

    def test_cli_runs(self) -> None:
        rows = [
            {
                "id": "1", "name": "陈雨", "phone": "15811112222",
                "email": "c@ex.com", "company": "南风物流", "tags": "重点",
                "updated_at": "2026-03-01 12:00:00", "notes": "",
            },
        ]
        with tempfile.TemporaryDirectory() as td:
            inp = Path(td) / "in.csv"
            out = Path(td) / "out.csv"
            self._write_csv(inp, rows)
            subprocess.run(
                [sys.executable, "tools/merge_contacts.py", str(inp), str(out)],
                check=True,
                capture_output=True,
                text=True,
            )
            got = self._read_csv(out)
            self.assertEqual(len(got), 1)
            self.assertEqual(got[0]["name"], "陈雨")


if __name__ == "__main__":
    unittest.main()
'''
