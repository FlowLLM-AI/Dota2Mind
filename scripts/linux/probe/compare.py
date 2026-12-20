"""Matched Axe/Bane trials. The Rust scorer runs before the intervention."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from collections import namedtuple
import hashlib
import math
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from duo_report import ERRORS, check_trace, one, pair_messages, parse, require
from tactics_report import metadata_files, replay

Outcome = namedtuple("Outcome", "controlled total taken control_ms")
ARMS = ("now", "later", "retreat")
CASES = [(0, 1.1), (2300, 4.5), (2300, 1.1), (4500, 4.5), (1850, 1.1)]
LABELS = {"blink": "now", "hold": "later", "stop": "retreat"}


def scores(binary, arm, service, sends, decisions):
    latest, log, inputs, traces = {}, {}, [], []
    for line in service:
        fields = line.split()
        if fields[0] == "decision" and fields[2] == "1" and fields[4] == '"ready"':
            i = int(fields[1])
            latest[i] = sends[i, 1, int(fields[3])]
        if fields[0] != "score":
            continue
        i, seq, now, sample, cd = map(int, fields[1:6])
        axe, bane = sends[i, 2, seq], latest[i]
        require(axe.value == "ready" and 600 <= axe.distance <= 1050 and not axe.blink and not axe.cd
                and 0 <= now-sample <= 500 and abs(now-axe.t*1000) <= 1
                and abs(sample-bane.t*1000) <= 1 and abs(cd-bane.cd*1000) <= 6,
                "mismatched observation")
        first = i not in log
        order = {"now": "blink", "later": "hold" if first else "blink", "retreat": "stop"}[arm]
        require(decisions[i, 2, seq] == order, "intervention missing")
        if first:
            require(abs(now-(2+(i-1)*25)*1000) <= 1 and abs(cd-CASES[i-1][0]) <= 6,
                    "different initial time or cooldown")
        inputs.append((max(0, cd-(now-sample)), int(first)))
        traces.append(" ".join(fields[6:]))
        log.setdefault(i, []).append((seq, order, traces[-1]))
    require(set(log) == set(range(1, 6)) and replay(binary, inputs) == traces,
            "missing or inconsistent Rust scores")
    return log


def trial(i, arm, rows, marks, orders):
    cd, escape = CASES[i-1]
    t0 = 2+(i-1)*25
    bane, axe = ([r for r in rows if r.plan == i and r.player == actor] for actor in (1, 2))
    held = arm == "later"
    jump = arm == "now" or (held and escape > 1.2)
    casts = [r for r in bane if r.event == "sap"]
    check_trace(axe, (["hold"] if held else []) + (["blink", "call"] if jump else []) + ["stop"])
    check_trace(bane, (["sap"] if casts else []) + ["stop"], cooling=bool(cd))
    require(len(orders) == 1 + int(held and jump) and len(casts) <= int(jump), "wrong plan length")
    for seq, order, _ in orders:
        reply = one(axe, "read", order)
        require(reply.seq == seq, "wrong forced reply")
        if order != "stop":
            action = one(axe, order)
            require(reply.real <= action.real and action.seq == seq, "wrong order")
    if held and jump:
        require(one(axe, "blink").t-one(axe, "hold").t >= 1.199, "skipped hold")
    require(len(marks["BASE"]) == 3, "missing initial state")
    base = tuple(sorted(tuple(map(float, m)) for m in marks["BASE"]))
    require([v[1] for v in base] == [1, 2, 6] and all(len(v) == 6 and v[0] == t0 and v[4] > 0
            and v[5] > 0 for v in base), "bad start")
    for b, x, y in zip(base, (-1950, -2250, -1600), (850, 1350, 1030)):
        require(math.hypot(b[2]-x, b[3]-y) < 1, "wrong initial position")
    (attempt, blocked), = marks["TRY"]
    (away,), = marks["AWAY"]
    (close, count), = marks["CLOSE"]
    require(escape-.001 <= float(attempt)-t0 <= escape+.05 and
            float(attempt) <= float(away) < float(close) and abs(float(close)-t0-9) < .05 and
            int(count) == len(marks["HURT"]), "bad escape clock or damage event count")
    require(int(blocked) == int(jump and escape < 1.2), "escape did not respect taunt")
    duration = 0
    if jump:
        (start, on), (end, off) = marks["LOCK"]
        duration = float(end)-float(start)
        hit = one(axe, "send", "hit")
        require((on, off) == ("1", "0") and abs(float(start)-hit.t) < .08 and hit.taunt and hit.cd
                and 1.8 < duration < 2.4 and one(axe, "call").blink > 0
                and one(axe, "call").t < hit.t and abs(max(float(attempt), float(end))-float(away)) < .05,
                "missing or inconsistent taunt")
    else:
        require(not marks["LOCK"] and not any(r.blink or r.taunt or r.phase for r in axe+bane)
                and not any(r.cd for r in axe) and float(away) == float(attempt), "unexpected attack")
    for track, x, y in [(bane, -2410, 700), (axe, -2250 if jump else -2580, 1350 if jump else 1800)]:
        stop = one(track, "stop")
        if arm == "retreat":
            require(stop.value == "ordered", "retreat not ordered")
        else:
            require((stop.value == "lost" and abs(stop.t-float(away)) < .10 and stop.distance == -1)
                    or (jump and stop.value in ("invalid", "ordered") and stop.t >= float(end)-.1),
                    "unexpected cancellation")
        require(track[0].t == t0 and track[-1].t >= t0+8.99
                and math.hypot(track[-1].x-x, track[-1].y-y) < 110, f"trial {i} did not withdraw")
    sap = controlled = taken = 0
    for stamp, src, dst, skill, amount, lock in marks["HURT"]:
        damage = int(amount)
        require(damage >= 0 and t0 <= float(stamp) <= float(close) and lock in ("0", "1"),
                "invalid damage")
        if jump and min(abs(float(stamp)-float(start)), abs(float(stamp)-float(end))) > .04:
            require(bool(int(lock)) == (float(start) < float(stamp) < float(end)),
                    "damage timestamp inconsistent with control")
        if (src, dst, skill) == ("1", "6", "bane_brain_sap"):
            require(casts and casts[0].t < float(stamp) and casts[0].taunt and not sap and damage == 90,
                    "unconfirmed Brain Sap")
            sap = damage
            controlled = damage * int(lock)
        else:
            require((src, dst) == ("6", "2") and jump, "external damage")
            taken += damage
    require(bool(sap) == any(b.cd > a.cd + 1 for a, b in zip(bane, bane[1:])), "unmatched Sap cooldown")
    return (base, orders[0][2]), Outcome(controlled, sap, taken, round(duration*1000))


def read(binary, folder):
    arm = (folder/"arm").read_text().strip()
    build = (folder/"build-id").read_text().strip()
    require(arm in ARMS and build == subprocess.check_output([binary, "--build"]).decode().strip(),
            "invalid arm or build")
    service = (folder/"tactics.log").read_text().splitlines()
    rows, active, done = [], False, False
    marks = {i: {tag: [] for tag in ("BASE", "TRY", "AWAY", "LOCK", "HURT", "CLOSE")}
             for i in range(1, 6)}
    for line in (folder/"stdout.log").read_text(errors="replace").splitlines():
        require(not any(e in line for e in ERRORS), line[:150])
        if "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS" in line:
            active = True
        if line == "MIND_TACTICS_END ok":
            require(not done, "duplicate end")
            done = True
        elif line.startswith("MIND_PAIR "):
            require(active and not done, "sample outside active trial")
            rows.append(parse(line, rounds=5))
        elif line.startswith("MIND_") and not line.startswith("MIND_BLINK_SETUP "):
            tag, i, *data = line.split()
            marks[int(i)][tag[5:]].append(data)
    require(done, "incomplete game")
    sends, decisions = pair_messages(rows, [s for s in service if not s.startswith("score ")],
                                     folder.name, scoring=True)
    log = scores(binary, arm, service, sends, decisions)
    results = [trial(i, arm, rows, marks[i], log[i]) for i in marks]
    files = ["timescale", "build-id", "tactics", "vscripts/game/gameinit.lua", "vscripts/bots/bot_generic.lua",
             "vscripts/bots/hero_selection.lua"]
    files.extend(metadata_files(binary, folder))
    identity = tuple(hashlib.sha256((folder/f).read_bytes()).digest() for f in files)
    return arm, (identity, [r[0] for r in results]), [r[1] for r in results]


def compare(binary, folders):
    data = [read(binary, folder) for folder in folders]
    require(len(data) == 3 and {a for a, _, _ in data} == set(ARMS), "need one of each arm")
    require(all(key == data[0][1] for _, key, _ in data), "unmatched fixtures or initial scores")
    print("case cd_ms escape_s model now later retreat missed_controlled_damage")
    print("each arm: controlled_sap/all_sap/axe_taken/control_ms")
    values = {a: r for a, _, r in data}
    for j, (cd, escape) in enumerate(CASES):
        model = LABELS[data[0][1][1][j][1].split()[-1]]
        gap = max(values[a][j].controlled for a in ARMS) - values[model][j].controlled
        print(j+1, cd, escape, model, *["/".join(map(str, values[a][j])) for a in ARMS], gap)


def launch(arm, scale):
    script = Path(__file__).resolve().parents[1]/"smoke.sh"
    result = subprocess.run(["bash", str(script), "--compare", arm, "--timescale", scale],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    print(arm, result.stdout, flush=True)
    result.check_returncode()
    return Path(next(s[4:] for s in result.stdout.splitlines() if s.startswith("run=")))


def main():
    cli = argparse.ArgumentParser()
    sub = cli.add_subparsers(dest="mode")
    run = sub.add_parser("run")
    run.add_argument("--timescale", choices=["4", "8"], default="4")
    for name, n in [("check", 1), ("report", 3)]:
        cmd = sub.add_parser(name)
        cmd.add_argument("binary", type=Path)
        cmd.add_argument("folders", type=Path, nargs=n)
    args = cli.parse_args()
    if args.mode == "run":
        with ThreadPoolExecutor(max_workers=3) as pool:
            folders = list(pool.map(lambda arm: launch(arm, args.timescale), ARMS))
        compare(str(folders[0]/"tactics"), folders)
    elif args.mode == "report":
        compare(str(args.binary.resolve()), args.folders)
    elif args.mode == "check":
        arm, _, results = read(str(args.binary.resolve()), args.folders[0])
        print(arm, "verified", len(results), "cases")
    else:
        cli.error("choose run, check or report")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, IndexError, KeyError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"comparison failed: {exc}")
