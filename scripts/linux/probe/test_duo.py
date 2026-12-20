"""Offline checks. Set DUO_LOG to also try corrupting one successful local trace in memory."""
import os
from pathlib import Path
import unittest

from duo_report import analyze, check_trace, parse, reconcile


def sample(player, seq, time, label):
    return parse(f"MIND_PAIR 1 {player} {time} {time} {label.split()[0]} {seq} "
                 f"{label.split()[1]} -1950 850 394 0 0 0 0 0")


class DuoTests(unittest.TestCase):
    def test_service_roles_and_order(self):
        service = ["ready match"]
        rows = []
        last = {1: 0, 2: 0}
        for plan in (1, 2, 3):
            tail = ([(1, "cooldown", "ack")] if plan == 1 else
                    [(2, "cancel", "stop"), (1, "status" if plan == 2 else "cancel", "stop")])
            for player, event, action in [(1, "ready", "wait"), (2, "ready", "blink"),
                                          (2, "hit", "ack"), (1, "check", "follow")] + tail:
                last[player] += 1
                seq = last[player]
                delay = 105 if plan > 1 and action == "follow" else 0
                service.append(f'decision {plan} {player} {seq} "{event}" {action} {delay}')
                rows.extend([sample(player, seq, seq, "send " + event)._replace(plan=plan),
                             sample(player, seq, seq+.03+delay/1000, "read " + action)._replace(plan=plan)])
        self.assertEqual(len(reconcile(rows, service, "match")), len(rows)//2)
        for bad in (service[:-1], service + service[-1:], ["ready foreign"] + service[1:],
                    service[:3] + [service[4], service[3]] + service[5:]):
            with self.assertRaisesRegex(ValueError, "missing|unexpected|wrong"):
                reconcile(rows, bad, "match")
        for bad in (rows[:-1], rows + rows[-1:], rows[:3] + [rows[3]._replace(real=1.151)] + rows[4:]):
            with self.assertRaisesRegex(ValueError, "duplicate|expired|missing"):
                reconcile(bad, service, "match")

    def test_no_silent_cast_or_missing_window(self):
        rows = [sample(1, 0, i/5, "tick -") for i in range(31)]
        rows[0] = rows[0]._replace(event="start")
        rows[-1] = rows[-1]._replace(event="end")
        check_trace(rows, [])
        for bad in (rows[:10]+rows[11:], rows[:8]+[rows[8]._replace(event="sap")]+rows[9:],
                    rows[:-1]+[rows[-1]._replace(queue=1)]):
            with self.assertRaises(ValueError):
                check_trace(bad, [])

    @unittest.skipUnless(os.getenv("DUO_LOG"), "requires a completed --duo run")
    def test_witness_and_cancellation(self):
        log = Path(os.environ["DUO_LOG"]).resolve()
        lines = log.read_text(errors="replace").splitlines()
        service = log.with_name("duo.log").read_text().splitlines()
        self.assertEqual(len(analyze(lines, service, log.parent.name)), 3)
        for marker, change in [
            ("MIND_DUO_DAMAGE", lambda s: s[:-1]+"0"),
            ("MIND_DUO_LOST", lambda s: "MIND_DUO_LOST 0"),
            (" blocked ", lambda s: s.replace("castable", "invalid")),
            (" blocked ", lambda s: s.replace("blocked", "sap")),
            ("MIND_DUO_END", lambda s: "Script Runtime Error"),
            ("MIND_DUO_SETUP", lambda s: "not a teammate"),
        ]:
            edited = [change(s) if marker in s else s for s in lines]
            with self.assertRaises(ValueError):
                analyze(edited, service, log.parent.name)


if __name__ == "__main__":
    unittest.main()
