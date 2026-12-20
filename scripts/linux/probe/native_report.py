"""Validate a native Bot API run. Count queries, not distinct enemies."""
import math
import sys
from collections import Counter

HEROES = ("antimage bane axe jakiro shadow_shaman "
          "kez lycan legion_commander mirana disruptor").split()
RADII = (1200, 1599, 1600)
GROUPS = ("ascending", "descending", "respawn", "unchanged", "observer_moved")
ERRORS = ("Script Runtime Error", "Script Compile Error", "MIND_ERROR", "FATAL ERROR",
          "rror loading script", "currently running bot or its minions", "cannot be seen")


def number(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(text)
    return value


def measure(cell, x, y):
    if cell == "-":
        return []
    readings = []
    for token in cell.split(","):
        if token in ("hidden", "null", "dead"):
            continue
        player, distance, ux, uy = token.split(":")
        d = number(distance)
        if not 0 <= int(player) < 10 or d < 0:
            raise ValueError(token)
        readings.append((d, math.hypot(x - number(ux), y - number(uy))))
    return readings


def groups(seq, respawn, previous, t, x, y, cell):
    yield "ascending" if seq % 2 else "descending"
    if respawn == "1":
        yield "respawn"
    elif previous and t - previous[1] <= 1.05:
        if (x, y) != previous[2:4]:
            yield "observer_moved"
        elif cell == previous[4]:
            yield "unchanged"


def analyze(lines):
    active = False
    last = {}
    stats = Counter()
    for line in lines:
        if any(message in line for message in ERRORS):
            stats["errors"] += 1
        if "tried to execute invalid order" in line:
            stats["rejected"] += 1
        if "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS" in line:
            active = True
        if not active or not line.startswith("MIND_NATIVE "):
            continue
        try:
            _, side, pid, name, seq, t, x, y, respawn, a, b, c, repeat = line.split()
            pid, seq, t = int(pid), int(seq), number(t)
            previous = last.get(pid)
            old_seq, old_t = previous[:2] if previous else (0, -math.inf)
            if (not 0 <= pid < 10 or int(side) != 2 + pid // 5 or
                    name != "npc_dota_hero_" + HEROES[pid] or
                    seq != old_seq + 1 or t <= old_t or respawn not in ("0", "1")):
                raise ValueError(line)
            x, y = number(x), number(y)
            samples = [measure(cell, x, y) for cell in (a, b, c, repeat)]
        except ValueError:
            stats["invalid"] += 1
            continue
        last[pid] = seq, t, x, y, a
        stats["rows"] += 1
        stats["respawn"] += respawn == "1"
        stats["repeat_diff"] += a != repeat
        stats["edge_diff"] += b != c
        for r, readings in zip(RADII, samples):
            if not readings:
                continue
            distances, xy = zip(*readings)
            stats[r, "visible"] += 1
            stats[r, "multi"] += len(readings) > 1
            stats[r, "farther"] += distances[0] > min(distances)
            stats[r, "outside"] += max(distances) > r
            stats[r, "xy_farther"] += xy[0] > min(xy)
            stats[r, "xy_outside"] += max(xy) > r
            stats[r, "disagree"] += any(abs(d - p) > 0.01 for d, p in readings)
            if r == 1200:
                for label in groups(seq, respawn, previous, t, x, y, a):
                    stats[label, "visible"] += 1
                    stats[label, "multi"] += len(readings) > 1
                    stats[label, "farther"] += distances[0] > min(distances)
                    stats[label, "outside"] += max(distances) > r
    stats["players"] = len(last)
    stats["ok"] = (len(last) == 10 and min(v[0] for v in last.values()) >= 2
                   and not stats["invalid"] and not stats["errors"]
                   and stats["ascending", "multi"] > 0 and stats["descending", "multi"] > 0)
    return stats


def report(s):
    print("Native players {players}/10, rows {rows}, invalid {invalid}, errors {errors}, "
          "rejected orders {rejected}.".format_map(s))
    print("Different 1599/1600: {edge_diff}, repeated 1200: {repeat_diff}. "
          "First live samples after death: {respawn}.".format_map(s))
    print("radius visible multi first_farther outside xy_first_farther xy_outside delta_gt_0.01")
    for r in RADII:
        print(r, *(s[r, key] for key in ("visible", "multi", "farther", "outside",
                                        "xy_farther", "xy_outside", "disagree")))
    print("1200_group visible multi first_farther outside")
    for label in GROUPS:
        print(label, *(s[label, key] for key in ("visible", "multi", "farther", "outside")))


if __name__ == "__main__":
    with open(sys.argv[1], errors="replace") as log:
        result = analyze(log)
    report(result)
    sys.exit(0 if result["ok"] else 1)
