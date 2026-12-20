"""Mutate copies of real damage traces. Never execute binaries from a replay folder."""

import os
from pathlib import Path
import unittest

import damage_report as report


@unittest.skipUnless(os.getenv("DAMAGE_RUN") and os.getenv("TACTICS_BIN"), "needs a live damage trace")
class DamageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(os.environ["DAMAGE_RUN"])
        cls.binary = str(Path(os.environ["TACTICS_BIN"]).resolve())
        cls.lines = (cls.folder / "stdout.log").read_text(errors="replace").splitlines()
        cls.grave = (cls.folder / "grave").read_text().strip() == "true"

    def check(self, lines):
        return report.check(self.binary, self.folder / "numbers.tsv", lines, self.grave)

    def test_original_and_wrong_protection(self):
        self.assertGreaterEqual(len(self.check(self.lines)), 10)
        with self.assertRaises(ValueError):
            report.check(self.binary, self.folder / "numbers.tsv", self.lines, not self.grave)

    def test_missing_duplicate_or_early_error(self):
        for prefix in (
            "MIND_DMG 2 ",
            "MIND_HIT 1 ",
            "MIND_PRED 3 ",
            "MIND_DAMAGE_EVENT 10 ",
            "MIND_DAMAGE_END ",
        ):
            i = next(i for i, line in enumerate(self.lines) if line.startswith(prefix))
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                self.check(self.lines[:i] + self.lines[i + 1 :])
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                self.check(self.lines[: i + 1] + self.lines[i:])
        with self.assertRaises(ValueError):
            self.check(
                ["Client (account 0) tried to execute invalid order (20). Unit is dead."] + self.lines
            )

    def test_evidence_mismatch(self):
        for prefix, field, wrong in [
            ("MIND_PRED 1 ", 2, "4.5"),  # estimate after the effect
            ("MIND_PRED 2 ", 5, "0"),  # stale estimate
            ("MIND_HIT 3 ", 6, "1.0"),  # incorrect damage
            ("MIND_HIT 4 ", 7, "0"),  # incorrect health
            ("MIND_DMG 5 ", 11, "0"),  # missed Kaya
            ("MIND_REGEN 9 ", 2, "2.8"),
            ("MIND_REGEN 10 ", 3, "200"),  # cap below the intended starting HP
            ("MIND_HIT 6 ", 6, "NaN"),
            ("MIND_DAMAGE_EVENT 7 ", 4, "300"),
            ("MIND_RESULT 8 ", 5, "0"),
            ("MIND_DAMAGE_EVENT 9 ", 3, "bane_brain_sap"),
            ("MIND_RESULT 10 ", 3, "1"),
        ]:
            lines = self.lines.copy()
            i = next(i for i, line in enumerate(lines) if line.startswith(prefix))
            parts = lines[i].split()
            self.assertNotEqual(parts[field], wrong)
            parts[field] = wrong
            lines[i] = " ".join(parts)
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                self.check(lines)


if __name__ == "__main__":
    unittest.main()
