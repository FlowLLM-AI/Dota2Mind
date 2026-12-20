"""Cross-check the local Rust decisions against the actual Axe/Lycan match."""
from collections import Counter, namedtuple
import math
from pathlib import Path
import sys

CASES = ("duplicate", "expired", "reorder", "revoked", "offline", "recovery")
Row = namedtuple("Row", "event seq value t real age x y distance blink call phase armor taunt queued")
HOME, BACK = (-2250, 1350), (-2580, 1800)


def parse(line):
    (_, ident, case, event, seq, value, t, real, age, x, y, d, blink, call,
     phase, armor, taunt, queued) = line.split()
    numbers = [float(n) for n in (t, real, age, x, y, d, blink, call)]
    if (ident != str(CASES.index(case) + 1) or not all(map(math.isfinite, numbers))
            or any(v not in ("0", "1") for v in (phase, armor, taunt)) or int(queued) < 0):
        raise ValueError("invalid row")
    return case, Row(event, int(seq), value, *numbers, int(phase), int(armor), int(taunt), int(queued))


def distance(row, point):
    return math.hypot(row.x - point[0], row.y - point[1])


# For each case: sent sequence numbers, expected response handling and orders.
SCENARIOS = {
    "duplicate": ([1, 1], ["accepted", "duplicate"], ["blink", "landed", "call"]),
    "expired": ([2], ["expired"], ["timeout", "escape"]),
    "reorder": ([3, 4], ["accepted", "older"], ["ordered", "escape"]),
    "revoked": ([5, 6], ["accepted", "revoked"], ["blink", "landed", "emergency", "escape"]),
    "offline": ([7], ["transport"], ["fallback", "escape"]),
    "recovery": ([8], ["accepted"], ["blink", "landed", "call"]),
}
RESPONSES = {"accepted", "duplicate", "expired", "older", "revoked", "transport"}


def check(case, rows):
    seqs, expected, orders = SCENARIOS[case]
    sent = [r for r in rows if r.event == "send"]
    replies = [r for r in rows if r.event in RESPONSES]
    actions = [r for r in rows if r.event not in RESPONSES and r.event not in ("send", "tick")]
    if ([r.seq for r in sent] != seqs or [r.event for r in replies] != expected
            or [r.event for r in actions] != ["start"] + orders + ["end"]):
        raise ValueError("missing, duplicate or unexpected events")
    start, end = rows[0], rows[-1]
    if (start.event != "start" or end.event != "end" or end.t - start.t < 5.999
            or invalid_samples(rows) or distance(start, HOME) > 101 or start.blink or start.call
            or start.phase or start.armor or start.taunt or end.queued):
        raise ValueError("incomplete or invalid trace")
    if any(r.value != ("danger" if r.seq == 4 else "safe") or not 600 <= r.distance <= 1050
           or r.blink or r.call for r in sent):
        raise ValueError("invalid observation")
    times = {r.seq: r.real for r in reversed(sent)}
    for response, seq in zip(replies, reversed(seqs) if case == "reorder" else seqs):
        intent = "retreat" if seq == 4 else "bad" if seq == 7 else "initiate"
        age = (response.real - times[seq]) * 1000
        if (response.seq != seq or response.value != intent or age < 0 or abs(age - response.age) > 5
                or (seq != 7 and (age >= 150) != (seq == 2))):
            raise ValueError(f"wrong intent, sequence or age for seq {seq}")
    marks = {r.event: r for r in rows}
    if "accepted" in marks:
        first = actions[1]
        if first.real < marks["accepted"].real or first.seq != marks["accepted"].seq:
            raise ValueError("action without accepted intent")
    if "blink" in marks:
        blink, landed = marks["blink"], marks["landed"]
        if (blink.blink or landed.blink <= 0 or distance(landed, (blink.x, blink.y)) <= 500
                or not 0 <= landed.distance <= 315 or not 0 < landed.t - blink.t < 1
                or blink.real - times[blink.seq] >= 0.150):
            raise ValueError("invalid blink")
    elif any(r.blink for r in rows):
        raise ValueError("unexpected blink")
    if "call" in marks:
        call = marks["call"]
        effects = [r for r in rows if r.call > 0 and r.armor and r.taunt and r.distance >= 0]
        if (call.seq != blink.seq or call.real - times[blink.seq] >= 0.150
                or not 0 <= call.distance <= 315 or not effects
                or not any(call.t < r.t < effects[0].t and r.phase for r in rows)):
            raise ValueError("late cast or unconfirmed taunt")
    elif any(r.phase or r.call or r.armor or r.taunt for r in rows):
        raise ValueError("unexpected cast")
    if "escape" in marks:
        retreat = marks["escape"]
        if distance(end, HOME if case == "revoked" else BACK) > 110:
            raise ValueError("failed to retreat")
        if case == "offline":
            if retreat.real < replies[0].real or retreat.real - times[7] >= 0.150:
                raise ValueError("disconnect fallback not observed within TTL")
        elif retreat.real >= replies[-1].real:
            raise ValueError("late reply did not follow retreat")
        if case == "expired" and not 0.149 <= retreat.real - times[2] < 0.350:
            raise ValueError("timeout did not drive local retreat")
    ms = ",".join(f"{r.seq}={r.age:.2f}" for r in replies)
    return f"{case:10} {ms:24} {' '.join(orders)}"


def invalid_samples(rows):
    return (any(not 0 <= b.t - a.t <= 0.25 or b.real < a.real for a, b in zip(rows, rows[1:]))
            or any(r.call < 0 or r.blink < 0 for r in rows))


def check_server(lines, run, rows):
    expected = Counter()
    for i, case in enumerate(CASES, 1):
        for r in rows[case]:
            if r.event == "send":
                intent = "retreat" if r.value == "danger" else "initiate"
                expected["request", r.seq, i, intent] += 1
                if r.seq != 7:
                    delay = {2: 350, 3: 70, 6: 70}.get(r.seq, 0)
                    expected["reply", r.seq, i, intent, delay] += 1
    actual = Counter()
    pids, disconnected = [], False
    for line in lines:
        f = line.split()
        if len(f) == 3 and f[:2] == ["ready", run] and len(pids) == int(disconnected):
            pids.append(int(f[2]))
        elif f == ["disconnect", "7"] and len(pids) == 1 and not disconnected:
            disconnected = True
        elif len(f) == 5 and f[0] in ("request", "reply"):
            seq, plan = int(f[1]), int(f[2])
            if len(pids) != (2 if seq == 8 else 1) or disconnected != (seq == 8):
                raise ValueError("wrong service generation")
            if f[0] == "request":
                if not any(r.event == "send" and r.seq == seq and abs(r.distance - int(f[3])) <= 1
                           for r in rows[CASES[plan - 1]]):
                    raise ValueError("distance mismatch")
                actual["request", seq, plan, f[4]] += 1
            else:
                actual["reply", seq, plan, f[3], int(f[4])] += 1
        else:
            raise ValueError("unexpected Rust log: " + line[:120])
    if actual != expected or len(set(pids)) != 2 or not disconnected:
        raise ValueError("missing request, response or restart")


def analyze(lines, service, run):
    rows = {case: [] for case in CASES}
    problems, report = [], ["case       seq=age_ms               orders"]
    setup = active = done = False
    last = 0
    for line in lines:
        if any(marker in line for marker in ("Script Runtime Error", "Script Compile Error",
                "FATAL ERROR", "MIND_ERROR", "rror loading script", "tried to execute invalid order",
                "currently running bot or its minions", "cannot be seen", "not a teammate")):
            problems.append(line.strip()[:150])
        if "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS" in line:
            active = True
        if line.startswith("MIND_BLINK_SETUP "):
            if setup or line.strip() != "MIND_BLINK_SETUP 2 axe 6 lycan item_blink":
                problems.append("wrong fixture")
            setup = True
        if line.startswith("MIND_DECISION_END "):
            if done or line.strip() != "MIND_DECISION_END ok":
                problems.append(line.strip())
            done = True
        if line.startswith("MIND_D "):
            try:
                case, r = parse(line)
                if not (active and setup) or done or CASES.index(case) < last:
                    raise ValueError("unexpected sample")
                last = CASES.index(case)
                rows[case].append(r)
            except ValueError:
                problems.append("bad row " + line.strip()[:140])
    if not (active and setup and done):
        problems.append("missing match, fixture or completion marker")
    for case in CASES:
        try:
            report.append(check(case, rows[case]))
        except ValueError as exc:
            problems.append(f"{case}: {exc}")
    try:
        check_server(service, run, rows)
    except (ValueError, IndexError) as exc:
        problems.append(f"Rust: {exc}")
    return report, problems


if __name__ == "__main__":
    log = Path(sys.argv[1]).resolve()
    with log.open(errors="replace") as lines, log.with_name("decision.log").open() as service:
        report, problems = analyze(lines, service, log.parent.name)
    print(*report, sep="\n")
    print(f"Trials {len(CASES)}, problems {len(problems)}", *problems[:10], sep="\n")
    sys.exit(1 if problems else 0)
