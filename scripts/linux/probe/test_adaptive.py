"""Offline calibration and negative checks for the seven-case V2/V3 suite."""
import os
from pathlib import Path
import re
import unittest
from unittest.mock import patch

import motion

BINARY = os.getenv("TACTICS_BIN")


class AdaptiveTests(unittest.TestCase):
    @unittest.skipUnless(BINARY and os.getenv("EXIT_RUNS"), "needs old paired early-exit logs")
    def test_empirical_cost(self):
        observed = []
        for name in os.environ["EXIT_RUNS"].split(os.pathsep):
            folder = Path(name)
            self.assertTrue((folder / "exit-after-call").exists())
            _, _, results = motion.read(BINARY, folder)
            observed.extend(r[5] for r in results if "blink" in r[0])
        src = Path(__file__).with_name("adaptive.rs").read_text()
        frozen = src.split("const EXIT:", 1)[1].split("= [", 1)[1].split("];", 1)[0]
        self.assertEqual(len(observed), 24)
        self.assertEqual(observed, list(map(int, re.findall(r"\d+", frozen))))

    @unittest.skipUnless(BINARY and os.getenv("ADAPTIVE_RUNS"), "requires adaptive pair")
    def test_invalid_pairs_and_damage(self):
        folders = [Path(s) for s in os.environ["ADAPTIVE_RUNS"].split(os.pathsep)]
        motion.compare(BINARY, folders, motion.ADAPTIVE)
        with self.assertRaisesRegex(ValueError, "unmatched"):
            motion.compare(BINARY, folders[::-1], motion.ADAPTIVE)
        read = Path.read_text
        for tag, filename, index in [
            ("adaptive 5 ", "tactics.log", 3),
            ("adaptive 5 ", "tactics.log", 6),
            ("adaptive 5 ", "tactics.log", 7),
            ("adaptive 5 ", "tactics.log", 10),
            ("MIND_PATH 7 ", "stdout.log", 2),
            ("MIND_TURN 7 ", "stdout.log", 2),
            ("MIND_CLOSE 7 ", "stdout.log", 3),
        ]:
            def corrupt(path, *args, **kwargs):
                raw = read(path, *args, **kwargs)
                if path.name != filename:
                    return raw
                lines = raw.splitlines()
                row = next(i for i, line in enumerate(lines) if line.startswith(tag))
                parts = lines[row].split()
                parts[index] = "9999"
                lines[row] = " ".join(parts)
                return "\n".join(lines)
            with self.subTest(tag=tag, index=index), patch.object(Path, "read_text", corrupt):
                with self.assertRaises(ValueError):
                    motion.read(BINARY, folders[1], motion.ADAPTIVE)


if __name__ == "__main__":
    unittest.main()
