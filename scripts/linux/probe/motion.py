"""Run and audit matched V1/V2 games with a walking target."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import math
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from duo_report import ERRORS, check_trace, one, pair_messages, parse, require
from tactics_report import replay

COOLDOWNS = (400, 1800, 2250, 3750, 2250, 2250)
LABELS = ("out", "out", "still", "still", "short", "out")


def verify_scores(binary, version, service, sends, decisions, sight):
    latest, orders, v1, v2 = {}, {}, [], []
    for n, line in enumerate(service):
        f = line.split()
        if f[0] == "decision" and f[2] == "1" and f[4] == '"ready"':
            i = int(f[1])
            latest[i] = sends[i, 1, int(f[3])]
        if f[0] != "score":
            continue
        i, seq, now, sample, cd = map(int, f[1:6])
        b, a = latest[i], sends[i, 2, seq]
        span, before, dist, radius = sight[i, b.seq]
        require(abs(b.t*1000-sample) <= 1 and abs(a.t*1000-now) <= 1 and 0 <= now-sample <= 500
                and abs(cd-b.cd*1000) <= 6 and abs(dist-b.distance) < 1 and radius == 625
                and 600 <= a.distance <= 1050 and a.value == "ready", "invalid snapshot")
        ready = max(0, cd-now+sample)
        first = i not in orders
        if first:
            require(now == sample == (2+25*(i-1))*1000 and abs(cd-COOLDOWNS[i-1]) <= 6,
                    "different starting cooldown or clock")
            delta = dist-before
            require((delta > 45 if LABELS[i-1] != "still" else abs(delta) <= 2), "wrong initial movement")
        m = service[n+1].split()
        require(m[:3] == ["motion", str(i), str(seq)] and len(m) == 15
                and list(map(int, m[3:10])) == [ready, now-sample, int(first), span, before, dist, radius],
                "motion inputs differ")
        chosen = f[-1] if version == "v1" else m[-1]
        require(decisions[i, 2, seq] == chosen and service[n+2].split()[:4] ==
                ["decision", str(i), "2", str(seq)], "wrong policy action")
        v1.append(((ready, int(first)), " ".join(f[6:])))
        v2.append((" ".join(m[3:10]), " ".join(m[3:])))
        orders.setdefault(i, []).append((seq, chosen, v1[-1][1], v2[-1][1]))
    require(len(orders) == len(COOLDOWNS) and sum(s.startswith("motion ") for s in service) == len(v2),
            "missing or duplicate scores")
    require(replay(binary, [v[0] for v in v1]) == [v[1] for v in v1], "V1 replay failed")
    request = "".join(v[0]+"\n" for v in v2)
    lines = subprocess.check_output([binary, "--motion-replay"], input=request.encode(), timeout=10)
    require(lines.decode().splitlines() == [v[1] for v in v2], "V2 replay failed")
    return orders


def trial(i, rows, marks, orders, release):
    b, a = ([r for r in rows if r.plan == i and r.player == actor] for actor in (1, 2))
    t0 = 2+25*(i-1)
    levels = sorted(tuple(map(int, entry)) for entry in marks["LEVEL"])
    require([id for id, level in levels] == [1, 2, 6], "missing actor levels")
    base = tuple(sorted(tuple(map(float, parts)) for parts in marks["BASE"]))
    require([v[1] for v in base] == [1, 2, 6] and all(v[0] == t0 for v in base), "bad start")
    for track, pos in [(b, base[0]), (a, base[1])]:
        start = track[0]
        require(start.t == t0 and abs(start.x-pos[2]) < 1 and abs(start.y-pos[3]) < 1
                and abs(math.hypot(start.x-base[2][2], start.y-base[2][3])-start.distance) < 2,
                "initial distance mismatch")
        require(track[-1].t >= t0+8.99, "short trace")
    actions = [r[1] for r in orders]
    require(actions in (["hold"], ["hold","blink"], ["hold","stop"], ["blink"], ["stop"]),
            "unexpected rescore")
    jump = "blink" in actions
    cast = any(r.event == "sap" for r in b)
    check_trace(a, (["hold"] if "hold" in actions else []) + (["blink","call"] if jump else []) + ["stop"])
    check_trace(b, (["sap"] if cast else []) + ["stop"], cooling=True)
    for seq, action, _, _ in orders:
        response = one(a, "read", action)
        require(response.seq == seq, "wrong action sequence")
        if action != "stop":
            act = one(a, action)
            require(act.seq == seq and act.real >= response.real, "action before order")
    if len(actions) > 1:
        require(one(a, "read", actions[-1]).t-one(a, "hold").t >= 1.199, "short hold")
    for track, x, y in [(b, -2410, 700), (a, -2250 if jump else -2580, 1350 if jump else 1800)]:
        stop = one(track, "stop")
        if release and track is a and jump:
            require(stop.value == "released" and not stop.taunt and
                    abs(stop.t - float(marks["LOCK"][-1][0])) < .08, "late withdrawal")
        else:
            require(stop.value in ("range", "ordered", "lost", "window"), "unexpected cancellation")
        require(math.hypot(track[-1].x-x, track[-1].y-y) < 110, f"case {i} failed to withdraw")
        if actions[-1] == "stop":
            require(stop.value == "ordered", "retreat not ordered")
    if jump:
        (start, on), (end, off) = marks["LOCK"]
        require((on, off) == ("1", "0") and 1.8 < float(end)-float(start) < 2.4
                and one(a,"call").blink > 0 and abs(one(a,"send","hit").t-float(start)) < .08,
                "missing taunt")
    else:
        require(not marks["LOCK"] and not cast and not any(r.phase or r.taunt or r.blink for r in b+a),
                "unexpected attack")
    (close, count), = marks["CLOSE"]
    require(abs(float(close)-t0-9) < .05 and int(count) == len(marks["HURT"]), "missing events")
    total = controlled = taken = after = 0
    for t, src, dst, skill, value, lock in marks["HURT"]:
        damage = int(value)
        require(jump and damage >= 0 and t0 <= float(t) <= float(close) and lock in ("0","1"),
                "invalid damage")
        if min(abs(float(t)-float(start)), abs(float(t)-float(end))) > .04:
            require(bool(int(lock)) == (float(start) < float(t) < float(end)), "wrong taunt flag")
        if (src, dst, skill) == ("1","6","bane_brain_sap"):
            sap = one(b, "sap")
            require(not total and damage == 90 and sap.taunt and sap.t < float(t)
                    and one(b, "read", "follow").seq == sap.seq, "unconfirmed Brain Sap")
            total = damage
            controlled = damage * int(lock)
        else:
            require((src,dst) == ("6","2"), "external damage")
            taken += damage
            if lock == "0" and float(t) >= float(end)-.04:
                after += damage
    require(bool(total) == any(y.cd > x.cd+1 for x,y in zip(b,b[1:])), "wrong cooldown")
    return (base, levels, orders[0][2:]), ("+".join(actions), controlled, total, taken, controlled-taken, after)


def read(binary, folder):
    version = (folder/"arm").read_text().strip()
    require(version in ("v1", "v2") and (folder/"build-id").read_text().strip() ==
            subprocess.check_output([binary, "--build"]).decode().strip(), "wrong build or arm")
    service = (folder/"tactics.log").read_text().splitlines()
    marks = {i: {key: [] for key in ("BASE","LEVEL","LOCK","HURT","CLOSE")} for i in range(1,7)}
    sight, rows, active, done = {}, [], False, False
    for line in (folder/"stdout.log").read_text(errors="replace").splitlines():
        require(not any(e in line for e in ERRORS), line[:150])
        if "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS" in line:
            active = True
        if line == "MIND_TACTICS_END ok":
            require(not done, "duplicate end")
            done = True
        elif line.startswith("MIND_PAIR "):
            require(active and not done, "outside game")
            rows.append(parse(line, rounds=6))
        elif line.startswith("MIND_SIGHT "):
            i, seq, *inputs = map(int, line.split()[1:])
            require((i, seq) not in sight, "duplicate observation")
            sight[i, seq] = inputs
        elif line.startswith("MIND_") and not line.startswith("MIND_BLINK_SETUP "):
            tag, ident, *fields = line.split()
            marks[int(ident)][tag[5:]].append(fields)
    require(done, "incomplete game")
    decisions = [s for s in service if not s.startswith(("score ", "motion "))]
    sends, replies = pair_messages(rows, decisions, folder.name, scoring=True)
    orders = verify_scores(binary, version, service, sends, replies, sight)
    release = (folder/"exit-after-call").exists()
    config = (folder/"vscripts/bots/run_id.lua").read_text()
    if "release=" not in config and not release:
        config = config.replace("motion=true,", "motion=true, release=false,")
    require("motion=true," in config and f'run="{folder.name}"' in config
            and f"release={str(release).lower()}," in config, "wrong exit configuration")
    results = [trial(i, rows, marks[i], orders[i], release) for i in marks]
    files = ["timescale","build-id","tactics","vscripts/game/gameinit.lua",
             "vscripts/bots/bot_generic.lua","vscripts/bots/hero_selection.lua"]
    identity = tuple(hashlib.sha256((folder/f).read_bytes()).digest() for f in files)
    return version, (release, identity, [v[0] for v in results]), [v[1] for v in results]


def compare(binary, folders):
    left, right = [read(binary, d) for d in folders]
    require((left[0], right[0]) == ("v1", "v2") and left[1] == right[1], "unmatched trials")
    print("case walk cd_ms v1 v2 [action/controlled/total/taken/net/taken_after_taunt]")
    for i, (a,b) in enumerate(zip(left[2], right[2])):
        print(i+1, LABELS[i], COOLDOWNS[i], "/".join(map(str,a)), "/".join(map(str,b)))
    for name, _, results in (left, right):
        print(name, "totals", *map(sum, zip(*(r[1:] for r in results))))


def launch(version, scale, release):
    script = Path(__file__).resolve().parents[1]/"smoke.sh"
    cmd = ["bash", str(script), "--motion", version, "--timescale", scale]
    if release:
        cmd.append("--exit-after-call")
    r = subprocess.run(cmd,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    print(version, r.stdout, flush=True)
    r.check_returncode()
    return Path(next(s[4:] for s in r.stdout.splitlines() if s.startswith("run=")))


def main():
    cli = argparse.ArgumentParser()
    sub = cli.add_subparsers(dest="mode")
    run = sub.add_parser("run")
    run.add_argument("--exit-after-call", action="store_true")
    run.add_argument("--timescale", choices=("4","8"), default="4")
    for name, n in [("check",1), ("report",2)]:
        cmd = sub.add_parser(name)
        cmd.add_argument("binary", type=Path)
        cmd.add_argument("folders", type=Path, nargs=n)
    args = cli.parse_args()
    if args.mode == "run":
        with ThreadPoolExecutor(max_workers=2) as pool:
            folders = list(pool.map(lambda v: launch(v, args.timescale, args.exit_after_call), ("v1","v2")))
        compare(str(folders[0]/"tactics"), folders)
    elif args.mode == "check":
        version, _, results = read(str(args.binary.resolve()), args.folders[0])
        print(version, len(results), "verified")
    elif args.mode == "report":
        compare(str(args.binary.resolve()), args.folders)
    else:
        cli.error("choose run, check or report")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, IndexError, KeyError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"motion failed: {exc}")
