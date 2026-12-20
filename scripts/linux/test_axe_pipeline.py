"""Route telemetry, bounded screen and failure retention tests."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import axe_pipeline as pipeline
from probe.axe_routes import compare, normalized_scripts, route_stats, schedule


def events():
    return [
        "AXE_LIFE 1 0",
        "AXE_IN 732.1 test 1 1",
        "MIND_ROUTE test 1 1 732.300 back 1 40 40 210.0 0.0 0.0",
        "AXE_OUT test 1 1 back sent",
        "MIND_STEP test 1 1 732.633 15.0 1.0",
        "AXE_IN 733.2 test 1 2",
        "AXE_OUT test 1 2 farm unsafe",
        "MIND_ROUTE test 1 2 733.300 back 0 0 0 0.0 0.0 0.0",
        "AXE_DEAD 1 2",
    ]


def trial(i, mode):
    data = dict.fromkeys(
        (
            "build",
            "draft",
            "profile",
            "scripts",
            "binary",
            "shop",
            "threads",
            "limit",
            "scale",
        ),
        1,
    )
    return dict(
        **data,
        run=str(i),
        mode=mode,
        start=i,
        end=i + 1,
        seconds=600,
        isolated=0,
        score=dict(deaths=1 if mode == "live" else 2, kills=1, assists=1, last_hits=30),
        routes=dict(measured_proposals=3),
    )


class PipelineTests(unittest.TestCase):
    def test_evidence_not_just_orders(self):
        rows = events()
        stats = route_stats(rows, "test", "live")
        self.assertEqual(stats["measured_proposals"], 1)
        self.assertEqual(stats["low_displacement"], 1)
        self.assertEqual(stats["missing_steps"], 1)
        self.assertEqual(stats["applied"], 1)
        for old, new in [
            ("40 40", "40 0"),
            (" 210.0", " 5.0"),
            ("732.633", "732.310"),
            ("15.0", "nan"),
            ("1 1 732.300", "1 9 732.300"),
            ("back sent", "back blocked"),
            ("farm unsafe", "farm sent"),
        ]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                route_stats([s.replace(old, new) for s in rows], "test", "live")
        for bad in (rows[:2] + rows[3:], rows[:4] + rows[2:], rows + [rows[4]]):
            with self.assertRaises(ValueError):
                route_stats(bad, "test", "live")
        with self.assertRaises(ValueError):
            route_stats(rows, "test", "shadow")
        shadow = [s.replace("40 40", "40 0") for s in rows]
        self.assertEqual(route_stats(shadow, "test", "shadow")["applied"], 0)

    def test_only_route_option_and_run_can_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "full-test"
            bots = folder / "vscripts/bots"
            bots.mkdir(parents=True)
            (bots / "axe_run.lua").write_text('return "full-test"')
            options = bots / "axe_options.lua"
            for mode in ("live", "shadow"):
                options.write_text(
                    'return {wave=false, guard=true, growth=true, drill=false, route="'
                    + mode
                    + '"}'
                )
                current = normalized_scripts(folder, mode)
                if mode == "live":
                    first = current
            self.assertEqual(current, first)
            (bots / "bot_axe.lua").write_text("change")
            self.assertNotEqual(normalized_scripts(folder, "shadow"), first)
            with self.assertRaises(ValueError):
                normalized_scripts(folder, "live")

    def test_multiround_and_costs(self):
        self.assertEqual(schedule(2), ["shadow", "live", "live", "shadow"])
        rows = [trial(i, m) for i, m in enumerate(schedule(2))]
        self.assertEqual(compare(rows[:2], 1)["decision"], "keep_baseline")
        self.assertEqual(compare(rows, 2)["decision"], "independent_review")
        self.assertIsNone(compare(rows, 2)["strategy_win_rate"])
        rows[1]["score"]["last_hits"] = 25
        self.assertIn("less_farm", compare(rows, 2)["reasons"])
        for key, val in [
            ("start", 0),
            ("run", "0"),
            ("scripts", "wrong"),
            ("limit", 8),
            ("mode", "shadow"),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                compare([rows[0], dict(rows[1], **{key: val})], 1)
        with self.assertRaises(ValueError):
            compare(rows[:1], 1)

    def test_failed_preflight_never_launches(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(pipeline, "preflight", side_effect=ValueError("bad history")),
            patch.object(pipeline, "launch") as launch,
        ):
            with self.assertRaises(ValueError), patch("builtins.print"):
                pipeline.run(Path(tmp), Path(tmp) / "full-test", 1)
            launch.assert_not_called()
            (progress,) = Path(tmp).glob("axe-batches/*/progress.json")
            self.assertEqual(json.loads(progress.read_text())["status"], "failed")
            self.assertFalse((progress.parent / "report.json").exists())
