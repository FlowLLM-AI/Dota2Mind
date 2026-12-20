"""Run with python3 -B scripts/linux/probe/test_blink.py."""
import unittest

from blink_report import Row, analyze, check, parse


def trace():
    start = Row("ability", "start", 0, -2250, 1350, 800, 0, 0, 0, 0, 0, 0, 0, 315)
    arrived = start._replace(t=0.1, x=-1500, distance=58, blink=15, event="landed")
    effect = arrived._replace(event="tick", call=18, armor=1, taunt=1, near=1)
    return [start, start._replace(event="reject_previous"), start._replace(event="blink"),
            start._replace(event="reject_duplicate", source="item"), arrived,
            arrived._replace(event="reject_move", source="mode"), arrived._replace(event="call"),
            arrived._replace(event="tick", phase=1, t=0.2, near=1)] + [
        effect._replace(t=i / 5, event="end" if i == 30 else "tick") for i in range(2, 31)
    ]


class BlinkTests(unittest.TestCase):
    def test_visible_target_and_delayed_nearby_list(self):
        self.assertIn("0.100", check("hit", trace()))
        for index, edits in ((4, {"x": -2250}), (4, {"blink": 0}), (6, {"distance": -1}),
                             (6, {"distance": 316}), (7, {"phase": 0}), (5, {"source": "item"})):
            rows = trace()
            rows[index] = rows[index]._replace(**edits)
            with self.assertRaises(ValueError):
                check("hit", rows)

    def test_reject_missing_hit_or_duplicate_order(self):
        rows = trace()
        for broken in (rows[:-1], rows[:3] + rows[2:], rows[:4] + rows[5:],
                       [r._replace(taunt=0) for r in rows], [r._replace(armor=0) for r in rows]):
            with self.assertRaises(ValueError):
                check("hit", broken)

    def test_reject_invalid_or_incomplete_logs(self):
        _, errors = analyze(["'IsIllusion' called on an entity that is not a teammate!"])
        self.assertTrue(any("not a teammate" in e for e in errors))
        with self.assertRaises(ValueError):
            parse("MIND_B 4 hit ability start nan 0 0 800 0 0 0 0 0 0 0 315")
        self.assertTrue(analyze(["MIND_BLINK_END ok"])[1])
        self.assertTrue(analyze(["MIND_B broken"])[1])

    def test_revoke_before_jump(self):
        start = trace()[0]
        back = start._replace(x=-2580, y=1800)
        rows = [start, start._replace(source="mode", event="cancel", t=0.1),
                start._replace(event="stop", t=0.13), start._replace(event="escape", t=0.13),
                start._replace(source="item", event="reject_stale", t=0.17)]
        rows += [back._replace(event="tick", t=i / 5) for i in range(1, 30)]
        rows.append(back._replace(event="end", t=6))
        self.assertIn("before", check("before", rows))
        for index, edits in ((1, {"source": "item"}), (4, {"event": "stale_call"}),
                             (6, {"blink": 14}), (8, {"phase": 1}), (-1, {"x": -2250})):
            broken = rows.copy()
            broken[index] = broken[index]._replace(**edits)
            with self.assertRaises(ValueError):
                check("before", broken)


if __name__ == "__main__":
    unittest.main()
