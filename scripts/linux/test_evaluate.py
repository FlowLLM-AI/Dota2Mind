"""Offline tests for evaluation. No Steam installation or Rust compiler required."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import evaluate
from test_series import fixture


class EvaluationTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)

    def roster(self):
        matches = []
        for i, leg in enumerate(("regression", "swapped")):
            folder = self.root / f"full-{i:08}"
            (folder / "vscripts/bots").mkdir(parents=True)
            (folder / "vscripts/bots/hero_selection.lua").write_text("-- " + leg)
            fields = {
                "lineup": leg,
                "build-id": 123,
                "start": i * 100,
                "end": i * 100 + 90,
                "timescale": 32,
                "exit-code": 143,
            }
            for name, value in fields.items():
                (folder / name).write_text(str(value))
            lines = fixture(leg, 2 if not i else 3)
            if i:
                lines.append("MIND_ERROR offline")
            (folder / "stdout.log").write_text("\n".join(lines) + "\n")
            matches.append(evaluate.match.summarize(folder))
            for name in ("summary.txt", "result.json"):
                (folder / name).write_text("unchanged")
        series = self.root / "series"
        series.mkdir()
        (series / "series.json").write_text(json.dumps({"serial": {"matches": matches}}))
        return series

    def test_health_separate_from_completion_and_no_writes(self):
        report = evaluate.audit([self.roster()])
        self.assertFalse(report["rejected"])
        self.assertIsNone(report["strategy_win_rate"])
        (phase,) = report["phases"]
        self.assertEqual(
            (phase["completed"], phase["probe_ok"], phase["roster_wins"]),
            (2, 1, {"A": 2, "B": 0}),
        )
        for name in ("summary.txt", "result.json"):
            for path in self.root.glob("full-*/" + name):
                self.assertEqual(path.read_text(), "unchanged")

    def test_roster_cannot_duplicate(self):
        series = self.roster()
        report = evaluate.audit([series, series])
        self.assertEqual(len(report["phases"]), 1)
        self.assertIn("reused", report["rejected"][0]["reason"])

    def test_changed_winner_or_missing_log_rejects_phase(self):
        series = self.roster()
        log = self.root / "full-00000000/stdout.log"
        log.write_text("\n".join(fixture(winner=3)) + "\n")
        self.assertIn("winner", evaluate.audit([series])["rejected"][0]["reason"])
        log.unlink()
        self.assertFalse(evaluate.audit([series])["phases"])

    def pair(self, prefix="", scale=4):
        folders = [self.root / (prefix + name) for name in ("v2", "v3")]
        for d in folders:
            d.mkdir()
            for k, v in {
                "timescale": scale,
                "build-id": 123,
                "lineup": "tactics",
                "profile": "standard",
            }.items():
                (d / k).write_text(str(v))
        return folders

    @staticmethod
    def observations(version, gain=5, unresolved=0, scale=4):
        starts, results = [], []
        for n in range(7):
            move = "watch" if n == 0 else "stop"
            first = ("v1", "550 0 1 200 100 170 625 stop", "0 0 " + move)
            starts.append((1, 1, first))
            delta = (gain if n == 0 else -1 if n == 1 else 0) if version == "v3" else 0
            results.append(
                (
                    move if version == "v3" else "stop",
                    0,
                    0,
                    10 - delta,
                    delta - 10,
                    0,
                    0,
                    0,
                    unresolved,
                )
            )
        return version, (True, (bytes([scale]) * 32,) * 6, starts), results

    def compare(self, pairs, values):
        with patch.object(evaluate.motion, "read", side_effect=values):
            return evaluate.adaptive(None, pairs)

    def test_initial_and_later_differences(self):
        report = self.compare([self.pair()], [self.observations("v2"), self.observations("v3")])
        (row,) = report["accepted"]
        self.assertEqual(
            (row["initial_split_delta"], row["same_initial_delta"], row["net_delta"]),
            (5, -1, 4),
        )
        self.assertIsNone(row["metadata_sha256"])
        self.assertIsNone(report["strategy_win_rate"])
        self.assertEqual(
            report["review"],
            dict(action="keep_baseline", reason="needs_independent_validation"),
        )

    def test_mismatch_missing_cases_swapped_or_reused(self):
        pair = self.pair()
        a, b = self.observations("v2"), self.observations("v3")
        for values in (
            [a, self.observations("v3", scale=8)],
            [a, (b[0], b[1], b[2][:-1])],
            [b, a],
        ):
            result = self.compare([pair], values)
            self.assertEqual(result["valid_pairs"], 0)
            self.assertEqual(result["review"]["reason"], "incomplete_evidence")
        result = self.compare([pair, pair], [a, b])
        self.assertEqual(result["valid_pairs"], 1)
        self.assertEqual(len(result["rejected"]), 1)

    def test_separate_conditions_and_keep_bad_results(self):
        pairs = [self.pair(), self.pair("b"), self.pair("c", 8)]
        a, b = self.observations("v2"), self.observations("v3")
        values = [
            a,
            b,
            a,
            self.observations("v3", gain=0),
            self.observations("v2", scale=8),
            self.observations("v3", scale=8),
        ]
        result = self.compare(pairs, values)
        self.assertEqual([g["net_deltas"] for g in result["groups"]], [[4, -1], [4]])
        self.assertEqual(result["review"]["reason"], "nonpositive_pair")
        result = self.compare([pairs[0]], [a, self.observations("v3", unresolved=1)])
        self.assertEqual(result["review"]["reason"], "unresolved_exit")

    def test_launch_failure_is_reported(self):
        with patch.object(evaluate, "fresh", side_effect=OSError("launch failed")):
            result = evaluate.adaptive(None, [4, 8], launch=True)
        self.assertEqual([r["requested_scale"] for r in result["rejected"]], [4, 8])
        self.assertEqual(result["review"]["reason"], "incomplete_evidence")


if __name__ == "__main__":
    unittest.main()
