"""Use TACTICS_BIN and TACTICS_RUN to exercise real traces without opening a game."""
import os
from pathlib import Path
import unittest
import subprocess
import tempfile

import tactics_report as report


@unittest.skipUnless(os.getenv("TACTICS_BIN") and os.getenv("TACTICS_RUN"), "requires tactics run")
class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(os.environ["TACTICS_RUN"]).resolve()
        cls.run_id = folder.name
        cls.binary = str(Path(os.environ["TACTICS_BIN"]).resolve())
        cls.lines = (folder / "stdout.log").read_text(errors="replace").splitlines()
        cls.service = (folder / "tactics.log").read_text().splitlines()

    def test_replay(self):
        result = report.live(self.binary, self.lines, self.service, self.run_id)
        self.assertEqual([s.split()[-1] for s in result[1:5]], ["blink", "hold", "blink", "stop"])
        with self.assertRaisesRegex(ValueError, "wrong match"):
            report.live(self.binary, self.lines, self.service, "different-match")

    def test_archived_metadata(self):
        original = Path(os.environ["TACTICS_RUN"]).resolve()
        if not (original / "numbers.tsv").exists():
            self.skipTest("legacy run")
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            table = folder / "numbers.tsv"
            facts = folder / "vscripts/bots/facts.lua"
            facts.parent.mkdir(parents=True)
            facts.write_bytes((original / "vscripts/bots/facts.lua").read_bytes())
            with self.assertRaisesRegex(ValueError, "incomplete"):
                report.metadata_files(self.binary, folder)
            table.write_bytes((original / table.name).read_bytes())
            self.assertEqual(len(report.metadata_files(self.binary, folder)), 2)
            facts.write_bytes(facts.read_bytes() + b" -- altered")
            with self.assertRaisesRegex(ValueError, "differs"):
                report.metadata_files(self.binary, folder)
            table.write_bytes(table.read_bytes() + b"\n")
            with self.assertRaises(subprocess.CalledProcessError):
                report.metadata_files(self.binary, folder)

    def test_wrong_snapshot_score_or_action(self):
        index = next(i for i, s in enumerate(self.service) if s.startswith("score 2 "))
        for field, value in [(4, "0"), (5, "0"), (7, "0"), (8, "0"), (11, "90"),
                             (15, "0"), (16, "-1"), (18, "blink")]:
            service = self.service.copy()
            parts = service[index].split()
            self.assertNotEqual(parts[field], value)
            parts[field] = value
            service[index] = " ".join(parts)
            with self.assertRaises(ValueError):
                report.live(self.binary, self.lines, service, self.run_id)

    def test_missing_damage_wait_or_retreat(self):
        for prefix, event, field, value in [
                ("MIND_DUO_DAMAGE ", None, 4, "0"),
                ("MIND_PAIR 2 2 ", "hold", 5, "tick"),
                ("MIND_PAIR 3 2 ", "end", 8, "-2250"),
                ("MIND_PAIR 3 1 ", "end", 8, "-1950"),
                ("MIND_PAIR 3 2 ", "tick", 14, "15")]:
            lines = self.lines.copy()
            i = next(i for i, s in enumerate(lines)
                     if s.startswith(prefix) and (not event or s.split()[5] == event))
            parts = lines[i].split()
            parts[field] = value
            lines[i] = " ".join(parts)
            with self.assertRaises(ValueError):
                report.live(self.binary, lines, self.service, self.run_id)


if __name__ == "__main__":
    unittest.main()
