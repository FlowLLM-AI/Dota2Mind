"""Offline tests for shadow observations. No game directory or Rust toolchain required."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from probe import match, shadow_report as shadow
from test_series import run_fixture


def key(body):
    return tuple(body.split()[:4])


CAST = "2 cast 10.000 5 1 200 760 3 275 250 0 0 170 175 360"
REPLY = ["275", "275", "0.3000", "201", "0"]
HIT = shadow.Hit(10.5, 2, 5, "axe_culling_blade", 202, 0)
RISK = "1 risk 20.000 5 attack 740 0 410 60 30 1.8"


def fixture():
    return (
        [match.STATE + "GAME_IN_PROGRESS'"]
        + [f"MIND_SH_HERO {i} npc_dota_hero_{name}" for i, name in enumerate(match.ORDERS["shadow"])]
        + [
            "MIND_SH_IN " + CAST,
            "MIND_SH_OUT 2 cast 10.000 5 10.1 30 " + " ".join(REPLY),
            "MIND_SH_HIT 10.500 2 5 axe_culling_blade 202 0",
            "MIND_SH_DEATH 10.500 2 5",
            "MIND_SH_HIT 11.200 1 6  11 365",
            match.STATE + "POST_GAME'",
        ]
    )


class CastTest(unittest.TestCase):
    def test_strict_timing_and_replay_model(self):
        inputs, replies, hits, deaths = shadow.parse(fixture())
        self.assertEqual(hits[1].spell, "")
        result = shadow.casts(inputs, replies, hits, deaths)
        self.assertEqual(result["summary"]["lethal"]["tp"], 1)
        self.assertEqual(result["summary"]["different_amounts"], 1)
        self.assertEqual(result["summary"]["mean_abs_damage_error"], 1)
        self.assertEqual(result["summary"]["mean_abs_timing_error_s"], 0.2)
        with patch.object(
            shadow.subprocess, "check_output", return_value=b"2 cast 10.000 5 275 275 0.3000 201 0\n"
        ) as run:
            shadow.replay("trial", "table", inputs, replies)
            self.assertEqual(run.call_args[1]["input"], (CAST + "\n").encode())
            replies[key(CAST)][2][0] = "250"
            with self.assertRaisesRegex(ValueError, "replay mismatch"):
                shadow.replay("trial", "table", inputs, replies)

    def test_simple_comparisons_use_original_hp_and_same_eligible_casts(self):
        row = dict(
            status="timely",
            predicted_hp=0,
            hp_after=0,
            hp=270,
            amount=275,
            oha=250,
            predicted_loss=271,
            loss=271,
            hit_delay=0.3,
            predicted_delay=0.3,
            intervening_damage=0,
        )
        scores = shadow.cast_scores([row, dict(row, status="expired")])
        self.assertEqual(scores["lethal"]["tp"], 1)
        self.assertEqual(scores["hp_only"]["tp"], 1)
        self.assertEqual(scores["hp_only_oha_amount"]["fn"], 1)

    def test_missing_late_or_conflicting_not_scored(self):
        inputs, _, hits, deaths = shadow.parse(fixture())
        for reply, witness, reason in [
            (None, deaths, "no_reply"),
            ((10.5, 30, REPLY), deaths, "not_before_hit"),
            ((10.6, 40, REPLY), deaths, "not_before_hit"),
            ((10.2, 150, REPLY), deaths, "expired"),
            ((10.1, 10, ["unknown"]), deaths, "unknown"),
            ((10.2, 40, REPLY), [], "death_conflict"),
        ]:
            answers = {key(CAST): reply} if reply else {}
            result = shadow.casts(inputs, answers, hits, witness)
            self.assertEqual(result["summary"]["status"], {reason: 1})
            self.assertIsNone(result["summary"]["lethal"]["accuracy"])

    def test_negative_input_requires_matching_rust_and_lua_failure(self):
        bad = RISK.replace("60 30", "-24.97 0")
        marker = "MIND_SH_BAD " + " ".join(key(bad))
        lines = fixture()[:-1] + ["MIND_SH_IN " + bad, marker]
        req, replies, _, _ = shadow.parse(lines, [bad])
        self.assertIn(key(bad), req)
        self.assertNotIn(key(bad), replies)
        for changed, log in [
            (lines, []),
            (lines[:-1], [bad]),
            (lines + [marker], [bad]),
            (lines, [RISK]),
            (lines[:-2] + ["MIND_SH_IN " + RISK, marker], [RISK]),
        ]:
            with self.assertRaises(ValueError):
                shadow.parse(changed, log)

    def test_identity_and_double_counting(self):
        inputs, replies, _, deaths = shadow.parse(fixture())
        for bad in [
            HIT._replace(actor=3),
            HIT._replace(target=6),
            HIT._replace(spell="-"),
            HIT._replace(time=9.9),
            HIT._replace(time=13.1),
        ]:
            result = shadow.casts(inputs, replies, [bad], deaths)
            self.assertEqual(result["summary"]["status"], {"no_impact": 1})
        other = CAST.replace("10.000", "10.100")
        inputs[key(other)] = other
        for events in [[HIT], [HIT, HIT]]:
            result = shadow.casts(inputs, replies, events, deaths)
            self.assertEqual(result["summary"]["status"], {"ambiguous": 2})
            self.assertEqual(result["by_spell"]["axe_culling_blade"]["unlinked_impacts"], len(events))

    def test_bad_evidence(self):
        lines = fixture()
        for extra in [
            "MIND_SH_ERROR cast test",
            lines[1],
            lines[11],
            lines[12],
            "MIND_SH_DEATH nan 2 5",
            "MIND_SH_HIT 20 1 2 - 100 0",
        ]:
            with self.assertRaises(ValueError):
                shadow.parse(lines[:-1] + [extra] + lines[-1:])
        with self.assertRaises(ValueError):
            shadow.parse(lines[:2] + lines[3:])
        with self.assertRaises(ValueError):
            shadow.parse([lines[11]] + lines)

    def test_shadow_lineup_cannot_be_a_roster_score(self):
        result = run_fixture("shadow")
        self.assertTrue(result["completed"])
        self.assertIsNone(result["winning_roster"])
        self.assertEqual(result["heroes"][2], "npc_dota_hero_axe")


class AuditTest(unittest.TestCase):
    def test_full_report_and_archive_integrity(self):
        game = run_fixture("shadow")
        game["draft_sha256"] = "draft"
        with TemporaryDirectory() as root, patch.object(shadow.match, "summarize", return_value=game):
            d = Path(root)
            (d / "result.json").write_text(json.dumps(game))
            (d / "stdout.log").write_text("\n".join(fixture()))
            (d / "shadow.log").write_text("")
            (d / "numbers.tsv").write_text("table")
            (d / "vscripts/bots").mkdir(parents=True)
            (d / "vscripts/bots/mind_shadow.lua").write_text("test")
            with patch.object(
                shadow.subprocess,
                "check_output",
                side_effect=[b"123", b"2 cast 10.000 5 275 275 0.3000 201 0\n"],
            ):
                report = shadow.report("trial", d)
            self.assertEqual(report["casts"]["summary"]["lethal"]["tp"], 1)
            self.assertEqual(report["warnings"], ["missing_actor"])
            self.assertFalse((d / "shadow.json").exists())
            with patch.object(shadow.subprocess, "check_output", return_value=b"124"):
                with self.assertRaisesRegex(ValueError, "wrong build"):
                    shadow.report("trial", d)
            (d / "result.json").write_text(json.dumps(dict(game, script_sha256="old")))
            with self.assertRaisesRegex(ValueError, "archived game mismatch"):
                shadow.report("trial", d)


class RiskTest(unittest.TestCase):
    def test_fixed_late_window_and_error_tradeoff(self):
        rows = [
            dict(time=t, distance=d, damage=loss, focus=focus, exposed=all_dps)
            for t, d, loss, focus, all_dps in [
                (1499, 500, 100, 0, 0),
                (1500, 625, 80, 0, 0),
                (1504, 626, 0, 0, 0),
                (1508, 800, 0, 0, 98),
                (1512, 450, 200, 100, 100),
            ]
        ]
        result = shadow.shadow_holdout.review(rows, shadow.confusion)
        self.assertEqual(result["current"]["n"], 4)
        self.assertEqual(result["gained_hits"], 1)
        self.assertEqual(result["extra_false_alerts"], 1)
        self.assertEqual(result["fewer_errors"], 0)

    def test_only_future_events_with_same_players_count(self):
        data = {key(RISK): RISK}
        reply = {key(RISK): (20.5, 95, ["90", "180", "1"])}
        hits = [
            shadow.Hit(t, a, b, "-", v, 100)
            for t, a, b, v in [
                (20.5, 5, 1, 99),
                (20.6, 8, 1, 40),
                (21, 1, 5, 27),
                (22, 4, 6, 80),
                (22.3, 2, 5, 0),
                (22.501, 2, 5, 99),
                (23.5, 9, 1, 10),
                (23.501, 9, 1, 90),
            ]
        ]
        result = shadow.risks(data, reply, hits, [], 30)
        self.assertEqual(result["summary"]["hp_lost_mean"], 50)
        self.assertEqual(result["summary"]["followed"]["fp"], 1)
        self.assertEqual(result["summary"]["focus_mae"], 40)
        self.assertEqual(result["summary"]["all_in_range_mae"], 130)
        valid = shadow.risks(data, reply, [shadow.Hit(22.5, 2, 5, "-", 1, 42)], [(22, 9, 1)], 30)
        self.assertEqual(valid["summary"]["followed"]["tp"], 1)
        self.assertEqual(valid["summary"]["deaths"], 1)

    def test_exclusions_are_explicit_and_per_hero(self):
        inputs, replies = {}, {}
        for a, start in [(1, 20), (2, 20), (1, 22), (1, 25), (1, 30), (1, 35), (1, 40)]:
            row = RISK.replace("1 risk 20", f"{a} risk {start}")
            inputs[key(row)] = row
            if start != 35:
                replies[key(row)] = (start + 0.1, 170 if start == 30 else 30, ["90", "180", "1"])
        result = shadow.risks(inputs, replies, [], [(25.05, 1, 5)], 41)
        self.assertEqual(result["excluded"], dict(overlap=1, stale=1, expired=1, no_reply=1, truncated=1))
        self.assertEqual(result["by_actor"], {"1": 1, "2": 1})
        self.assertEqual(result["summary"]["windows"], 2)


if __name__ == "__main__":
    unittest.main()
