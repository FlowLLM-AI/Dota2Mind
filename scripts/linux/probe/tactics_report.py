"""Check live decisions and replay fixed-support alternatives on verified duo logs."""
from pathlib import Path
import math
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import duo_report as duo
from duo_report import require, one


def metadata_files(binary, folder):
    """Check the archived input even when replaying with a separately built scorer."""
    table = folder / "numbers.tsv"
    facts = folder / "vscripts/bots/facts.lua"
    bot = folder / "vscripts/bots/bot_generic.lua"
    if not table.exists() and not facts.exists():
        require(not bot.exists() or '"/facts"' not in bot.read_text(), "missing run metadata")
        return []  # Historical runs predating snapshot integration.
    require(table.is_file() and facts.is_file(), "incomplete run metadata")
    expected = subprocess.check_output([binary, "--facts", str(table)], timeout=10)
    require(facts.read_bytes() == expected, "run metadata differs from scorer")
    return ["numbers.tsv", "vscripts/bots/facts.lua"]


def replay(binary, inputs):
    body = "".join(f"{ready} {allowed}\n" for ready, allowed in inputs)
    lines = subprocess.check_output([binary, "--replay"], input=body.encode(), timeout=10).decode().splitlines()
    require(len(lines) == len(inputs), "missing replay")
    return lines


def historical(binary, lines, service, run):
    # Outcomes validate the evidence. Only ready observations feed the scorer.
    duo.analyze(lines, service, run)
    rows = [duo.parse(s) for s in lines if s.startswith("MIND_PAIR 1 ")]
    bane, axe = ([r for r in rows if r.player == i] for i in (1, 2))
    support = one(bane, "send", "ready")
    start = one(axe, "blink")
    require(support.cd == 0 and support.distance >= 0 and support.real < start.real
            and 600 <= start.distance <= 1050, "invalid historical snapshot")
    hit = one(axe, "send", "hit")
    damage = next(s.split() for s in lines if s.startswith("MIND_DUO_DAMAGE "))
    last = max(r.t for r in axe if r.taunt)
    inputs = [(round(support.cd * 1000) + delta, 1) for delta in (0, 2300, 4500)]
    scores = replay(binary, inputs)
    require([s.split()[-1] for s in scores] == ["blink", "hold", "stop"], "counterfactual mismatch")
    return [f"{run} observed: blink to Call {1000*(hit.t-start.t):.0f} ms, "
            f"Call to damage {1000*(float(damage[1])-hit.t):.0f} ms, "
            f"last taunt +{1000*(last-hit.t):.0f} ms, damage {damage[3]}",
            *["replay " + s for s in scores]]


def verify_scores(rows, service, sends):
    # Relate the exact input to the most recent Bane observation in Rust receive order.
    seen, traces = {}, []
    for i, line in enumerate(service):
        parts = line.split()
        if parts[0] == "decision" and parts[2] == "1" and parts[4] == '"ready"':
            plan = int(parts[1])
            seen[plan] = sends[plan, 1, int(parts[3])]
        if parts[0] != "score":
            continue
        plan, seq, now, sample, cd = map(int, parts[1:6])
        require(len(parts) == 19 and parts[6] == "v1" and plan in seen, "invalid trace")
        axe, bane = sends[plan, 2, seq], seen[plan]
        require(axe.value == "ready" and 600 <= axe.distance <= 1050 and not axe.blink and not axe.cd
                and bane.distance >= 0 and 0 <= now - sample <= 500
                and abs(sample - bane.t*1000) <= 1 and abs(cd - bane.cd*1000) <= 6
                and abs(now - axe.t*1000) <= 1, "foreign or stale observation")
        ready = max(0, cd - (now - sample))
        allowed = int(not any(t[0] == plan for t in traces))
        require([int(v) for v in parts[7:9]] == [ready, allowed], "wrong readiness or hold budget")
        require(service[i+1].split() == ["decision", str(plan), "2", str(seq), '"ready"', parts[-1], "0"],
                "score not used")
        traces.append((plan, seq, ready, allowed, " ".join(parts[6:])))
    require([(p, t.split()[-1]) for p, _, _, _, t in traces] ==
            [(1, "blink"), (2, "hold"), (2, "blink"), (3, "stop")], "missing score or wrong order")
    axe2 = [r for r in rows if r.player == 2 and r.plan == 2]
    hold = one(axe2, "hold")
    require(hold.seq == traces[1][1] and one(axe2, "read", "hold").real <= hold.real
            and sends[2, 2, traces[2][1]].t - hold.t >= 1.199
            and any(r.plan == 2 and r.player == 1 and r.value == "ready" and
                    hold.t < r.t <= sends[2, 2, traces[2][1]].t for r in sends.values()),
            "hold not followed by fresh observations")
    return traces


def retreat(rows):
    for actor, x, y in [(1, -2410, 700), (2, -2580, 1800)]:
        track = [r for r in rows if r.plan == 3 and r.player == actor]
        duo.check_trace(track, ["stop"], cooling=actor == 1)
        start, end = track[0], track[-1]
        stop, order = one(track, "stop"), one(track, "read", "stop")
        require(stop.value == "ordered" and stop.t == order.t
                and not any(r.phase or r.taunt or r.blink or (actor == 2 and r.cd)
                            or r.cd > start.cd for r in track)
                and math.hypot(end.x-x, end.y-y) < 110
                and math.hypot(end.x-start.x, end.y-start.y) > 300, "failed to retreat")


def live(binary, lines, service, run):
    rows, evidence = [], []
    active = False
    for line in lines:
        require(not any(e in line for e in duo.ERRORS), line.strip()[:160])
        if "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS" in line:
            active = True
        if line.startswith(("MIND_CD ", "MIND_DUO_", "MIND_BLINK_SETUP ", "MIND_TACTICS_")):
            evidence.append(line.strip())
        if line.startswith("MIND_PAIR "):
            require(active and len(evidence) >= 2 and len(evidence) < 7, "unexpected sample")
            rows.append(duo.parse(line))
    require(len(evidence) == 7 and set(evidence[:2]) == {"MIND_DUO_SETUP 1 bane",
            "MIND_BLINK_SETUP 2 axe 6 lycan item_blink"} and evidence[-1] == "MIND_TACTICS_END ok",
            "missing setup, damage, cooldown injection or completion")
    for i, t in [(1, 26), (2, 51)]:
        tag, number, when = evidence[2*i+1].split()
        require(tag == "MIND_CD" and int(number) == i and t <= float(when) < t+1, "wrong cooldown setup")
        require(evidence[2*i].startswith("MIND_DUO_DAMAGE ") and float(evidence[2*i].split()[3]) == 90,
                "unexpected damage")
    sends = duo.reconcile(rows, [s for s in service if not s.startswith("score ")], run, scoring=True)
    traces = verify_scores(rows, service, sends)
    require(replay(binary, [(r, a) for _, _, r, a, _ in traces]) == [t[-1] for t in traces],
            "Rust replay does not match live scores")
    results = [duo.check(i, rows, sends, evidence[i*2], None, scoring=True) for i in (1, 2)]
    retreat(rows)
    return [f"{run} {len(sends)} matched requests, 4 decisions reproduced",
            *[f"plan {p} seq {seq} {trace}" for p, seq, _, _, trace in traces],
            *results, "stop: no Blink, no cast, both retreated"]


def report(binary, folder):
    build = subprocess.check_output([binary, "--build"], timeout=10).decode().strip()
    require(build == (folder / "build-id").read_text().strip(), "build mismatch")
    mode = (folder / "lineup").read_text().strip()
    require(mode in ("tactics", "duo"), "expected tactics or duo")
    if mode == "tactics":
        metadata_files(binary, folder)
    lines = (folder / "stdout.log").read_text(errors="replace").splitlines()
    service = (folder / (mode+".log")).read_text().splitlines()
    return (live if mode == "tactics" else historical)(binary, lines, service, folder.name)


if __name__ == "__main__":
    try:
        if len(sys.argv) < 3:
            sys.exit("usage: tactics_report.py COMPILED_DUO RUN_DIR [RUN_DIR ...]")
        for directory in sys.argv[2:]:
            print(*report(str(Path(sys.argv[1]).resolve()), Path(directory).resolve()), sep="\n")
    except (OSError, ValueError, IndexError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(f"tactics failed: {exc}")
