"""Run and audit matched V1/V2 or V2/V3 games with a walking target."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import math
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from duo_report import ERRORS, check_trace, one, pair_messages, parse, require
from tactics_report import metadata_files, replay

COOLDOWNS = (400, 1800, 2250, 3750, 2250, 2250)
LABELS = ("out", "out", "still", "still", "short", "out")


def verify_scores(binary, version, service, sends, decisions, sight, suite=None):
    cooldowns, labels = suite or (COOLDOWNS, LABELS)
    adaptive, started, last = [], {}, {}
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
            require(now == sample == (2+25*(i-1))*1000 and abs(cd-cooldowns[i-1]) <= 6,
                    "different starting cooldown or clock")
            delta = dist-before
            require((delta > 45 if labels[i-1] != "still" else abs(delta) <= 2), "wrong initial movement")
        # A V3 watch did not spend the fixed 1.2 s hold used by V1/V2.
        can_hold = int(first or version == "v3")
        m = service[n+1].split()
        require(m[:3] == ["motion", str(i), str(seq)] and len(m) == 15
                and list(map(int, m[3:10])) == [ready, now-sample, can_hold, span, before, dist, radius],
                "motion inputs differ")
        chosen = f[-1] if version == "v1" else m[-1]
        extra = ""
        if suite:
            z = service[n+2].split()
            require(z[:3] == ["adaptive", str(i), str(seq)] and len(z) == 11, "missing V3 score")
            elapsed = now-started.setdefault(i, now) if version == "v3" else 0
            require(int(z[3]) == elapsed and (first or (sample > last[i] and now-last[i] >= 200)),
                    "reused observation or wrong clock")
            last[i] = now
            extra = " ".join(z[3:])
            adaptive.append((f"{ready} {now-sample} {elapsed} {span} {before} {dist} {radius}", extra))
            if version == "v3":
                chosen = z[-1]
        require(decisions[i, 2, seq] == chosen and service[n+2+bool(suite)].split()[:4] ==
                ["decision", str(i), "2", str(seq)], "wrong policy action")
        v1.append(((ready, can_hold), " ".join(f[6:])))
        v2.append((" ".join(m[3:10]), " ".join(m[3:])))
        orders.setdefault(i, []).append((seq, chosen, v1[-1][1], v2[-1][1], extra))
    if suite:
        require(len(adaptive) == sum(s.startswith("adaptive ") for s in service), "duplicate V3 score")
        data = "".join(v[0]+"\n" for v in adaptive)
        result = subprocess.check_output([binary, "--adaptive-replay"], input=data.encode(), timeout=10)
        require(result.decode().splitlines() == [v[1] for v in adaptive], "V3 replay failed")
    require(len(orders) == len(cooldowns) and sum(s.startswith("motion ") for s in service) == len(v2),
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
    adaptive = "PATH" in marks
    watches = actions.count("watch")
    if watches:
        require(adaptive and actions[:watches] == ["watch"]*watches
                and actions[watches:] in ([], ["blink"], ["stop"]), "invalid review sequence")
    else:
        require(actions in (["hold"], ["hold","blink"], ["hold","stop"], ["blink"], ["stop"]),
                "unexpected rescore")
    jump = "blink" in actions
    cast = any(r.event == "sap" for r in b)
    extended = adaptive and any(r.event == "extend" for r in a)
    order = ["watch"]*watches + (["hold"] if "hold" in actions else [])
    check_trace(a, order + (["blink","call"] if jump else []) + ["stop"] + (["extend"] if extended else []))
    check_trace(b, (["sap"] if cast else []) + ["stop"], cooling=True)
    for seq, action, *_ in orders:
        matched = [r for r in a if r.seq == seq]
        response = one(matched, "read", action)
        if action != "stop":
            act = one(matched, action)
            require(act.real >= response.real, "action before order")
    if "hold" in actions and len(actions) > 1:
        require(one(a, "read", actions[-1]).t-one(a, "hold").t >= 1.199, "short hold")
    for track, x, y in [(b, -2410, 700), (a, -2250 if jump else -2580, 1350 if jump else 1800)]:
        stop = one(track, "stop")
        if release and track is a and jump:
            require(stop.value == "released" and not stop.taunt and
                    abs(stop.t - float(marks["LOCK"][-1][0])) < .08, "late withdrawal")
        else:
            require(stop.value in ("range", "ordered", "lost", "window") or
                    (adaptive and stop.value in ("close","budget")), "unexpected cancellation")
        if extended and track is a:
            extra = one(a, "extend")
            require(0 <= extra.distance < 501 and math.hypot(extra.x-x, extra.y-y) < 101, "invalid extension")
            x, y = -2850, 1100
        require(math.hypot(track[-1].x-x, track[-1].y-y) < 110, f"case {i} failed to withdraw")
        if actions[-1] == "stop" and (not adaptive or track is a):
            require(stop.value == "ordered", "retreat not ordered")
    if jump:
        (start, on), (end, off) = marks["LOCK"]
        require((on, off) == ("1", "0") and 1.8 < float(end)-float(start) < 2.4
                and one(a,"call").blink > 0 and abs(one(a,"send","hit").t-float(start)) < .08,
                "missing taunt")
    else:
        hurts = [float(p[0]) for p in marks["HURT"] if p[1:3] == ["6","2"]]
        # Taking damage can disable an unused Blink for three seconds.
        require(not marks["LOCK"] and not cast and not any(r.phase or r.taunt for r in b+a)
                and not any(r.cd for r in a) and all(not r.blink or (adaptive and r.blink <= 3.01 and
                    any(0 <= r.t - t <= 3.1 for t in hurts)) for r in a), "unexpected attack")
    (close, count), = marks["CLOSE"]
    require(abs(float(close)-t0-(11 if adaptive else 9)) < .05 and int(count) == len(marks["HURT"]), "missing events")
    total = controlled = taken = after = 0
    for t, src, dst, skill, value, lock in marks["HURT"]:
        damage = int(value)
        require((jump or (adaptive and lock == "0")) and damage >= 0 and t0 <= float(t) <= float(close) and lock in ("0","1"),
                "invalid damage")
        if jump and min(abs(float(t)-float(start)), abs(float(t)-float(end))) > .04:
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
            if jump and lock == "0" and float(t) >= float(end)-.04:
                after += damage
    require(bool(total) == any(y.cd > x.cd+1 for x,y in zip(b,b[1:])), "wrong cooldown")
    return (base, levels, orders[0][2:]), ("+".join(actions), controlled, total, taken, controlled-taken, after)


# Scene labels are used only by the offline auditor.
ADAPTIVE = ((550, 1780, 2350, 3950, 2350, 2350, 2350),
            ("out","out","still","still","short","out","turn"))


def audit_path(i, marks, rows, label):
    path = [tuple(map(float, r)) for r in marks["PATH"]]
    t0 = 2+25*(i-1)
    require(path and path[0][0] == t0 and path[-1][0] >= t0+10.99 and
            all(0 < b[0]-a[0] < .08 for a,b in zip(path,path[1:])) and
            all(all(map(math.isfinite, p)) for p in path), "incomplete path")
    # Check actual displacement, not only the server order. Check before Call can
    # redirect Lycan, except in the long flight where neither policy jumps.
    origin = path[0][1]
    first = [x for t,x,*_ in path if t <= t0+.26]
    if label == "turn":
        (stamp,), = marks["TURN"]
        require(.249 <= float(stamp)-t0 < .30 and max(first)-origin > 45
                and min(x for t,x,*_ in path if t0+.3 < t < t0+1.4) < max(first)-60, "turn missing")
    else:
        require(not marks["TURN"], "unexpected turn")
        if label == "short":
            require(all(abs(x+1480) < 3 for t,x,*_ in path if t0+.55 < t < t0+.75), "no stop")
        elif label == "out":
            # Blink can obstruct the walk before Call. Verify velocity up to
            # the first intervention, not displacement after the landing.
            cutoff = min([t0+.26] + [r.t for r in rows if r.plan == i and r.event == "blink"])
            moving = [(t,x) for t,x,*_ in path if t <= cutoff+.001]
            require(len(moving) > 1 and all(280 < (x2-x1)/(t2-t1) < 330
                    for (t1,x1),(t2,x2) in zip(moving,moving[1:])), "wrong pre-blink velocity")
        else:
            require(max(first)-min(first) < 2, "unexpected movement")
    actor = [r for r in rows if r.plan == i and r.player == 2]
    stop = one(actor, "stop")
    # Arrival and actual separation are different. Count damage even after arrival.
    jumped = any(r.event == "blink" for r in actor)
    x,y = (-2250,1350) if jumped else (-2580,1800)
    arrival = next((p[0] for p in path if p[0] >= stop.t and math.hypot(p[3]-x, p[4]-y) < 110), None)
    require(arrival is not None, "no waypoint arrival")
    incoming = [(float(p[0]), int(p[4])) for p in marks["HURT"] if p[1:3] == ["6","2"]]
    tail = [p for p in path if p[0] >= t0+10]
    clear = (all(math.hypot(px-ax,py-ay) > 300 for _,px,py,ax,ay in tail) and
             not any(t >= t0+10 and d > 0 for t,d in incoming))
    return (sum(d for t,d in incoming if t >= stop.t),
            sum(d for t,d in incoming if t >= arrival), int(not clear))


def read(binary, folder, suite=None):
    versions = ("v2", "v3") if suite else ("v1", "v2")
    labels = suite[1] if suite else LABELS
    version = (folder/"arm").read_text().strip()
    require(version in versions and (folder/"build-id").read_text().strip() ==
            subprocess.check_output([binary, "--build"]).decode().strip(), "wrong build or arm")
    service = (folder/"tactics.log").read_text().splitlines()
    keys = ("BASE","LEVEL","LOCK","HURT","CLOSE") + (("PATH","TURN") if suite else ())
    marks = {i: {key: [] for key in keys} for i in range(1,len(labels)+1)}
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
            rows.append(parse(line, rounds=len(labels)))
        elif line.startswith("MIND_SIGHT "):
            i, seq, *inputs = map(int, line.split()[1:])
            require((i, seq) not in sight, "duplicate observation")
            sight[i, seq] = inputs
        elif line.startswith("MIND_") and not line.startswith("MIND_BLINK_SETUP "):
            tag, ident, *fields = line.split()
            marks[int(ident)][tag[5:]].append(fields)
    require(done, "incomplete game")
    tags = ("score ", "motion ") + (("adaptive ",) if suite else ())
    decisions = [s for s in service if not s.startswith(tags)]
    sends, replies = pair_messages(rows, decisions, folder.name, scoring=True)
    orders = verify_scores(binary, version, service, sends, replies, sight, suite)
    release = (folder/"exit-after-call").exists()
    config = (folder/"vscripts/bots/run_id.lua").read_text()
    if "release=" not in config and not release:
        config = config.replace("motion=true,", "motion=true, release=false,")
    require("motion=true," in config and f'run="{folder.name}"' in config
            and f"release={str(release).lower()}," in config, "wrong exit configuration")
    require(bool(suite) == ("adaptive=true" in config) and (not suite or release), "wrong suite")
    results = [trial(i, rows, marks[i], orders[i], release) for i in marks]
    if suite:
        require(len({orders[i][0][2:] for i in (5,6,7)}) == 1, "different ambiguous starts")
        results = [(state, result + audit_path(i, marks[i], rows, labels[i-1]))
                   for i, (state, result) in enumerate(results, 1)]
    files = ["timescale","build-id","tactics","vscripts/game/gameinit.lua",
             "vscripts/bots/bot_generic.lua","vscripts/bots/hero_selection.lua"]
    files.extend(metadata_files(binary, folder))
    identity = tuple(hashlib.sha256((folder/f).read_bytes()).digest() for f in files)
    return version, (release, identity, [v[0] for v in results]), [v[1] for v in results]


def compare(binary, folders, suite=None):
    versions = ("v2", "v3") if suite else ("v1", "v2")
    cds, labels = suite or (COOLDOWNS, LABELS)
    left, right = [read(binary, d, suite) for d in folders]
    require((left[0], right[0]) == versions and left[1] == right[1], "unmatched trials")
    extra = "/after_order/after_arrival/unresolved" if suite else ""
    print("case walk cd_ms", *versions, f"[action/controlled/total/taken/net/taken_after_taunt{extra}]")
    for i, (a,b) in enumerate(zip(left[2], right[2])):
        print(i+1, labels[i], cds[i], "/".join(map(str,a)), "/".join(map(str,b)))
    for name, _, results in (left, right):
        print(name, "totals", *map(sum, zip(*(r[1:] for r in results))))


def launch(version, scale, release, adaptive=False):
    script = Path(__file__).resolve().parents[1]/"smoke.sh"
    cmd = ["bash", str(script), "--adaptive" if adaptive else "--motion", version, "--timescale", scale]
    if release:
        cmd.append("--exit-after-call")
    r = subprocess.run(cmd,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    print(version, r.stdout, flush=True)
    r.check_returncode()
    return Path(next(s[4:] for s in r.stdout.splitlines() if s.startswith("run=")))


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--adaptive", action="store_true")
    sub = cli.add_subparsers(dest="mode")
    run = sub.add_parser("run")
    run.add_argument("--exit-after-call", action="store_true")
    run.add_argument("--timescale", choices=("4","8"), default="4")
    for name, n in [("check",1), ("report",2)]:
        cmd = sub.add_parser(name)
        cmd.add_argument("binary", type=Path)
        cmd.add_argument("folders", type=Path, nargs=n)
    args = cli.parse_args()
    suite = ADAPTIVE if args.adaptive else None
    versions = ("v2","v3") if suite else ("v1","v2")
    if args.mode == "run":
        with ThreadPoolExecutor(max_workers=2) as pool:
            folders = list(pool.map(lambda v: launch(v, args.timescale, args.exit_after_call, args.adaptive), versions))
        compare(str(folders[0]/"tactics"), folders, suite)
    elif args.mode == "check":
        version, _, results = read(str(args.binary.resolve()), args.folders[0], suite)
        print(version, len(results), "verified")
    elif args.mode == "report":
        compare(str(args.binary.resolve()), args.folders, suite)
    else:
        cli.error("choose run, check or report")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, IndexError, KeyError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"motion failed: {exc}")
