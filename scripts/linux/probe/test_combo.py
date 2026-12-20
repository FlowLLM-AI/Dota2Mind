"""Replay trusted game logs with a separately compiled binary and mutate individual witnesses."""

import os
from pathlib import Path
import unittest

import combo_report as report


@unittest.skipUnless(os.getenv("COMBO_RUN") and os.getenv("TACTICS_BIN"), "requires a combo trace")
class ComboTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(os.environ["COMBO_RUN"])
        cls.binary = str(Path(os.environ["TACTICS_BIN"]).resolve())
        cls.mode = (cls.folder / "combo-case").read_text().strip()
        cls.lines = (cls.folder / "stdout.log").read_text(errors="replace").splitlines()

    def check(self, lines):
        return report.check(self.binary, self.folder / "numbers.tsv", lines, self.mode)

    def test_schedule_and_outcome(self):
        result = report.report(self.binary, self.folder)
        self.assertEqual(result["alive"], self.mode == "blade-first")
        self.assertEqual(result["impacts"][-1]["hp_after"], int(result["alive"]))
        with self.assertRaises(ValueError):
            report.check(
                self.binary,
                self.folder / "numbers.tsv",
                self.lines,
                report.MODES[(report.MODES.index(self.mode) + 1) % 3],
            )

    def test_missing_extra_or_misplaced_records(self):
        for i, line in enumerate(self.lines):
            if line.startswith("MIND_"):
                with self.subTest(line=line), self.assertRaises(ValueError):
                    self.check(self.lines[:i] + self.lines[i + 1 :])
                with self.subTest(line=line), self.assertRaises(ValueError):
                    self.check(self.lines[: i + 1] + self.lines[i:])
        with self.assertRaises(ValueError):
            self.check([report.REJECTION] + self.lines)

    def test_bad_evidence(self):
        for prefix, index, value in [
            ("MIND_SETUP", 3, "41.05"),
            ("MIND_OBS", 2, "349"),
            ("MIND_FORECAST", 1, "11.7"),
            ("MIND_FORECAST", 2, "0.150"),
            ("MIND_FORECAST", 4, "270"),
            ("MIND_CAST", 5, "41.05"),
            ("MIND_IMPACT", 2, "wrong_spell"),
            ("MIND_IMPACT", 3, "50"),
            ("MIND_IMPACT", 4, "7"),
            ("MIND_IMPACT", 6, "0"),
            ("MIND_IMPACT", 7, "700"),
            ("MIND_IMPACT", 8, "2"),
            ("MIND_FINAL", 2, "2"),
            ("MIND_FINAL", 4, "0"),
            ("MIND_FINAL", 5, "nan"),
        ]:
            lines = self.lines.copy()
            i = max(i for i, line in enumerate(lines) if line.startswith(prefix + " "))
            parts = lines[i].split()
            self.assertNotEqual(parts[index], value)
            parts[index] = value
            lines[i] = " ".join(parts)
            with self.subTest(prefix=prefix, index=index), self.assertRaises(ValueError):
                self.check(lines)


if __name__ == "__main__":
    unittest.main()
