"""Regression checks for the short, unscored 5v5 laning screen."""

import json
import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

import axe_pipeline as pipeline
from probe.axe_lane import compare, lane_events, normalized, opening
from probe.axe_report import audit
from test_axe import fixture, replay


def sample():
    return [
        "AXE_IN 1.0 test 1 1",
        "MIND_LAST test 1 1 ready 1",
        "AXE_OUT test 1 1 last sent",
        "MIND_LANE 300 300.03 5 0 0 0 3",
        "MIND_LANE 600 600.13 16 0 1 1 5",
        "MIND_LANE 900 900.10 29 0 1 1 7",
    ]


class LaneTest(unittest.TestCase):
    def test_opening_clips_to_game_clock_and_excludes_dead_time(self):
        rows = [
            "AXE_IN -2 test 1 1 15 0 0 1 0 0 0 0 0 0 0 0",
            "AXE_IN 1 test 1 2 78 0 0 0 0 0 0 0 1 0 1 0",
            "AXE_LATENCY test 1 2 30 120",
            "AXE_OUT test 1 2 last sent",
            "AXE_DEAD 1 2",
            "AXE_LIFE 2 2",
            "AXE_IN 898 test 2 3 90 0 0 0 0 0 0 0 0 0 1 0",
            "AXE_IN 900 test 2 4 90 0 0 0 0 0 0 0 0 0 0 0",
            "AXE_OUT test 2 4 lane sent",
        ]
        report = opening(rows)
        self.assertEqual(
            report["counts"], dict(requests=2, creep_offers=2, last_offers=1)
        )
        self.assertEqual(
            report["seconds"], dict(observed=3, recovering=1, creep_target=2)
        )
        self.assertEqual(report["last_game_ms"], dict(sent=[120]))
        self.assertEqual(report["orders"], {"last/sent": 1})

    def test_arm_receipt_and_server_checkpoints(self):
        rows = sample()
        report = lane_events(rows, "test", "finish")
        self.assertEqual(report["retried_seq"], [1])
        self.assertEqual(report["checkpoints"][-1]["last_hits"], 29)
        for old, new in [
            ("ready 1", "far 1"),
            ("ready 1", "ready 0"),
            ("test 1 1 ready", "test 2 1 ready"),
            ("last sent", "last changed"),
            ("600.13", "602"),
            ("16 0", "4 0"),
            ("600 600", "300 600"),
        ]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                lane_events([r.replace(old, new) for r in rows], "test", "finish")
        for bad in [rows[:1] + rows[1:2] * 2 + rows[2:], rows[:-1], rows + rows[-1:]]:
            with self.assertRaises(ValueError):
                lane_events(bad, "test", "finish")
        with self.assertRaises(ValueError):
            lane_events(rows, "test", "baseline")
        rows[1] = "MIND_LAST test 1 1 ready 0"
        rows[2] = "AXE_OUT test 1 1 last changed"
        self.assertEqual(lane_events(rows, "test", "baseline")["retried_seq"], [])

    def test_partial_trial_must_never_look_like_a_finished_match(self):
        rows = fixture()
        self.assertIsNone(audit(rows[:-1], "test", replay, lane=True)["score"])
        with self.assertRaises(ValueError):
            audit(rows, "test", replay, lane=True)
        with self.assertRaises(ValueError):
            audit(rows[:-1], "test", replay)

    def test_normalize_only_the_experiment_and_match_name(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "run"
            root = folder / "vscripts/bots"
            root.mkdir(parents=True)
            (root / "axe_run.lua").write_text('return "run"')
            opt = root / "axe_options.lua"
            opt.write_text('return {wave=true, laneTest="finish"}')
            signature = normalized(folder, "finish")
            with self.assertRaises(ValueError):
                normalized(folder, "baseline")
            opt.write_text('return {wave=true, laneTest="baseline"}')
            self.assertEqual(normalized(folder, "baseline"), signature)
            opt.write_text('return {wave=false, laneTest="baseline"}')
            self.assertNotEqual(normalized(folder, "baseline"), signature)

    def test_lane_launch_does_not_start_full_match(self):
        self.assertEqual(
            pipeline.schedule(pipeline.LANE, 2),
            ["baseline", "finish", "finish", "baseline"],
        )
        with self.assertRaises(ValueError):
            pipeline.schedule(pipeline.LANE, 3)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)

            def fake_run(args, **kwargs):
                self.assertNotIn("--full", args)
                self.assertEqual(args[-2:], ["--lane-test", "finish"])
                print("run=" + str(root / "runs/lane-example"), file=kwargs["stdout"])

            with patch.object(pipeline.subprocess, "run", side_effect=fake_run):
                self.assertEqual(
                    pipeline.launch(root, root, 1, "finish").name, "lane-example"
                )

    def test_batch_rechecks_arms_and_saved_scores(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)

            def launch(base, batch, i, arm):
                folder = base / "runs" / f"lane-{i}"
                folder.mkdir(parents=True)
                row = dict.fromkeys(
                    ("draft", "shop", "normalized", "binary", "cpu_limit", "threads"), 1
                )
                row.update(
                    run=folder.name,
                    build="1",
                    timescale=32,
                    arm=arm,
                    start=2 * i,
                    end=2 * i + 1,
                    checkpoints=[dict(last_hits=n, deaths=1) for n in [5, 11, 21]],
                    stale_targets={},
                    retried_seq=[],
                )
                (folder / "lane.json").write_text(json.dumps(row))
                return folder

            def raw(tool, folder):
                return json.loads((folder / "lane.json").read_text())

            with (
                patch.object(
                    pipeline, "preflight", return_value=(None, dict(build="1"))
                ),
                patch.object(pipeline, "compile_tool", return_value=None),
                patch.object(pipeline, "launch", side_effect=launch),
                patch.object(pipeline.axe_lane, "audit", side_effect=raw),
                patch("builtins.print"),
            ):
                result = pipeline.run(root, root / "history", 2, pipeline.LANE)
                (batch,) = (root / "axe-batches").glob("lane-*")
                self.assertEqual(result, pipeline.audit(root, batch))
                self.assertEqual(result["totals"]["finish"]["last_hits"], [10, 22, 42])
                f = root / "runs/lane-2/lane.json"
                row = json.loads(f.read_text())
                row["checkpoints"][1]["last_hits"] += 1
                f.write_text(json.dumps(row))
                with self.assertRaisesRegex(ValueError, "evidence changed"):
                    pipeline.audit(root, batch)

    def test_single_pair_is_diagnostic_only(self):
        a = dict.fromkeys(
            (
                "build",
                "draft",
                "normalized",
                "binary",
                "shop",
                "timescale",
                "threads",
                "cpu_limit",
            ),
            1,
        )
        a.update(
            run="a",
            arm="baseline",
            start=0,
            end=5,
            stale_targets={},
            retried_seq=[],
            checkpoints=[dict(last_hits=i, deaths=0) for i in [2, 6, 8]],
        )
        b = dict(a, run="b", arm="finish", start=6, end=9)
        self.assertFalse(compare([a, b])["exercised"])
        self.assertFalse(compare([a, b])["promote"])
        for change in [
            dict(normalized="x"),
            dict(run="a"),
            dict(start=4),
            dict(threads=7),
            dict(arm="baseline"),
        ]:
            with self.assertRaises(ValueError):
                compare([a, dict(b, **change)])
