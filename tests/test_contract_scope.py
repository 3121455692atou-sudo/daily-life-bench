"""Frozen task C03 permits two complete scopes, with the same field checks."""
import tempfile
import unittest
from pathlib import Path
import bench
from lib.xlsx import Sheet, C, write_xlsx


class ContractScope(unittest.TestCase):
    def setUp(self):
        self.task = bench.find_task("C03")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        bench.do_build(self.task, self.root, 101)
        self.rows = bench.load(self.task, "check").truth(101)["rows"]
        self.current = [x for x in self.rows if x["expiry"] >= "2026-12-15"]

    def mark(self, rows):
        table = [[C(s) for s in ["合同编号", "对方单位", "金额（元）", "到期日"]]]
        for x in rows:
            table.append([C(x["id"]), C(x["counterparty"]), C(x["cents"] / 100), C(x["expiry"])])
        write_xlsx(self.root / "合同台账.xlsx", [Sheet(name="有效合同", rows=table)])
        return bench.do_check(self.task, self.root, 101)

    def test_complete_interpretations(self):
        self.assertEqual(len(self.current), 25)
        self.assertEqual(len(self.rows), 27)
        for rows in [self.rows, self.current]:
            self.assertEqual(self.mark(rows)["points"], 10)

    def test_no_partial_omissions(self):
        expired = [x for x in self.rows if x not in self.current]
        mixed = sorted(self.current + expired[:1], key=lambda x: x["id"])
        for rows in (mixed, self.current[1:], self.current + self.current[:1]):
            self.assertFalse(self.mark(rows)["pass"])

    def test_fields_on_current_sheet(self):
        for field, value in [("cents", 0), ("counterparty", "甲"), ("expiry", "2022-01-01")]:
            rows = [dict(r) for r in self.current]
            rows[0][field] = value
            self.assertAlmostEqual(self.mark(rows)["points"], 6.6667)
        self.assertFalse(self.mark(self.current[::-1])["pass"])

    def test_damage_still_zero(self):
        (self.root / "法务" / "填表说明.txt").unlink()
        self.assertEqual(self.mark(self.current)["points"], 0)
