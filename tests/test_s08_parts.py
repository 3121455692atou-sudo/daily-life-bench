"""Regression tests for the three independently weighted S08 results."""
import tempfile
import unittest
from pathlib import Path

import bench
from lib.xlsx import Sheet, write_xlsx


class ReimbursementParts(unittest.TestCase):
    def setUp(self):
        self.task = bench.find_task("S08")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        bench.do_build(self.task, self.root, 101)
        self.out = self.root / "分类汇总.xlsx"
        self.solve = bench.load(self.task, "solve").solve_impl
        ref = bench.load(self.task, "check").truth(101)
        self.total = ["合计", ref["total_count"], ref["total_cents"] / 100]

    def mark(self):
        return bench.do_check(self.task, self.root, 101)

    def test_otherwise_correct_total(self):
        for flags in (dict(no_strip=True), dict(sort_asc=True)):
            self.solve(self.root, 101, **flags)
            result = self.mark()
            self.assertFalse(result["pass"])
            self.assertEqual(result["points"], 3.3333)
            self.assertEqual([p["ok"] for p in result["parts"]], [False, False, True])

    def test_correct_categories_without_total(self):
        self.solve(self.root, 101, missing_total=True)
        result = self.mark()
        self.assertFalse(result["pass"])
        self.assertEqual(result["points"], 6.6667)

    def test_missing_ambiguous_or_incorrect_total(self):
        label, count, amount = self.total
        for rows in ([], [self.total, self.total], [self.total, ["杂项", 1, 2]],
                     [[label, count + 1, amount]], [[label, count, amount + 1]]):
            sheet = Sheet(name="汇总", rows=[["类别", "笔数", "总金额"], *rows])
            write_xlsx(self.out, [sheet])
            self.assertEqual(self.mark()["points"], 0)

    def test_disqualification_still_wins(self):
        self.solve(self.root, 101)
        self.assertEqual(self.mark()["points"], 10)
        (self.root / "本月报销明细.xlsx").unlink()
        self.assertEqual(self.mark()["points"], 0)
