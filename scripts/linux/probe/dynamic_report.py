"""Compare pre-cast bot observations with independent, server-side effects."""
from collections import defaultdict
from pathlib import Path
import math
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from duo_report import ERRORS, require

WIDTH = {"SETUP": 7, "BOT": 12, "REPLY": 8, "CD": 4, "REMAIN": 3, "LOCK": 2, "DAMAGE": 2}
DISTANCES = (500, 500, 500, 850, 850, 850, 850, 850, 940, 980, 850, 850)


def events(lines):
    rows = defaultdict(list)
    active = done = False
    current = 0
    talent = []
    for line in lines:
        require(not any(msg in line for msg in ERRORS), line[:140])
        if "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS" in line:
            active = True
        if line == "MIND_DYNAMIC_END ok":
            require(not done and current == len(DISTANCES), "early or duplicate completion")
            done = True
        if line.startswith("MIND_TALENT_READ "):
            require(current == 12 and not done, "unexpected talent sample")
            talent.append(line.split()[1:])
        if not line.startswith("MIND_DYN_"):
            continue
        tag, number, *raw = line[9:].split()
        if tag == "SETUP":
            current += 1
        require(active and not done and int(number) == current and 1 <= current <= len(DISTANCES)
                and len(raw) == WIDTH.get(tag), f"unexpected row: {line}")
        values = [None if tag == "REPLY" and x == "-" else float(x) for x in raw]
        require(all(x is None or math.isfinite(x) for x in values), f"nonfinite value: {line}")
        rows[current, tag].append(values)
    require(done, "unfinished dynamic probe")
    require(talent == [["special_bonus_unique_axe_2", "1", "0"]], "unexpected Axe talent value")
    return rows


def check(binary, table, lines):
    rows = events(lines)
    inputs = []
    for i in range(1, len(DISTANCES)+1):
        for tag in WIDTH:
            expected = 2 if tag in ("BOT", "REPLY", "CD", "REMAIN", "LOCK") else 1
            if tag == "LOCK" and i in (2, 12):
                expected = 0
            require(len(rows[i, tag]) == expected, f"round {i}: missing or duplicate {tag}")
        for actor, bot in enumerate(rows[i, "BOT"], 1):
            require(bot[0] == actor, "unexpected caster")
            # No server state, case, equipment schedule or future effects enter Rust.
            inputs.append(" ".join(str(int(bot[j])) if j in (0, 2) else str(bot[j])
                                   for j in (0, 2, 3, 5, 6, 7, 8)))
    output = subprocess.check_output([binary, "--dynamic", str(table)],
                                     input=("\n".join(inputs)+"\n").encode(), timeout=10)
    predictions = output.decode().splitlines()
    require(len(predictions) == len(inputs), "missing Rust prediction")
    summary = ["round level sap call_radius sap_range effective_range cooldown effective_cd walked"]
    for i, distance in enumerate(DISTANCES, 1):
        time = 2 + (i-1)*7
        level = 1 if i == 1 else 4
        talent = int(i >= 3)
        damage = 90 if i == 1 else 300 + 275 * talent
        radius = 315 + 70 * talent
        duration = 2.1 if i == 1 else 3
        lens = 200 if 5 <= i <= 10 else 0
        core = 20 if 6 <= i <= 10 else 0
        reach = 625 if i < 4 else 750
        cd = 17 if i == 1 else 11 if i < 7 else 7
        start, *setup = rows[i, "SETUP"][0]
        require(abs(start-(time-1)) < .1 and setup == [level, level, radius, damage, reach, cd],
                f"round {i}: wrong fixture or server values")
        for pos in (0, 1):
            actor, t, lv, value, special, raw_range, raw_cd, bonus, cdr, scepter, learned, dist = rows[i, "BOT"][pos]
            require(lv == level and learned == talent and abs(t-time-1.5*pos) < .1,
                    f"round {i}: unexpected level or time")
            require(abs(dist-(distance if not pos else 250 if i == 1 else 430 if i == 12 else 350)) < 2,
                    f"round {i}: different starting distance")
            require([bonus, cdr, scepter] == ([0, 0, 0] if pos else [lens, core, int(i >= 8)]),
                    f"round {i}: wrong gear")
            base, observed, base_range, effective_range, base_cd, effective_cd = [
                None if s == "-" else float(s) for s in predictions[2*(i-1)+pos].split()]
            who, received, *reply = rows[i, "REPLY"][pos]
            require(who == actor and reply == [base, observed, base_range, effective_range, base_cd, effective_cd],
                    f"round {i}: live and replay differ")
            require(observed == value == (radius if pos else damage), f"round {i}: talent mismatch")
            if pos:
                require(base == 315 and abs(special-duration) < .001 and raw_range == 0
                        and base_range is None and effective_range is None
                        and base_cd == raw_cd == (18 if i == 1 else 12), "wrong Call fields")
            else:
                require(base == (90 if i == 1 else 300) and base_range == 625
                        and raw_range == reach and raw_cd == cd and base_cd == (17 if i == 1 else 11)
                        and special == (550 if i >= 7 else 0), "wrong Sap fields")
            caster, cast, actual, displacement = rows[i, "CD"][pos]
            reader, sample, left = rows[i, "REMAIN"][pos]
            require(actor == caster == reader and t <= received < cast < t+2.4 and -.04 <= sample-cast < .12
                    and abs(effective_cd-actual) < .05 and abs(left+sample-cast-actual) < .05,
                    f"round {i}: cooldown or cast mismatch")
            if not pos:
                hit, amount = rows[i, "DAMAGE"][0]
                require(amount == observed and abs(hit-cast) < .05, f"round {i}: damage mismatch")
                require(effective_range == reach + lens and abs(displacement-max(0,dist-effective_range)) < 15,
                        f"round {i}: range disagrees with movement")
                summary.append(f"{i} {level} {damage} {radius} {reach} {effective_range:g} {cd} "
                               f"{effective_cd:g} {displacement:g}")
            elif dist <= value:
                (on, begin), (off, end) = rows[i, "LOCK"]
                require((begin, end) == (1, 0) and abs(on-cast) < .05 and abs(off-on-special) < .06,
                        f"round {i}: taunt duration mismatch")
            else:
                require(not rows[i, "LOCK"], "taunt beyond radius")
    return summary


def report(binary, folder):
    require((folder / "lineup").read_text().strip() == "dynamic", "wrong lineup")
    build = subprocess.check_output([binary, "--build"], timeout=10).decode().strip()
    require((folder / "build-id").read_text().strip() == build, "wrong build")
    return check(binary, folder / "numbers.tsv", (folder / "stdout.log").read_text(errors="replace").splitlines())


if __name__ == "__main__":
    try:
        print(*report(str(Path(sys.argv[1]).resolve()), Path(sys.argv[2])), sep="\n")
    except (OSError, ValueError, IndexError, TypeError, subprocess.SubprocessError) as exc:
        sys.exit(f"dynamic failed: {exc}")
