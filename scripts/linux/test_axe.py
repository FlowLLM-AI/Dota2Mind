"""Offline receipt and replay tests. No game installation needed."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from probe import match
from probe.axe_report import audit, death_summary, report
from test_series import fixture as roster


def fixture():
    return [
        "AXE_LIFE 1 0",
        "AXE_STATUS 1 0 -90.00 1 700 600 1 -",
        "AXE_BUY 1 item_boots",
        "AXE_LEVEL 1 axe_berserkers_call 1",
        "AXE_IN 10.00 test 1 1 75 1 2 0 0 0 1 0 0 1 0 0",
        "AXE_OUT test 1 1 call sent",
        "AXE_CAST test 1 1 call cooldown",
        "AXE_IN 11.00 test 1 2 5 1 2 1 0 0 0 0 0 0 0 0",
        "AXE_DEAD 1 2",
        "AXE_LIFE 2 2",
        "AXE_IN 30.00 test 2 3 98 0 0 0 0 0 0 0 0 0 0 0",
        "AXE_DROP test 2 3 expired",
        "AXE_LOCAL 2 3 sent",
        "AXE_IN 31.00 test 2 4 97 0 0 0 0 0 0 0 0 0 0 0",
        "AXE_OUT test 2 4 lane sent",
        "AXE_SCORE 10 1 1 0",
    ]


def replay(rows):
    return ["test 1 1 call", "test 1 2 heal", "test 2 3 lane", "test 2 4 lane"]


class AxeTest(unittest.TestCase):
    def test_cross_check_game_inventory_and_hero(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "test"
            scripts = folder / "vscripts/bots"
            scripts.mkdir(parents=True)
            (scripts / "hero_selection.lua").write_text("-- test")
            (scripts / "axe_items.lua").write_text('return {"item_boots"}\n')
            for name, value in {
                "lineup": "axe",
                "exit-code": "143",
                "start": "1",
                "end": "902",
                "build-id": "120",
                "timescale": "32",
                "axe": "archived",
            }.items():
                (folder / name).write_text(value)
            shop = folder / "shop.json"
            shop.write_text(json.dumps({"orders": ["item_boots"], "build": 120}))
            (folder / "stdout.log").write_text(
                "\n".join(roster("axe") + fixture()) + "\n"
            )
            self.assertTrue(match.summarize(folder)["probe_ok"])
            compiler = folder / "replay"
            compiler.write_text("trusted")
            import subprocess

            original = subprocess.run

            def invoke(command, **options):
                if command[0] == "awk":
                    return original(command, **options)
                self.assertEqual(command, [str(compiler), "test", "--replay"])
                return subprocess.CompletedProcess(
                    command, 0, stdout="\n".join(replay(None))
                )

            with patch("probe.axe_report.subprocess.run", side_effect=invoke):
                data = report(compiler, folder)
                self.assertFalse(data["warnings"])
                self.assertIsNone(data["game"]["winning_roster"])
                shop.write_text(json.dumps({"orders": ["item_blink"], "build": 120}))
                with self.assertRaisesRegex(ValueError, "shop mismatch"):
                    report(compiler, folder)
                (scripts / "hero_selection.lua").write_text("-- changed")
                with self.assertRaisesRegex(ValueError, "changed engine"):
                    report(compiler, folder)

    def test_audit(self):
        data = audit(fixture(), "test", replay)
        self.assertEqual(data["score"]["last_hits"], 10)
        self.assertEqual(data["verified"], 2)
        self.assertEqual(data["interrupted_by_death"], 1)
        self.assertEqual(data["local_retreats"], {"sent": 1})
        self.assertEqual(data["observed_deaths"], 1)
        self.assertEqual(data["cooldowns"], {"call": 1})
        self.assertEqual(data["dropped"], {"expired": 1})

    def test_training_requires_matching_order(self):
        rows = fixture()
        event = "AXE_TRAINED 1 axe_berserkers_call 1 1 0"
        rows.insert(4, event)
        self.assertEqual(audit(rows, "test", replay)["trained"][0]["points_after"], 0)
        for bad in (
            rows[:3] + rows[4:],
            rows[:4] + [event] + rows[4:],
            rows[:4] + [event.replace("call", "other")] + rows[5:],
        ):
            with self.assertRaisesRegex(ValueError, "level confirmation"):
                audit(bad, "test", replay)

    def test_stale_malformed_and_duplicate(self):
        rows = fixture()
        for bad in [
            rows[:-1],
            rows + rows[-1:],
            rows[:6] + rows[5:],
            rows[:7] + rows[6:],
            rows[:10] + [rows[5]] + rows[10:],
            rows[:13] + rows[14:],
            rows[:1] + rows[2:],
            rows[:5] + ["AXE_OUT test 1 1 call changed"] + rows[6:],
            rows[:8] + ["AXE_DEAD 1 1"] + rows[9:],
        ]:
            with self.assertRaises(ValueError):
                audit(bad, "test", replay)
        with self.assertRaises(ValueError):
            audit(rows, "other", replay)

    def test_recompute_requires_same_input_and_policy(self):
        rows = fixture()
        for bad in [
            [],
            replay(rows)[1:],
            replay(rows)[::-1],
            replay(rows)[:3] + ["test 2 4 fight"],
        ]:
            with self.assertRaises(ValueError):
                audit(rows, "test", lambda _: bad)

    def test_death_window_is_bounded_and_local_to_one_life(self):
        rows = [
            dict(time=t, seq=i, hp=hp, sent=action, enemies=2, allies=0)
            for i, (t, hp, action) in enumerate(
                [(1, 59, "back"), (7, 38, "fight"), (8, 21, "heal"), (10, 2, "heal")], 1
            )
        ]
        summary = death_summary(rows)
        self.assertEqual(summary["first_retreat_seq"], 3)
        self.assertEqual(summary["first_retreat_hp"], 21)
        self.assertEqual(summary["retreat_lead_seconds"], 2)
        self.assertIsNone(death_summary([])["last_seq"])
        self.assertIsNone(
            audit(fixture(), "test", replay)["death_windows"][0]["first_retreat_seq"]
        )

    def test_trace_separates_replay_from_reply(self):
        first = audit(fixture(), "test", replay, 1)["trace"]
        self.assertEqual(first["observation"]["hp_percent"], 75)
        self.assertEqual(first["spell_evidence"], "cooldown")
        for seq, reason in [(2, "no_reply"), (3, "expired")]:
            trace = audit(fixture(), "test", replay, seq)["trace"]
            self.assertIsNone(trace["received"])
            self.assertEqual(trace["receipt"], reason)
        with self.assertRaises(ValueError):
            audit(fixture(), "test", replay, 0)

    def test_unknown_is_not_a_hit(self):
        rows = fixture()
        rows[6] = "AXE_CAST test 1 1 call unknown"
        data = audit(rows, "test", replay)
        self.assertEqual(data["spells_unconfirmed"], 1)
        self.assertFalse(data["cooldowns"])
        self.assertEqual(data["submitted"]["call"], 1)
