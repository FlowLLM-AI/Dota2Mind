"""Exercise the matched report against a completed triplet without modifying logs."""
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import compare


@unittest.skipUnless(os.getenv("COMPARE_RUNS") and os.getenv("TACTICS_BIN"), "needs 3 comparison runs")
class ComparisonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binary = str(Path(os.environ["TACTICS_BIN"]).resolve())
        cls.folders = [Path(p) for p in os.environ["COMPARE_RUNS"].split(os.pathsep)]
        cls.now = next(p for p in cls.folders if (p/"arm").read_text().strip() == "now")

    def test_unmatched_or_missing_arm(self):
        data = [compare.read(self.binary, p) for p in self.folders]
        with patch.object(compare, "read", return_value=data[0]):
            with self.assertRaisesRegex(ValueError, "each arm"):
                compare.compare(self.binary, self.folders)
        arm, identity, results = data[1]
        data[1] = arm, (identity[0], identity[1][:-1]), results
        with patch.object(compare, "read", side_effect=data):
            with self.assertRaisesRegex(ValueError, "unmatched"):
                compare.compare(self.binary, self.folders)

    def test_corrupt_evidence(self):
        read = Path.read_text
        for file, prefix, field, value in [
                ("tactics.log", "score 1 ", 18, "stop"),
                ("tactics.log", "decision 1 2 ", 5, "hold"),
                ("stdout.log", "MIND_TRY 1 ", 2, "3.9"),
                ("stdout.log", "MIND_AWAY 1 ", 2, "3.2"),
                ("stdout.log", "MIND_CLOSE 1 ", 3, "0"),
                ("stdout.log", "MIND_HURT 1 ", 6, "-1"),
                ("stdout.log", "MIND_BASE 1 ", 4, "0"),
                ("stdout.log", "MIND_LOCK 1 ", 3, "0")]:
            def tamper(path, *args, **kwargs):
                raw = read(path, *args, **kwargs)
                if path.name != file:
                    return raw
                lines = raw.splitlines()
                index = next(i for i, line in enumerate(lines) if line.startswith(prefix))
                parts = lines[index].split()
                self.assertNotEqual(parts[field], value)
                parts[field] = value
                lines[index] = " ".join(parts)
                return "\n".join(lines)
            with self.subTest(prefix=prefix), patch.object(Path, "read_text", tamper):
                with self.assertRaises(ValueError):
                    compare.read(self.binary, self.now)


if __name__ == "__main__":
    unittest.main()
