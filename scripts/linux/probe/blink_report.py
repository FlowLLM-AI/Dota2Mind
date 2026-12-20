"""Validate Axe's Blink/Call trials from callback events and game observations."""
import math
import sys
from collections import namedtuple

CASES = ("before", "landed", "windup", "hit", "late", "unsafe")
Row = namedtuple("Row", "source event t x y distance blink call phase armor taunt queued near radius")
HOME = (-2250, 1350)
BACK = (-2580, 1800)


def parse(line):
    (_, ident, case, source, event, t, x, y, distance, blink, call,
     phase, armor, taunt, queued, near, radius) = line.split()
    if ident != str(CASES.index(case) + 1) or source not in ("mode", "item", "ability"):
        raise ValueError(line)
    values = [float(s) for s in (t, x, y, distance, blink, call)]
    if not all(math.isfinite(v) for v in values) or any(v not in ("0", "1") for v in (phase, armor, taunt)):
        raise ValueError(line)
    return case, Row(source, event, *values, int(phase), int(armor), int(taunt), int(queued), int(near), int(radius))


def dist(r, target):
    return math.hypot(r.x - target[0], r.y - target[1])


def check(case, rows):
    labels = [r.event for r in rows if r.event != "tick"]
    jumping = case != "before"
    escape = case != "hit"
    hit = case in ("hit", "late", "unsafe")
    expected = ["start"]
    if jumping:
        expected += ["reject_previous", "blink", "landed"]
    if case in ("windup", "hit", "late"):
        expected.append("call")
    if escape:
        expected += ["cancel", "stop", "escape", "stale_call" if case == "unsafe" else "reject_stale"]
    expected.append("end")
    # Mode selection runs on its own schedule. A competing move may arrive
    # before or after the jump, but must be rejected during the hit trial.
    if ([e for e in labels if e not in ("reject_move", "reject_duplicate")] != expected or
            labels.count("reject_duplicate") != int(jumping) or labels.count("reject_move") > 1
            or (case == "hit" and "reject_move" not in labels)):
        raise ValueError("wrong order or duplicate: " + ",".join(labels))
    marks = {r.event: r for r in rows}
    start, end = rows[0], rows[-1]
    if (start.event != "start" or end.event != "end" or not 5.999 <= end.t - start.t <= 6.2
            or any(not 0 <= b.t - a.t <= 0.25 for a, b in zip(rows, rows[1:]))
            or dist(start, HOME) > 101 or not 600 <= start.distance <= 1050
            or start.blink or start.call or start.phase or start.armor or start.taunt or end.queued):
        raise ValueError("incomplete trace or invalid initial/final state")
    sources = {"reject_duplicate": "item", "reject_move": "mode", "reject_stale": "item",
               "stale_call": "item", "cancel": "item" if case in ("windup", "late") else "mode"}
    if any(r.source != sources.get(r.event, "ability") or r.near not in (0, 1)
           or r.blink < 0 or r.call < 0 or not 0 < r.radius < 1600 or r.queued < 0 for r in rows):
        raise ValueError("bad callback or observation")
    lag = "-"
    if jumping:
        blink, landed = marks["blink"], marks["landed"]
        if (marks["reject_duplicate"].t < blink.t or blink.blink or landed.blink <= 0
                or not 0 <= landed.distance <= landed.radius
                or dist(landed, (blink.x, blink.y)) <= 500 or not 0 < landed.t - blink.t < 1):
            raise ValueError("jump not confirmed")
        seen = next((r for r in rows[rows.index(landed):] if r.near == 1), None)
        lag = f"{seen.t - landed.t:.3f}" if seen else "missing"
    elif any(r.blink or dist(r, HOME) > 650 for r in rows):
        raise ValueError("unexpected blink")

    effects = [r for r in rows if r.call > 0 and r.armor and r.taunt and r.distance >= 0]
    if "call" in marks and not 0 <= marks["call"].distance <= marks["call"].radius:
        raise ValueError("target not in range when ordered")
    if hit:
        order = marks["stale_call" if case == "unsafe" else "call"]
        if (not effects or not any(order.t < r.t < effects[0].t and r.phase for r in rows)
                or not end.call):
            raise ValueError("missing windup, cooldown or confirmed taunt")
    elif any(r.call or r.armor or r.taunt or (r.phase and case != "windup") for r in rows):
        raise ValueError("Call took effect despite cancellation")

    if escape:
        cancel, stop, move = marks["cancel"], marks["stop"], marks["escape"]
        replay = marks["stale_call" if case == "unsafe" else "reject_stale"]
        if not (0 <= stop.t - cancel.t <= 0.2 and stop.t == move.t < replay.t):
            raise ValueError("retreat or replay out of sequence")
        if case == "windup" and not (cancel.phase and stop.phase and
                                     not any(r.phase for r in rows[rows.index(move):])):
            raise ValueError("windup not interrupted")
        if case == "late" and not (cancel.call and cancel.taunt and move.taunt):
            raise ValueError("expected cancellation after effect")
    if case in ("hit", "unsafe"):
        if any(dist(r, (landed.x, landed.y)) > 120 for r in rows[rows.index(landed):]):
            raise ValueError("unexpected departure from landing site")
    elif dist(end, BACK if case == "before" else HOME) > 110:
        raise ValueError("failed to reach retreat point")
    return f"{case:8} {lag:8} {int(bool(effects))} {end.x:8.1f} {end.y:8.1f}"


def analyze(lines):
    rows = {case: [] for case in CASES}
    errors = []
    setup = done = active = False
    last_t, last_case = -1, 0
    for line in lines:
        if any(token in line for token in ("Script Runtime Error", "Script Compile Error",
                "FATAL ERROR", "MIND_ERROR", "rror loading script", "tried to execute invalid order",
                "currently running bot or its minions", "cannot be seen", "not a teammate")):
            errors.append(line.strip()[:150])
        if "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS" in line:
            active = True
        if line.startswith("MIND_BLINK_SETUP "):
            if setup or line.strip() != "MIND_BLINK_SETUP 2 axe 6 lycan item_blink":
                errors.append("unexpected fixture")
            setup = True
        if line.startswith("MIND_BLINK_END "):
            if done or line.strip() != "MIND_BLINK_END ok":
                errors.append(line.strip())
            done = True
        if line.startswith("MIND_B "):
            try:
                if not (active and setup) or done:
                    raise ValueError(line)
                case, row = parse(line)
                if row.t < last_t or CASES.index(case) < last_case:
                    raise ValueError("out-of-order trace")
                last_t, last_case = row.t, CASES.index(case)
                rows[case].append(row)
            except ValueError:
                errors.append("bad sample: " + line.strip()[:150])
    if not (active and setup and done):
        errors.append("missing match, fixture or completion marker")
    report = ["case     near_lag hit end_x    end_y"]
    for case in CASES:
        try:
            report.append(check(case, rows[case]))
        except ValueError as exc:
            errors.append(f"{case}: {exc}")
    return report, errors


if __name__ == "__main__":
    with open(sys.argv[1], errors="replace") as log:
        report, errors = analyze(log)
    print(*report, sep="\n")
    print(f"Trials {len(CASES)}, problems {len(errors)}", *errors[:10], sep="\n")
    sys.exit(1 if errors else 0)
