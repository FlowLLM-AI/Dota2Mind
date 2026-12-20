"""Offline fixtures for cross-team isolation, time limits and replay."""
import unittest

from team_report import HEROES, Sample, plan, read_game, verify


def fixture():
    game = ["DOTA_GAMERULES_STATE_GAME_IN_PROGRESS"]
    service = ["ready run"]
    for i, hero in enumerate(HEROES):
        team = 2 + i // 5
        game.append(f"MIND_TEAM_START {team} {i} npc_dota_hero_{hero} 0")
        game.append(f"MIND_TS {team} {i} 1 0 0 1 {i} 0 0")
        service.append(f"apply {team} {i} 1 1")
    for i in range(10):
        team, anchor = 2 + i // 5, 5 * (i // 5)
        game.append(f"MIND_TR {team} {i} 1 0.02 1 0 0 {1 << anchor} {anchor} {anchor} 0 1")
        game.append(f"MIND_TEAM_END {team} {i} 1 1.0")
    return game, service


def replay(game, service):
    sent, received, _, peak = read_game(game, 5, 1)
    return peak, verify(iter(service), "run", sent, received)


class TeamTests(unittest.TestCase):
    def test_concurrent_replies(self):
        peak, (lags, readers, stale) = replay(*fixture())
        self.assertEqual((peak, lags, stale), (10, [20] * 10, 0))
        self.assertEqual(set(readers[2, 1]), set(range(5)))
        self.assertEqual(set(readers[3, 1]), set(range(5, 10)))

    def test_reject_mixups_and_lost_messages(self):
        game, service = fixture()
        for bad in (game[:-1], game + game[-1:], game + ["MIND_ERROR team timeout"],
                    [s.replace("MIND_TR 2 0", "MIND_TR 3 0") for s in game],
                    [s.replace(" 32 5 5 0 1", " 1 0 0 0 1") for s in game],
                    [s.replace("0.02", "0.22") for s in game]):
            with self.assertRaises(ValueError):
                replay(bad, service)
        for bad in (service[1:], service[:-1], service + service[-1:],
                    [s.replace("apply 2 1", "apply 3 1") for s in service]):
            with self.assertRaises(ValueError):
                replay(game, bad)

    def test_expiry_death_and_ties(self):
        slots = {i: Sample(i, 0, ms, alive, i, 0, 0)
                 for i, (ms, alive) in enumerate([(0, 1), (1, 1), (251, 0), (251, 1)])}
        self.assertEqual(plan(slots, 9), (9, 251, 1, 10, 1, 1, 0))
        self.assertEqual(plan({2: slots[2]}, 10), (10, 251, 251, 0, -1, 0, 0))


if __name__ == "__main__":
    unittest.main()
