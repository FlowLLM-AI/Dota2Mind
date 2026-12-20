"""Run locally with python3 -B scripts/linux/test_series.py. No game install required."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import series
from probe import match


def fixture(leg="regression", winner=2):
    heroes = ["npc_dota_hero_" + h for h in match.ORDERS[leg]]
    lines = ["PR:SetSelectedHeroFacet {}:[I:0:0] ({}:(null))".format(i, h)
             for i, h in enumerate(heroes)]
    lines.append(match.STATE + "GAME_IN_PROGRESS'")
    for i, hero in enumerate(heroes):
        team = 2 + i // 5
        lines.append("MIND_TICK {} {} {} {} 0 0 1 {}".format(team, i, hero, 10+i, 30+i/4))
        lines.append("MIND_HTTP {} {} ok 2.0 1".format(team, i))
    loser = "badguys" if winner == 2 else "goodguys"
    lines.extend(["MIND_FORT npc_dota_{}_fort 3000.00".format(loser),
                  match.STATE + "POST_GAME'", "MIND_RESULT {} 3000.01".format(winner)])
    return lines


def run_fixture(leg="regression", winner=2, start=0):
    result = match.inspect_log(fixture(leg, winner), leg, 143)
    result.update(run=leg, start=start, end=start+600, build="123", timescale=32, script_sha256="abc",
                  profile="standard", probe_ok=True)
    return result


class MatchTest(unittest.TestCase):
    def test_both_sides(self):
        for leg, side, roster in [("regression", 2, "A"), ("regression", 3, "B"),
                                  ("swapped", 2, "B"), ("swapped", 3, "A")]:
            result = run_fixture(leg, side)
            self.assertTrue(result["completed"])
            self.assertEqual(result["winning_roster"], roster)
            self.assertEqual(result["winner"], match.SIDES[side])
            self.assertEqual(result["speed"], 4)

    def test_single_source(self):
        lines = fixture()
        for alternate in [lines[:-1], lines[:-3] + lines[-2:], lines[:-1] + ["MIND_RESULT nil 3000.01"]]:
            self.assertEqual(match.inspect_log(alternate, "regression", 0)["winner"], "radiant")

    def test_engine_signout_and_destroyed_fort(self):
        lines = fixture()[:-3]
        building = "Building: npc_dota_goodguys_fort destroyed at 4423.466797."
        post = [match.STATE + "POST_GAME'", "MIND_RESULT nil 4423.50"]
        sign = "Match signout:  duration = 4423 (4423.500488) Winning team = "
        for events in [[building] + post, post + [sign + "1"], [building] + post + [sign + "1"]]:
            self.assertEqual(match.inspect_log(lines+events, "regression", 0)["winner"], "dire")
        self.assertEqual(match.inspect_log(lines+post+[sign+"0"], "regression", 0)["winner"], "radiant")
        for bad in [[sign + "0"], [sign + "-1"], [sign + "1"] * 2]:
            self.assertFalse(match.inspect_log(lines+[building]+post+bad, "regression", 0)["completed"])

    def test_inconclusive_runs(self):
        lines = fixture()
        for changed, code in [(lines, 124), (lines, 139), (lines[:-2], 0),
                              (lines[:-3] + [lines[-2]], 0), (lines[1:], 0),
                              (lines + ["MIND_RESULT 3 3000"], 0),
                              (lines + ["MIND_RESULT 0 3000"], 0),
                              (lines + lines, 0), (fixture("swapped"), 0)]:
            result = match.inspect_log(changed, "regression", code)
            self.assertFalse(result["completed"])
            self.assertIsNone(result["winner"])

    def test_saved_result_and_probe_health(self):
        with TemporaryDirectory() as root:
            d = Path(root)
            (d / "vscripts/bots").mkdir(parents=True)
            (d / "vscripts/bots/hero_selection.lua").write_text("-- draft")
            for name, value in {"lineup": "swapped", "start": "20", "end": "40",
                                "timescale": "32", "exit-code": "143", "build-id": "123"}.items():
                (d / name).write_text(value)
            lines = fixture("swapped")
            (d / "stdout.log").write_text("\n".join(lines) + "\n")
            self.assertTrue(match.summarize(d)["probe_ok"])
            (d / "stdout.log").write_text("\n".join(lines) + "\nMIND_ERROR offline\n")
            match.summarize(d)
            report = json.loads((d / "result.json").read_text())
            self.assertFalse(report["probe_ok"])
            self.assertTrue(report["completed"])
            self.assertEqual(report["winning_roster"], "B")


class SeriesTest(unittest.TestCase):
    def test_pair_requires_real_swap_and_overlap(self):
        a = run_fixture()
        b = run_fixture("swapped", start=605)
        self.assertEqual(series.phase([a, b], False)["wall_seconds"], 1205)
        with self.assertRaises(RuntimeError):
            series.phase([a, b], True)
        for change in [dict(script_sha256="xyz"), dict(build="456"), dict(heroes=a["heroes"]),
                       dict(start=5), dict(run=a["run"]), dict(timescale=16)]:
            with self.assertRaises(RuntimeError):
                series.phase([a, dict(b, **change)], False)
        c = run_fixture("swapped", start=2)
        self.assertEqual(series.phase([a, c], True)["overlap_seconds"], 598)
        four = [a, c, dict(a, run="a2", start=4), dict(c, run="b2", start=5)]
        self.assertEqual(series.phase(four, True)["overlap_seconds"], 595)
        four[-1].update(start=601, end=1201)
        with self.assertRaises(RuntimeError):
            series.phase(four, True)

    def test_abort_before_parallel(self):
        for count in (0, 1):
            with TemporaryDirectory() as root:
                responses = [run_fixture()] * count + [RuntimeError("no result")]
                with patch.object(series, "launch", side_effect=responses) as launch:
                    with self.assertRaises(RuntimeError):
                        series.series(SimpleNamespace(timescale=32, parallel=True), Path(root), None)
                    self.assertEqual(launch.call_count, count + 1)
                self.assertIn("error", json.loads((Path(root) / "series.json").read_text()))


if __name__ == "__main__":
    unittest.main()
