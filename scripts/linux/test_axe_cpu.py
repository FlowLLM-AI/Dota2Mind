"""Adversarial checks for the multi-core trace, spell chain and runtime evidence."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from probe.axe_drill_report import GEAR, TALENTS, check, check_growth
from probe.axe_report import (
    audit,
    check_cpu,
    compare_guard,
    exposure_deadline,
    task_windows,
    thread_config,
)


def blink():
    return [
        "AXE_LIFE 1 0",
        "AXE_STATUS 1 0 -90.00 1 700 600 1 -",
        "AXE_IN 1.00 test 1 1 88 1 1 0 0 0 0 0 0 0 0 0 2 880 1000 55 700 80 0 0 0 505 0 0 0 1",
        "AXE_LATENCY test 1 1 23.0 110.0",
        "AXE_OUT test 1 1 blink sent",
        "AXE_CAST test 1 1 blink cooldown",
        "AXE_CHAIN test 1 1 sent",
        "AXE_CHAIN test 1 1 cooldown",
        "AXE_SCORE 3 1 0 1",
    ]


def replay(_):
    return ["test 1 1 blink"]


class CpuAuditTests(unittest.TestCase):
    def test_auto_budget_and_legacy_records(self):
        with TemporaryDirectory() as root:
            folder = Path(root)
            (folder / "threads").write_text("3")
            self.assertEqual(thread_config(folder), (3, "legacy", 4))
            (folder / "threads-requested").write_text("auto")
            (folder / "cpu-limit").write_text("8")
            self.assertEqual(thread_config(folder), (3, "auto", 8))
            (folder / "threads").write_text("8")
            self.assertEqual(thread_config(folder), (8, "auto", 8))
            (folder / "threads-requested").write_text("4")
            with self.assertRaises(ValueError):
                thread_config(folder)
            with self.assertRaises(ValueError):
                check_cpu(["AXE_POOL test 9 16384"], "test", 9, [], set())

    def test_live_results_require_identical_scores_and_identity(self):
        scores = ["test 1 1 blink 1 1240 38 36100"]
        logs = ["AXE_POOL test 2 16384", "AXE_CPU test 1 1 blink 1 1240 38 23000"]
        cpu = check_cpu(logs, "test", 2, scores, {1})
        self.assertEqual(cpu["risk_us"]["p95"], 23.0)
        self.assertEqual(
            check_cpu(logs, "test", 2, scores, {1}, 1)["trace"]["hold"], 1240
        )
        for bad in [
            logs[:1],
            logs + logs[1:],
            logs[1:],
            [logs[0], logs[1].replace("38", "39")],
            [logs[0], logs[1].replace("blink", "fight")],
        ]:
            with self.assertRaises(ValueError):
                check_cpu(bad, "test", 2, scores, {1})

    def test_match_warnings_are_separate_from_axe_receipts(self):
        rows = blink() + [
            "'WasRecentlyDamagedByAnyHero' called on an entity that is not a teammate!"
        ]
        data = audit(rows, "test", replay)
        self.assertEqual(
            data["teammate_only_warnings"], {"WasRecentlyDamagedByAnyHero": 1}
        )
        self.assertEqual(data["verified"], 1)

    def test_blink_and_cancelled_followup(self):
        rows = blink()
        data = audit(rows, "test", replay, 1)
        self.assertEqual(data["trace"]["chain"], "cooldown")
        self.assertEqual(data["wall_ms"]["p95"], 23)
        self.assertEqual(data["trace"]["observation"]["nearest"], 700)
        cancelled = rows[:6] + ["AXE_CHAIN test 1 1 cancelled"] + rows[8:]
        self.assertEqual(
            audit(cancelled, "test", replay)["blink_followup"], {"cancelled": 1}
        )
        for bad in [
            rows[:3] + rows[4:],
            rows[:5] + rows[6:],
            rows[:6] + rows[7:],
            rows[:7] + rows[6:],
            rows[:7] + ["AXE_CHAIN test 2 1 cooldown"] + rows[8:],
            rows[:3] + ["AXE_LATENCY test 1 1 351 50"] + rows[4:],
            rows[:4] + ["AXE_FORECAST test 1 1"] + rows[4:],
        ]:
            with self.assertRaises(ValueError):
                audit(bad, "test", replay)

    def test_inventory_boundary_is_at_request_and_cannot_split_a_chain(self):
        rows = blink()
        rows.insert(3, "AXE_STATUS 1 1 1.01 12 880 120 0 item_blink")
        rows[-1:-1] = [
            "AXE_IN 2.00 test 1 2 88 1 1 0 0 0 0 0 0 0 0 0 2 880 1000 55 700 80 0 0 0 505 0 0 0 0",
            "AXE_LATENCY test 1 2 30 60",
            "AXE_OUT test 1 2 back unsafe",
        ]

        def choices(_):
            return ["test 1 1 blink", "test 1 2 back"]

        self.assertNotIn("task_windows", audit(rows, "test", choices))
        windows = audit(rows, "test", choices, tasks=True)["task_windows"]
        early, late = windows["blink_unseen"], windows["blink_seen"]
        self.assertEqual(early["submitted"], {"initiate": 1})
        self.assertEqual(early["chains"], {"cooldown": 1})
        self.assertEqual(early["blink_offers"], 1)
        self.assertEqual(early["blink_outcomes"], {"blink/sent": 1})
        self.assertEqual(
            early["blink_samples"],
            [
                dict(
                    seq=1,
                    outcome="blink/sent",
                    nearest=700,
                    wall_ms=23,
                    game_ms=110,
                    chain="cooldown",
                )
            ],
        )
        self.assertEqual(late["first_seq"], 2)
        self.assertEqual(late["blink_offers"], 0)
        self.assertFalse(late["submitted"])
        self.assertEqual(late["vetoes"], {"unsafe": 1})

    def test_offers_can_be_preempted_rejected_or_interrupted(self):
        rows = [blink()[2].split(" ", 2)[-1]] * 3
        orders = {1: ("mail", "sent"), 2: ("blink", "changed")}
        late = task_windows(rows, orders, {}, 0, {})["blink_seen"]
        self.assertEqual(late["blink_offers"], 3)
        self.assertEqual(
            late["blink_outcomes"], {"mail/sent": 1, "blink/changed": 1, "no_reply": 1}
        )

    def test_legacy_missing_and_distinct_order_groups(self):
        rows = ["test 1 1 " + "0 " * 12] * 4
        orders = {1: ("last", "sent"), 3: ("heal", "sent"), 4: ("mail", "sent")}
        windows = task_windows(rows, orders, {}, None, {})
        self.assertNotIn("blink_seen", windows)
        early = windows["blink_unseen"]
        self.assertIsNone(early["blink_offers"])
        self.assertEqual(early["submitted"], {"farm": 1, "retreat": 1, "other": 1})
        self.assertEqual(early["missing_reply"], 1)

    def test_wave_protocol_and_recovery_clock(self):
        rows = blink()
        rows[2] = rows[2].replace(" 2 880", " 3 880") + " 0"
        data = audit(rows, "test", replay, 1)
        self.assertEqual(data["trace"]["observation"]["wave"], 0)
        self.assertEqual(data["recovery_starts"], 0)
        rows[2] = rows[2].replace("88 1 1 0", "88 1 1 1")
        rows[8:8] = [
            "AXE_IN 2.50 test 1 2 90 0 0 0 0 0 0 0 0 0 0 0 3 900 1000 55 1200 0 0 0 1 0 0 0 0 0 1",
            "AXE_LATENCY test 1 2 30 60",
            "AXE_OUT test 1 2 wave sent",
        ]
        data = audit(rows, "test", lambda _: ["test 1 1 blink", "test 1 2 wave"])
        self.assertEqual(data["recovery_starts"], 1)
        self.assertEqual(data["recovery_game_seconds"], 1.5)

    def test_guard_windows_and_historical_replay(self):
        contact = (
            "test 1 2 90 1 0 0 0 0 0 0 0 0 0 0 2 900 1000 55 650 80 0 0 0 0 0 0 0 0"
        )
        clear = contact.replace("90 1 0", "90 0 0").replace("650", "1200")
        rows = [
            clear.replace("1 2 ", "1 1 "),
            contact,
            clear.replace("1 2 ", "1 3 "),
            clear.replace("1 2 ", "1 4 "),
            contact.replace("1 2 ", "1 5 "),
            clear.replace("1 2 ", "2 6 "),
        ]
        times = [-90, 720, 722.499, 722.500, 723, 724]
        baseline = [" ".join(row.split()[:3] + ["lane"]) for row in rows]

        def projected(variants):
            self.assertEqual([r.split()[-1] for r in variants], list("011010"))
            self.assertTrue(
                all(v.split()[15] == "4" and v.split()[-2] == "0" for v in variants)
            )
            return [
                s.replace("lane", "back") if v.endswith("1") else s
                for s, v in zip(baseline, variants)
            ]

        result = compare_guard(
            rows,
            times,
            baseline,
            {2: ("lane", "sent"), 3: ("lane", "blocked")},
            [dict(last_seq=5, last_allies=0), dict(last_seq=6, last_allies=0)],
            projected,
        )
        self.assertFalse(result["live_guard"])
        self.assertEqual(result["isolated_deaths"][0]["first_visible_enemy_seq"], 2)
        self.assertIsNone(result["isolated_deaths"][1]["first_visible_enemy_seq"])
        self.assertIsNone(result["isolated_deaths"][0]["retreat_lead_seconds"])
        self.assertEqual(result["changed_to_back"], {"lane": 3})
        self.assertEqual(result["changed_with_live_sent"], {"lane": 1})
        self.assertEqual(
            [d["changed"] for d in result["isolated_deaths"]], [[2, 3, 5], []]
        )
        self.assertEqual(exposure_deadline(contact.split()[3:], 719999, -1), -1)
        with self.assertRaisesRegex(ValueError, "guard key"):
            compare_guard(rows, times, baseline, {}, [], lambda _: baseline[::-1])

    def test_guard_windows_distinguish_walk_orders_from_successful_escape(self):
        rows = [
            "test 1 %d 88 0 0 0 0 0 0 0 0 0 0 0 2 880 1000 55 1200 0 0 0 0 0 0 0 0 0"
            % i
            for i in range(1, 6)
        ]
        actions = ["back", "back", "heal", "lane", "farm"]
        replayed = [f"test 1 {i} {a}" for i, a in enumerate(actions, 1)]
        receipts = {
            i: (a, "blocked" if i == 2 else "sent") for i, a in enumerate(actions, 1)
        }
        result = compare_guard(
            rows,
            [720, 722, 723, 727, 731],
            replayed,
            receipts,
            [dict(last_seq=5, last_allies=0)],
            lambda _: replayed,
        )
        (window,) = result["isolated_deaths"]
        self.assertEqual(window["retreat_lead_seconds"], 8)
        self.assertEqual(window["first_retreat_sent_seq"], 3)
        self.assertEqual(window["resumed_orders"], [4, 5])

    def test_live_guard_is_recomputed_from_requests(self):
        rows = blink()[:2] + [
            "AXE_IN 720.00 test 1 1 88 1 0 0 0 0 0 0 0 0 0 0 4 880 1000 55 700 80 0 0 0 505 0 0 0 0 0 1",
            "AXE_LATENCY test 1 1 23.0 110.0",
            "AXE_OUT test 1 1 back sent",
            "AXE_SCORE 3 1 0 1",
        ]

        def replay_flags(inputs):
            return ["test 1 1 back" if inputs[0].endswith("0 1") else "test 1 1 lane"]

        data = audit(rows, "test", replay_flags, 1, compare=True)
        self.assertEqual(data["trace"]["observation"]["recently_exposed"], 1)
        self.assertTrue(data["guard_comparison"]["live_guard"])
        self.assertEqual(data["guard_comparison"]["changed_to_back"], {"lane": 1})
        for invalid in ("0", "2"):
            changed = rows.copy()
            changed[2] = changed[2][:-1] + invalid
            with self.assertRaisesRegex(ValueError, "exposure window"):
                audit(changed, "test", replay_flags)

    def test_growth_requires_orders_and_server_state(self):
        shop = dict(growth=True, orders=["item_blink"], build=1, late_cost=6875)
        state = f"MIND_GROW state 16 25 9500 0 385 {','.join(TALENTS)} {','.join(GEAR)}"
        rows = [
            "MIND_GROW setup",
            "AXE_BUY 1 item_blink",
            *(f"AXE_LEVEL 1 {name} 0" for name in TALENTS),
            *(
                f"MIND_GROW state {i} {5 + 5 * i} 12000 0 315 {','.join(TALENTS[:i])} -"
                for i in range(1, 4)
            ),
            state,
            "MIND_AXE_DRILL_END ok",
        ]
        self.assertEqual(check_growth(rows, shop)["radius"], 385)
        for bad in (
            rows[1:],
            rows[:-1],
            rows[:1] + rows[2:],
            rows[:2] + rows[3:],
            rows[:2] + rows[1:],
            rows[:-2] + rows[-1:],
            rows[:-3] + rows[-2:],
            rows + ["Script Runtime Error"],
        ):
            with self.assertRaises(ValueError):
                check_growth(bad, shop)
        for old, new in [
            ("385", "315"),
            ("item_basher", "item_quelling_blade"),
            ("special_bonus_strength_15", "other"),
            (" 0 ", " 1 "),
        ]:
            with self.assertRaises(ValueError):
                check_growth(rows[:-2] + [state.replace(old, new), rows[-1]], shop)

    def test_drill_requires_server_witness(self):
        rows = [
            "MIND_DRILL setup",
            *blink()[4:8],
            "MIND_DRILL taunted 1.1",
            "AXE_OUT test 1 2 mail sent",
            "MIND_DRILL reflecting 1.5",
            "MIND_DRILL threshold 1.5",
            "AXE_OUT test 1 3 blade sent",
            "MIND_DRILL blade 2.5",
            "MIND_AXE_DRILL_END ok",
        ]
        self.assertEqual(check(rows)["blade"], 2.5)
        for event in (
            "MIND_DRILL taunted 1.1",
            "MIND_DRILL reflecting 1.5",
            "MIND_DRILL blade 2.5",
            "AXE_CHAIN test 1 1 sent",
            "MIND_AXE_DRILL_END ok",
        ):
            with self.assertRaises(ValueError):
                check([s for s in rows if s != event])
