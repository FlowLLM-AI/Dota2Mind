"""Offline verification using the pre-existing calibration runs and a new matched pair."""
import os
from pathlib import Path
import re
import unittest
from unittest.mock import patch

import compare
import motion

BINARY = os.getenv("TACTICS_BIN")


class MotionTests(unittest.TestCase):
    @unittest.skipUnless(BINARY and os.getenv("CALIBRATION_RUNS"), "requires four previous now runs")
    def test_frozen_samples(self):
        samples = []
        for name in os.environ["CALIBRATION_RUNS"].split(os.pathsep):
            folder = Path(name)
            arm, _, outcomes = compare.read(BINARY, folder)
            self.assertEqual(arm, "now")
            lines = (folder/"stdout.log").read_text(errors="replace").splitlines()
            for i in (1, 2, 5):
                t0 = (2+25*(i-1))*1000
                cd = compare.CASES[i-1][0]
                on, off = [round(float(s.split()[2])*1000) for s in lines if s.startswith(f"MIND_LOCK {i} ")]
                hit, = [round(float(s.split()[2])*1000) for s in lines
                        if s.startswith(f"MIND_HURT {i} ") and " bane_brain_sap " in s]
                samples.append((on-t0, off-on, hit-max(on, t0+cd), outcomes[i-1].taken))
        rust = Path(__file__).with_name("motion.rs").read_text()
        frozen = [tuple(map(int, m)) for m in re.findall(r"\((\d+),\s*(\d+),\s*(\d+),\s*(\d+)\)", rust)]
        self.assertEqual(samples, frozen)

    @unittest.skipUnless(BINARY and os.getenv("MOTION_RUNS"), "requires motion run pair")
    def test_pair_and_corruption(self):
        folders = [Path(s) for s in os.environ["MOTION_RUNS"].split(os.pathsep)]
        motion.compare(BINARY, folders)
        with self.assertRaisesRegex(ValueError, "unmatched"):
            motion.compare(BINARY, folders[::-1])
        read = Path.read_text
        for tag, filename, index, value in [
            ("motion 1 ", "tactics.log", 10, "99"),
            ("motion 1 ", "tactics.log", 14, "stop"),
            ("MIND_SIGHT 1 ", "stdout.log", 4, "1"),
            ("MIND_CLOSE 1 ", "stdout.log", 3, "999"),
            ("MIND_BASE 1 ", "stdout.log", 4, "500"),
        ]:
            def change(path, *args, **kwargs):
                data = read(path, *args, **kwargs)
                if path.name != filename:
                    return data
                lines = data.splitlines()
                row = next(i for i, line in enumerate(lines) if line.startswith(tag))
                fields = lines[row].split()
                self.assertNotEqual(fields[index], value)
                fields[index] = value
                lines[row] = " ".join(fields)
                return "\n".join(lines)
            with self.subTest(tag=tag), patch.object(Path, "read_text", change):
                with self.assertRaises(ValueError):
                    motion.read(BINARY, folders[1])


if __name__ == "__main__":
    unittest.main()
