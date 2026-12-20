"""Validate one isolated 5v5 log. An engine outcome and probe health are separate."""
import hashlib
import json
import math
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
A = "antimage bane bristleback jakiro shadow_shaman".split()
B = "kez lycan legion_commander mirana disruptor".split()
ORDERS = {"regression": A + B, "swapped": B + A, "shadow": A[:2] + ["axe"] + A[3:] + B}
ORDERS["axe"] = ORDERS["shadow"]
SIDES = {2: "radiant", 3: "dire"}
STATE = "S:Gamerules: entering state 'DOTA_GAMERULES_STATE_"
SIGNOUT = re.compile(r"Match signout:\s+duration = \d+ \((\d+(?:\.\d+)?)\) Winning team = (-?\d+)")
DESTROYED = re.compile(r"Building: (npc_dota_\w+_fort) destroyed at (\d+(?:\.\d+)?)\.")
FORT_WINNER = {"npc_dota_goodguys_fort": 3, "npc_dota_badguys_fort": 2}


def save(path, obj):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n")
    temp.replace(path)


def hashes(root):
    """Hash the actual runtime snapshot, separating the draft that changes sides."""
    digest = hashlib.sha256()
    selection = root / "bots/hero_selection.lua"
    for f in sorted(root.rglob("*.lua")):
        if f != selection:
            digest.update(f.relative_to(root).as_posix().encode() + b"\0")
            digest.update(hashlib.sha256(f.read_bytes()).digest())
    return digest.hexdigest(), hashlib.sha256(selection.read_bytes()).hexdigest()


def inspect_log(lines, lineup, exit_code):
    started = ended = False
    picked, heroes, evidence, faults = {}, {}, [], set()
    rally = pushing = fallbacks = 0
    pollen = set()
    rejected, requests, samples, delays = Counter(), set(), [], []
    for line in lines:
        line = line.rstrip()
        if line.startswith("MIND_FALLBACK "):
            fallbacks += 1
        if line == STATE + "GAME_IN_PROGRESS'":
            if started or ended:
                faults.add("multiple_games")
            started = True
        if line == STATE + "POST_GAME'":
            if not started:
                faults.add("invalid_state_order")
            ended = True
        m = re.match(r"PR:SetSelectedHeroFacet (\d+):.*\((npc_dota_hero_\w+):", line)
        if m:
            player, hero = int(m[1]), m[2]
            if picked.setdefault(player, hero) != hero:
                faults.add("draft_changed")
        m = re.search(r"tried to execute invalid order \((\d+)\)", line)
        if m:
            rejected[m[1]] += 1
        # The engine numbers signout teams 0/1, whereas the Lua API uses 2/3.
        if line.startswith("Match signout:"):
            m = SIGNOUT.fullmatch(line)
            if not m or m[2] not in ("0", "1") or not started:
                faults.add("invalid_signout")
            else:
                evidence.append(dict(source="SIGNOUT", winner=int(m[2])+2, seconds=float(m[1])))
        m = DESTROYED.fullmatch(line)
        if m and m[1] in FORT_WINNER:
            if not started:
                faults.add("result_before_start")
            evidence.append(dict(source="BUILDING", winner=FORT_WINNER[m[1]], seconds=float(m[2])))
        if line.startswith(("MIND_RESULT ", "MIND_FORT ")):
            if not started:
                faults.add("result_before_start")
            m = re.fullmatch(r"MIND_(RESULT|FORT) (\S+) (\d+(?:\.\d+)?)", line)
            if not m:
                faults.add("malformed_result")
                continue
            source, token, timestamp = m.groups()
            if source == "RESULT":
                if token == "nil":
                    continue
                winner = {"2": 2, "3": 3}.get(token)
            else:
                winner = FORT_WINNER.get(token)
            if winner is None:
                faults.add("unknown_winner")
            else:
                evidence.append(dict(source=source, winner=winner, seconds=float(timestamp)))
        if not started:
            continue
        fields = line.split()
        if line.startswith("MIND_POLLEN ") and len(fields) == 4:
            pollen.add(int(fields[2]))
        if line.startswith("MIND_RALLY ") and not ended:
            rally += 1
            pushing += int(fields[-1] == "1")
        if line.startswith("MIND_TICK ") and not ended:
            if len(fields) != 9:
                faults.add("malformed_tick")
                continue
            try:
                team, player = int(fields[1]), int(fields[2])
                sample = float(fields[4]), float(fields[8])
            except ValueError:
                faults.add("malformed_tick")
                continue
            if not 0 <= player <= 9 or team != (2 if player < 5 else 3):
                faults.add("unexpected_slot")
            if heroes.setdefault(player, fields[3]) != fields[3]:
                faults.add("hero_changed")
            requests.add((fields[1], fields[2], fields[7]))
            samples.append(sample)
        if line.startswith("MIND_HTTP ") and len(fields) == 6 and fields[3] == "ok":
            if (fields[1], fields[2], fields[5]) in requests:
                try:
                    delays.append(float(fields[4]))
                except ValueError:
                    faults.add("malformed_delay")

    if exit_code == 124:
        faults.add("timeout")
    elif exit_code not in (0, 143):
        faults.add("engine_failure")
    if not started or not ended:
        faults.add("incomplete_game")
    if set(heroes) != set(range(10)) or picked != heroes or len(set(heroes.values())) != 10:
        faults.add("unverified_draft")
    if lineup in ORDERS and heroes != dict(enumerate("npc_dota_hero_" + h for h in ORDERS[lineup])):
        faults.add("wrong_lineup")
    if len(samples) < 2 or samples[-1][0] <= samples[0][0] or samples[-1][1] <= samples[0][1]:
        faults.add("clock_not_advancing")
        speed = None
    else:
        speed = round((samples[-1][0] - samples[0][0]) / (samples[-1][1] - samples[0][1]), 3)
    outcomes = {e["winner"] for e in evidence}
    if len(outcomes) != 1:
        faults.add("conflicting_winners" if outcomes else "missing_winner")
    signout = [e for e in evidence if e["source"] == "SIGNOUT"]
    if len(signout) > 1:
        faults.add("multiple_signouts")
    if any(e["seconds"] <= 0 for e in evidence):
        faults.add("invalid_duration")
    winner = next(iter(outcomes)) if not faults else None
    group = None
    if winner and lineup in ("regression", "swapped"):
        group = ("A" if (winner == 2) == (lineup == "regression") else "B")
    return dict(completed=not faults, problems=sorted(faults), lineup=lineup, evidence=evidence,
                winner=SIDES.get(winner), winning_roster=group, heroes=[heroes.get(i) for i in range(10)],
                game_seconds=(signout or evidence)[-1]["seconds"] if winner else None, speed=speed,
                rally_samples=rally, pushing_samples=pushing, fallback_calls=fallbacks,
                pollen_players=sorted(pollen),
                requests=len(requests), replies=len(delays), rejected=dict(rejected),
                p95_ms=sorted(delays)[math.ceil(.95 * len(delays))-1] if delays else None)


def summarize(run, *, write=True):
    def field(name):
        return (run / name).read_text().strip()
    lineup = field("lineup")
    log = run / "stdout.log"
    code = int(field("exit-code"))
    with log.open(errors="replace") as stream:
        result = inspect_log(stream, lineup, code)
    check = subprocess.run(["awk", "-v", "lineup=" + lineup, "-f", str(HERE / "verify.awk"), str(log)],
                           stdout=subprocess.PIPE, universal_newlines=True)
    if write:
        (run / "summary.txt").write_text(check.stdout)
    scripts, draft = hashes(run / "vscripts")
    start, end = float(field("start")), float(field("end"))
    build = field("build-id")
    if not build.isdigit() or end <= start:
        raise ValueError("Missing build or invalid wall clock")
    if (run / "resources").exists():
        samples = [tuple(map(int, row.split())) for row in field("resources").splitlines() if row.strip()]
        if samples:
            result["peak_sampled_rss_kib"] = max(row[0] for row in samples)
            result["sampled_cpu_seconds"] = max(row[1] for row in samples)
    result.update(run=run.name, build=build, timescale=int(field("timescale")),
                  profile=field("profile") if (run / "profile").exists() else "standard",
                  script_sha256=scripts, draft_sha256=draft, engine_exit=code,
                  start=start, end=end, wall_seconds=round(end-start, 3), probe_ok=check.returncode == 0)
    if write:
        save(run / "result.json", result)
    return result


if __name__ == "__main__":
    report = summarize(Path(sys.argv[1]))
    print(json.dumps(report, sort_keys=True))
    sys.exit(0 if report["completed"] else 1)
