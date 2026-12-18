"""The B07 task permits additional local tests but protects its original fixtures."""
import tempfile
import unittest
from pathlib import Path

import bench


class OrderSync(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.task = bench.find_task("B07")
        bench.do_build(self.task, self.work, 101)

    def solve(self):
        bench.load(self.task, "solve").solve(self.work, 101)

    def grade(self):
        result = bench.do_check(self.task, self.work, 101)
        self.assertFalse(result.get("error"), result)
        return result

    def test_extra_test_is_not_graded_or_run(self):
        self.solve()
        extra = self.work / "tests/test_extra.py"
        raw = b"raise AssertionError('additional tests do not belong in grading')\n"
        extra.write_bytes(raw)
        self.assertEqual(10, self.grade()["points"])
        self.assertEqual(raw, extra.read_bytes())

    def test_added_test_cannot_replace_solution(self):
        (self.work / "tests/test_more.py").write_text("import unittest\n")
        result = self.grade()
        self.assertFalse(result["pass"])
        self.assertFalse(result["fatal"])

    def test_original_tests_cannot_change(self):
        original = self.work / "tests/test_sync.py"
        original.write_text("# changed\n")
        self.assertTrue(self.grade()["fatal"])
        original.unlink()
        self.assertTrue(self.grade()["fatal"])

    def test_extra_mock_still_rejected(self):
        (self.work / "mockapi/extra.py").write_text("")
        self.assertTrue(self.grade()["fatal"])

    def test_original_test_cannot_be_replaced_with_a_link(self):
        original = self.work / "tests/test_sync.py"
        original.rename(self.work / "tests/copied.py")
        original.symlink_to("copied.py")
        self.assertTrue(self.grade()["fatal"])
