"""Rebuild both teams from Lua samples in the exact order Rust applied them."""
import math
import sys
from collections import defaultdict, namedtuple
from pathlib import Path

HEROES = ("antimage bane axe jakiro shadow_shaman "
          "kez lycan legion_commander mirana disruptor").split()
Sample = namedtuple("Sample", "id sent ms alive x y game")
WARNINGS = ("MIND_ERROR", "Script Runtime Error", "Script Compile Error",
            "FATAL ERROR", "rror loading script", "currently running bot or its minions",
            "cannot be seen", "not a teammate")


def require(ok, why):
    if not ok:
        raise ValueError(why)


def plan(slots, rev):
    issued = max(s.ms for s in slots.values())
    live = [s for s in slots.values() if s.alive and issued - s.ms <= 250]
    if not live:
        return rev, issued, issued, 0, -1, 0, 0

    def cost(p):
        return sum((p.x - s.x)**2 + (p.y - s.y)**2 for s in live), p.id

    best = min(live, key=cost)
    mask = sum(1 << s.id for s in live)
    return rev, issued, min(s.ms for s in live), mask, best.id, best.x, best.y


def read_game(lines, hz, seconds):
    starts, ends, sent, received = {}, {}, {}, {}
    count, pending = defaultdict(int), set()
    active = False
    rejected = peak = 0
    for line in lines:
        require(not any(m in line for m in WARNINGS), line[:150])
        rejected += int("tried to execute invalid order" in line)
        if "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS" in line:
            active = True
        if not line.startswith("MIND_T"):
            continue
        tag, side, player, *values = line.split()
        bot = int(player)
        require(active and 0 <= bot < 10 and int(side) == 2 + bot // 5, "wrong side or clock")
        require(bot not in ends, "traffic after end")
        if tag == "MIND_TEAM_START":
            hero, start = values
            require(hero == "npc_dota_hero_" + HEROES[bot] and bot not in starts, "wrong roster")
            starts[bot] = float(start)
            continue
        require(bot in starts, "missing start")
        seq = int(values[0])
        key = bot, seq
        if tag == "MIND_TS":
            _, real, ms, alive, x, y, game = values
            count[bot] += 1
            require(seq == count[bot] and bot not in pending, "overlap or sequence gap")
            row = Sample(bot, float(real), int(ms), int(alive), int(x), int(y), float(game))
            require(row.alive in (0, 1) and -0.01 < row.sent * 1000 - row.ms < 1.01,
                    "bad sample")
            require(0 <= row.sent - starts[bot] < seconds + 0.001, "sample outside window")
            if seq > 1:
                require(row.sent >= received[bot, seq - 1][0], "in-flight overlap")
            pending.add(bot)
            peak = max(peak, len(pending))
            sent[key] = row
        elif tag == "MIND_TR":
            _, real, *data = values
            require(key in sent and bot in pending and key not in received, "unmatched reply")
            require(len(data) == 8 and data[-1] in ("0", "1"), "bad response")
            pending.remove(bot)
            received[key] = float(real), tuple(map(int, data[:-1])), int(data[-1])
        elif tag == "MIND_TEAM_END":
            require(seq == count[bot] and 0 < seq <= seconds * hz, "wrong request count")
            ends[bot] = float(values[1])
            require(ends[bot] - starts[bot] >= seconds - 0.001, "short sampling window")
        else:
            raise ValueError(tag)
    require(len(ends) == 10 and not pending and sent.keys() == received.keys(), "incomplete match")
    return sent, received, rejected, peak


def verify(lines, run, sent, received):
    require(next(lines, "").strip() == "ready " + run, "wrong match")
    latest, sent_seq = {2: {}, 3: {}}, {}
    current, applied, readers, latencies = {}, set(), defaultdict(dict), []
    stale = 0
    for line in lines:
        tag, team, bot, seq, rev = line.split()
        team, bot, seq, rev = map(int, (team, bot, seq, rev))
        key = bot, seq
        require(tag == "apply" and team == 2 + bot // 5 and key in sent and key not in applied,
                "duplicate, foreign or unknown input")
        applied.add(key)
        row = sent[key]
        slots = latest[team]
        previous = slots.get(bot)
        require(seq == sent_seq.get(bot, 0) + 1 and
                (not previous or row.ms >= previous.ms), "out-of-order sample")
        sent_seq[bot] = seq
        slots[bot] = row
        if team not in current or row.ms - current[team][1] >= 200:
            version = current[team][0] + 1 if team in current else 1
            current[team] = plan(slots, version)
        when, response, fresh = received[key]
        require(rev == current[team][0] and response == current[team], "snapshot mismatch")
        lag = (when - row.sent) * 1000
        age = when * 1000 - response[2]
        require(lag >= 0 and (lag <= 150.01 and age <= 500.01 if fresh
                              else lag >= 149.99 or age >= 499.99), "bad freshness flag")
        latencies.append(lag)
        group = readers[team, rev]
        if fresh:
            group.setdefault(bot, when * 1000 - response[1])
        else:
            stale += 1
    require(applied == sent.keys(), "missing Rust inputs")
    return sorted(latencies), readers, stale


def report(path):
    root = path.parent
    hz = int((root / "hz").read_text())
    require(hz in (5, 10, 20), "unexpected rate")
    seconds = 300
    with path.open(errors="replace") as log:
        sent, received, rejected, peak = read_game(log, hz, seconds)
    with (root / "team.log").open() as service:
        times, readers, stale = verify(service, root.name, sent, received)
    print(f"{hz} Hz x 10 x {seconds}s: {len(times)} matched, {seconds * hz * 10 - len(times)} skipped, "
          f"{stale} stale, {rejected} rejected game orders")
    print("p50/p95/p99/max ms:", *(round(times[math.ceil(len(times)*q) - 1], 2)
                                    for q in (0.5, 0.95, 0.99, 1)))
    full_times = sorted(max(group.values()) for group in readers.values() if len(group) == 5)
    require(full_times, "no shared revision")
    timely = sum(ms < 150 for ms in full_times)
    print(f"all five {len(full_times)}/{len(readers)}, within 150 ms {timely}/{len(readers)}, "
          f"peak in-flight {peak}, "
          f"fifth reader p95 {full_times[math.ceil(len(full_times) * 0.95) - 1]:.2f} ms")
    for team in (2, 3):
        groups = [ids for (side, _), ids in readers.items() if side == team]
        full = sum(len(ids) == 5 for ids in groups)
        print(f"team {team}: {full}/{len(groups)} revisions reached all five")
        require(full > 0, "no shared revision")
    require(len(times) > stale, "no usable replies")


if __name__ == "__main__":
    try:
        report(Path(sys.argv[1]).resolve())
    except (OSError, ValueError, KeyError, IndexError) as error:
        sys.exit(f"Team probe failed: {error}")
