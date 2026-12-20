"""Historical Axe decisions, risk and parallel replay must agree."""

from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from probe import axe_parity


class ReplayTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.match = Path(scratch.name) / "test"
        self.match.mkdir()
        self.log = self.match / "stdout.log"
        self.log.write_bytes(
            b"AXE_IN 0.1 test 1 1 90 0 1 0 0 0 0 0 0 0 1 0\n"
            b"AXE_DEAD 1 1\n"
            b"AXE_IN 0.2 test 2 2 50 2 0 0 0 0 0 0 0 0 1 0 4 500 1000 40 200 150 90 0 1 0 0 0 0 0 0 0\n"
        )
        self.old = b"test 1 1 farm\ntest 2 2 back 1 4103 2051 71250\n"
        self.new = self.old.replace(b"71250", b"28300")
        self.replay = b"test 1 1 farm\ntest 2 2 back\n"

    def compare(self):
        with patch("probe.axe_parity.subprocess.run") as run:
            run.side_effect = [
                CompletedProcess([], 0, data)
                for data in (self.old, self.new, self.replay)
            ]
            report = axe_parity.compare("old", "new", self.match)
            self.assertEqual(
                [call.args[0] for call in run.call_args_list],
                [
                    ["old", "test", "--scores", "1"],
                    ["new", "test", "--scores", "auto"],
                    ["new", "test", "--replay", "auto"],
                ],
            )
            return report

    def test_legacy_and_guard_allow_timing_differences(self):
        report = self.compare()
        self.assertEqual(report["observations"], 2)
        self.assertEqual(report["grid_searches"], 1)
        self.assertEqual(report["actions"], {"farm": 1, "back": 1})

    def test_missing_action_changed_risk_and_wrong_life_fail(self):
        for source, replacement in [
            (b"test 1 1 farm\n", b""),
            (b"4103", b"4104"),
            (b"back", b"call"),
            (b"test 2 2", b"test 1 2"),
            (b"28300", b""),
            (b"1 4103", b"0 4103"),
        ]:
            with self.subTest(source=source), self.assertRaises(ValueError):
                self.new = self.old.replace(b"71250", b"28300").replace(
                    source, replacement
                )
                self.compare()

    def test_misordered_parallel_result_fails(self):
        self.replay = b"test 2 2 back\ntest 1 1 farm\n"
        with self.assertRaisesRegex(ValueError, "replay order"):
            self.compare()

    def test_empty_and_truncated_logs_fail(self):
        for data in [b"", b"AXE_IN 1\n", b"AXE_IN 1 test 1 1"]:
            self.log.write_bytes(data)
            with self.assertRaises(ValueError):
                self.compare()
