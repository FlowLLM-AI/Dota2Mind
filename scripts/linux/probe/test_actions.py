"""Offline checks for the action report, independent of Steam and Docker."""
import unittest

from actions_report import Frame, analyze, check, parse, route


def trace():
    """A stop on the first frame of Call's windup."""
    start = Frame("start", 0, -6200, -6000, 1, "-", 0, 0, 0, 0, 291)
    before = start._replace(event="before", time=0.033, action=6, phase=1, casting=1)
    return [start, start._replace(event="sent", action=6, queue="6"), before,
            start._replace(event="after", time=before.time)] + [
        start._replace(event="tick", time=i / 5) for i in range(1, 20)
    ] + [start._replace(event="end", time=4)]


class ActionTests(unittest.TestCase):
    def test_phase_and_effects(self):
        rows = trace()
        self.assertTrue(check("cast_stop", rows)[1])
        self.assertFalse(check("cast_base", rows)[1])
        rows[5] = rows[5]._replace(cd=18)
        self.assertFalse(check("cast_stop", rows)[1])
        self.assertFalse(check("cast_base", rows)[1])
        rows[5] = rows[5]._replace(armor=1)
        self.assertTrue(check("cast_base", rows)[1])
        self.assertFalse(check("cast_stop", rows)[1])

    def test_missing_or_misleading_evidence(self):
        rows = trace()
        for broken in (rows[:-1], rows[:2] + rows[3:], rows[:6] + rows[12:], rows + rows):
            self.assertFalse(check("cast_stop", broken)[1])
        for edits in (dict(phase=1), dict(x=-6100), dict(queue="6"), dict(cd=17)):
            changed = rows.copy()
            changed[6] = changed[6]._replace(**edits)
            self.assertFalse(check("cast_stop", changed)[1])
        self.assertTrue(analyze(["MIND_ACTIONS_END ok"])[1])
        self.assertTrue(analyze(["MIND_ACTION invalid"])[1])

    def test_position_and_order(self):
        name, row = parse("MIND_ACTION push after 1.20 -6800 -6000 2 2,2,11,5 0 0 0 0 291")
        self.assertEqual((name, row.queue), ("push", "2,2,11,5"))
        self.assertEqual(route([row, row, row._replace(x=-5500),
                                row._replace(x=-6200, y=-5300)]), "CAB")


if __name__ == "__main__":
    unittest.main()
