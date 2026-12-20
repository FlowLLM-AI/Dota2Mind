"""Offline regression checks for the two-sided decision probe."""
import unittest

from decision_report import CASES, Row, analyze, check, check_server


def reorder():
    initial = Row("start", 0, "-", 0, 10, -1, -2250, 1350, 725, 0, 0, 0, 0, 0, 0)
    move = initial._replace(real=10.02, t=0.1, seq=4)
    rows = [initial, initial._replace(event="send", seq=3, value="safe"),
            initial._replace(event="send", seq=4, value="danger"),
            move._replace(event="accepted", value="retreat", age=20),
            move._replace(event="ordered"), move._replace(event="escape"),
            move._replace(event="older", seq=3, value="initiate", t=0.3, real=10.08, age=80)]
    for i in range(2, 31):
        rows.append(initial._replace(event="end" if i == 30 else "tick", t=i / 5,
                                     real=10 + i / 20, x=-2580, y=1800))
    return rows


class DecisionTests(unittest.TestCase):
    def test_older_attack_after_retreat(self):
        self.assertIn("ordered escape", check("reorder", reorder()))
        for index, change in [(3, {"seq": 3}), (3, {"value": "initiate"}),
                              (6, {"event": "accepted"}), (6, {"age": 200}),
                              (7, {"blink": 15}), (8, {"taunt": 1}), (-1, {"x": -2250})]:
            rows = reorder()
            rows[index] = rows[index]._replace(**change)
            with self.assertRaises(ValueError):
                check("reorder", rows)

    def test_duplicate_and_missing_trace(self):
        rows = reorder()
        for broken in ([], rows + rows, rows[:-1], rows[:3] + rows[4:]):
            with self.assertRaises(ValueError):
                check("reorder", broken)
        self.assertTrue(analyze(["MIND_DECISION_END ok"], [], "sample")[1])

    def test_service_restart_is_required(self):
        rows = {case: [] for case in CASES}
        sample = reorder()[1]
        rows["offline"] = [sample._replace(seq=7)]
        rows["recovery"] = [sample._replace(seq=8)]
        events = ["ready test 20", "request 7 5 725 initiate", "disconnect 7",
                  "ready test 21", "request 8 6 725 initiate", "reply 8 6 initiate 0"]
        check_server(events, "test", rows)
        for bad in (events[:-1], events[:3] + events[4:], events + events[-1:],
                    [line.replace("test 21", "test 20") for line in events],
                    [line.replace("725", "901") for line in events]):
            with self.assertRaises(ValueError):
                check_server(bad, "test", rows)


if __name__ == "__main__":
    unittest.main()
