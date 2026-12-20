"""Replay the isolated Axe action experiment. Counts and movement are independent."""
import math
import sys
from collections import namedtuple

# Expected waypoints visited, and whether Call should take effect.
EXPECTED = {
    "base": ("AB", False), "normal": ("CB", False), "push": ("CAB", False),
    "queue": ("ABC", False), "clear": ("A", False), "stop": ("-", False),
    "cast_base": ("-", True), "cast_clear": ("-", True), "cast_stop": ("-", False),
    "cast_normal": ("C", True), "cast_push": ("C", True), "cast_queue": ("C", True),
    "cast_late": ("-", True), "cast_escape": ("C", False),
    "pending_base": ("A", True), "pending_normal": ("C", True),
    "pending_clear": ("A", False), "pending_stop": ("-", False),
    "pending_escape": ("C", False),
}
POINTS = {"A": (-5500, -6000), "B": (-6200, -5300), "C": (-6800, -6000)}
Frame = namedtuple("Frame", "event time x y action queue phase casting armor cd mana")


def distance(row, point):
    return math.hypot(row.x - point[0], row.y - point[1])


def route(rows):
    visited = []
    for row in rows:
        for label, point in POINTS.items():
            if distance(row, point) <= 110 and (not visited or label != visited[-1]):
                visited.append(label)
    return "".join(visited) or "-"


def parse(line):
    _, name, event, t, x, y, action, queue, phase, casting, armor, cd, mana = line.split()
    if any(flag not in ("0", "1") for flag in (phase, casting, armor)):
        raise ValueError("bad flags")
    row = Frame(event, float(t), float(x), float(y), int(action), queue,
                int(phase), int(casting), int(armor), float(cd), float(mana))
    if not all(math.isfinite(v) for v in (row.time, row.x, row.y, row.cd, row.mana)):
        raise ValueError("non-finite sample")
    return name, row


def check(name, rows):
    marks = [r for r in rows if r.event != "tick"]
    if [r.event for r in marks] != ["start", "sent", "before", "after", "end"]:
        return name + " incomplete", False
    start, sent, before, after, end = marks
    path = route(rows)
    cast = name.startswith("cast_")
    post = rows[rows.index(after):]
    effects = [r for r in rows if r.armor and r.cd > 0]
    fired = bool(effects) and any(r.phase for r in rows)
    quiet = all(not r.armor and r.cd == 0 for r in rows)
    result = "fired" if fired else "quiet" if quiet else "uncertain"
    line = (f"{name:15} {before.queue:8} {after.queue:10} {path:4} {result:9} "
            f"{before.phase}->{after.phase} {before.mana:.0f}->{min(r.mana for r in rows):.0f}")
    if (start != rows[0] or end != rows[-1] or start.time != sent.time or
            before.time != after.time or end.time - start.time < (4 if cast else 14) - 0.002 or
            any(not 0 <= b.time - a.time <= 0.25 for a, b in zip(rows, rows[1:])) or
            distance(start, (-6200, -6000)) > 100 or start.queue != "-" or start.action != 1 or
            start.cd != 0 or start.phase or start.armor or end.queue != "-" or end.phase):
        return line + " invalid trace", False
    if name == "cast_late":
        valid = before.cd > 0 and before.armor and after.armor and end.cd > 0
    elif cast:
        valid = before.phase and before.cd == 0 and not before.armor and before.action == 6
    else:
        expected = "11,6" if name.startswith("pending_") else "11,5"
        valid = (before.action == 2 and before.queue == expected and not before.phase
                 and 0.39 <= before.time - start.time <= 0.5)
    if name in ("base", "normal", "push", "queue"):
        valid = valid and any(r.action == 11 for r in post) and any(r.action == 5 for r in post)
    if name.startswith("pending_") and fired:
        target = POINTS["C" if name == "pending_normal" else "A"]
        valid = valid and distance(effects[0], target) <= 110 and effects[0].time > after.time
    if name in ("cast_normal", "cast_push", "cast_queue"):
        valid = valid and fired and distance(effects[0], (start.x, start.y)) < 60
    if name in ("cast_stop", "cast_escape"):
        valid = valid and not any(r.phase or r.casting for r in post)
    if name.endswith(("stop", "clear", "escape")):
        valid = valid and all(r.queue == "-" for r in post[1:])
    if name.endswith("stop") or name in ("cast_base", "cast_clear", "cast_late"):
        valid = valid and all(distance(r, (before.x, before.y)) < 60 for r in post)
    expected_path, expect_cast = EXPECTED[name]
    if expected_path != "-":
        valid = valid and distance(end, POINTS[expected_path[-1]]) <= 110
    return line, bool(valid and path == expected_path and (fired if expect_cast else quiet))


def analyze(lines):
    trials = {name: [] for name in EXPECTED}
    active = actor = done = False
    problems = []
    for line in lines:
        if any(marker in line for marker in (
                "Script Runtime Error", "Script Compile Error", "MIND_ERROR", "FATAL ERROR",
                "rror loading script", "currently running bot or its minions",
                "cannot be seen", "tried to execute invalid order")):
            problems.append(line.strip()[:160])
        if "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS" in line:
            active = True
        if line.startswith("MIND_ACTOR "):
            if actor or not active or line.strip() != "MIND_ACTOR 2 axe 2 11 5":
                problems.append("Unexpected actor or action constants")
            actor = True
        if line.startswith("MIND_ACTIONS_END "):
            if done or line.strip() != "MIND_ACTIONS_END ok":
                problems.append(line.strip())
            done = True
        if line.startswith("MIND_ACTION "):
            try:
                if not actor or done:
                    raise ValueError("outside test")
                name, row = parse(line)
                trials[name].append(row)
            except (ValueError, KeyError):
                problems.append("Invalid row: " + line.strip()[:160])
    if not (active and actor and done):
        problems.append("Missing match, actor or completion marker")
    report = ["case            before   after      path Call      phase mana_before->min"]
    for name, rows in trials.items():
        summary, ok = check(name, rows)
        report.append(summary + (" ok" if ok else " FAILED"))
        if not ok:
            problems.append(name)
    return report, problems


if __name__ == "__main__":
    with open(sys.argv[1], errors="replace") as log:
        report, problems = analyze(log)
    print(*report, sep="\n")
    print(f"Trials {len(EXPECTED)}, problems {len(problems)}", *problems[:10], sep="\n")
    sys.exit(1 if problems else 0)
