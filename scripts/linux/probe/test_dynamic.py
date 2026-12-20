"""Negative controls on an actual --dynamic trace. Never edit the match directory."""
import os
from pathlib import Path
import unittest

import dynamic_report as report


@unittest.skipUnless(os.getenv("DYNAMIC_RUN") and os.getenv("TACTICS_BIN"), "needs a dynamic run and scorer")
class DynamicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(os.environ["DYNAMIC_RUN"])
        cls.binary = str(Path(os.environ["TACTICS_BIN"]).resolve())
        cls.lines = (cls.folder / "stdout.log").read_text(errors="replace").splitlines()

    def check(self, lines):
        return report.check(self.binary, self.folder / "numbers.tsv", lines)

    def test_baseline(self):
        self.assertEqual(len(report.report(self.binary, self.folder)), 13)

    def test_missing_or_duplicate(self):
        for prefix in ("MIND_DYN_BOT 3 1 ", "MIND_DYN_REPLY 5 2 ", "MIND_DYN_CD 6 1 ", "MIND_DYN_REMAIN 7 1 ",
                       "MIND_DYN_DAMAGE 2 ", "MIND_DYN_LOCK 1 ", "MIND_DYNAMIC_END "):
            index = next(i for i, line in enumerate(self.lines) if line.startswith(prefix))
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                self.check(self.lines[:index] + self.lines[index+1:])
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                self.check(self.lines[:index+1] + self.lines[index:])

    def test_wrong_effect_or_timing(self):
        for prefix, field, wrong in [
            ("MIND_DYN_BOT 3 2 ", 5, "455"),   # talent counted twice
            ("MIND_DYN_BOT 7 1 ", 8, "5.6"),   # cooldown reduction counted twice
            ("MIND_DYN_BOT 5 1 ", 9, "0"),     # missing lens
            ("MIND_DYN_REPLY 5 1 ", 7, "1150"),
            ("MIND_DYN_REPLY 5 1 ", 3, "55"),
            ("MIND_TALENT_READ ", 3, "70"),
            ("MIND_DYN_DAMAGE 3 ", 3, "300"),
            ("MIND_DYN_CD 10 1 ", 5, "0"),     # outside effective cast range
            ("MIND_DYN_REMAIN 7 1 ", 4, "7"),
            ("MIND_DYN_REMAIN 6 1 ", 3, "0"),
            ("MIND_DYN_LOCK 3 ", 2, "NaN"),
        ]:
            lines = self.lines.copy()
            i = next(k for k, line in enumerate(lines) if line.startswith(prefix))
            parts = lines[i].split()
            self.assertNotEqual(parts[field], wrong)
            parts[field] = wrong
            lines[i] = " ".join(parts)
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                self.check(lines)


if __name__ == "__main__":
    unittest.main()
