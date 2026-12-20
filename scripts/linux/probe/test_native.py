"""Run with python3 -B scripts/linux/probe/test_native.py."""
import unittest

from native_report import HEROES, analyze


def fixture():
    yield "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS"
    for i, hero in enumerate(HEROES):
        targets = "hidden,5:1250:1250:0,6:500:300:400" if i < 5 else "1:10:0:10,2:20:20:0"
        for seq in (1, 2):
            yield (f"MIND_NATIVE {2 + i // 5} {i} npc_dota_hero_{hero} {seq} {seq} 0 0 0 "
                   f"{targets} {targets} {targets} {targets}")


class TestNative(unittest.TestCase):
    def test_diagnostics_do_not_fail_a_valid_probe(self):
        log = list(fixture())
        log[2] = log[2].replace(" 0 0 0 ", " 0 0 1 ")
        log[-1] = log[-1].replace(" 0 0 0 ", " 1 0 0 ")
        stats = analyze(log)
        self.assertTrue(stats["ok"])
        self.assertEqual(stats[1200, "multi"], 20)
        self.assertEqual(stats[1200, "farther"], 10)
        self.assertEqual(stats[1200, "xy_outside"], 10)
        self.assertEqual(stats[1599, "outside"], 0)
        self.assertEqual(stats[1200, "disagree"], 1)
        self.assertEqual(stats["respawn", "outside"], 1)
        self.assertEqual(stats["observer_moved", "visible"], 1)
        self.assertEqual(stats["unchanged", "visible"], 8)

    def test_query_order_and_missing_data(self):
        log = list(fixture())
        log[1] = " ".join(log[1].split()[:9] + ["-", "-", "hidden", "dead"])
        stats = analyze(log)
        self.assertTrue(stats["ok"])
        self.assertEqual(stats["ascending", "multi"], 9)
        self.assertEqual(stats["descending", "multi"], 10)
        self.assertEqual(stats["edge_diff"], 1)
        self.assertEqual(stats["repeat_diff"], 1)

    def test_reject_incomplete_or_corrupt_logs(self):
        log = list(fixture())
        for bad in (log[1:], log[:-2], log + [log[1]], log + ["Script Runtime Error"],
                    log + ["GetHealth called on an entity that cannot be seen!"]):
            self.assertFalse(analyze(bad)["ok"])
        for old, new in (("axe", "bane"), ("hidden", "error"), ("1250", "nan"),
                         ("hidden", "nil"), ("MIND_NATIVE 2", "MIND_NATIVE 3")):
            self.assertFalse(analyze(line.replace(old, new) for line in log)["ok"])


if __name__ == "__main__":
    unittest.main()
