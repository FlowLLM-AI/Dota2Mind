"""Check visible inputs, pre-hit Rust replies, engine returns, HP changes and death evidence."""

import math
from collections import defaultdict
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from duo_report import ERRORS, require

CASES = range(1, 11)


def parse(lines):
    data = defaultdict(list)
    current = 0
    post_death = False
    active = done = False
    for line in lines:
        # This build logs a single rejected order just after Lycan dies.
        # No bot issues orders. Accept only this exact diagnostic after the lethal event.
        if (
            line == "Client (account 0) tried to execute invalid order (20). Unit is dead."
            and current == 10
            and not done
            and not post_death
            and not data[10, "RESULT"]
            and len(data[10, "DAMAGE_EVENT"]) == 1
            and data[10, "DAMAGE_EVENT"][0][1:] == ["axe_culling_blade", "275", "0"]
        ):
            post_death = True
            continue
        require(not any(msg in line for msg in ERRORS), line[:140])
        if "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS" in line:
            active = True
        if not line.startswith("MIND_"):
            continue
        require(active and not done, "out-of-game record")
        if line == "MIND_DAMAGE_END ok":
            done = True
            continue
        tag, index, *parts = line[5:].split()
        require(
            tag in ("DMG", "PRED", "DEF", "HIT", "DAMAGE_EVENT", "RESULT", "REGEN"),
            f"unknown event {tag}",
        )
        if tag == "DMG":
            current += 1
        require(int(index) == current and current in CASES, "out-of-order sample")
        data[current, tag].append(parts)
    require(done and current == len(CASES), "unfinished damage fixture")
    return data, post_death


def only(data, key):
    require(len(data[key]) == 1, f"missing or duplicate {key}")
    return data[key][0]


def numbers(fields):
    result = list(map(float, fields))
    require(all(map(math.isfinite, result)), "nonfinite value")
    return result


def check(binary, table, lines, grave_final):
    data, post_death = parse(lines)
    request = "".join(" ".join(only(data, (i, "DMG"))[1:10]) + "\n" for i in CASES)
    output = subprocess.check_output([binary, "--damage", str(table)], input=request.encode(), timeout=10)
    predictions = output.decode().splitlines()
    require(len(predictions) == len(CASES), "wrong number of estimates")
    results = []
    boundary_stats = set()
    for i, prediction in zip(CASES, predictions):
        t, actor, level, hp, armor, mr, amp, pipe, grave, kaya, _, _, _ = numbers(only(data, (i, "DMG")))
        received, kind, *values = only(data, (i, "PRED"))
        require(" ".join([kind, *values]) == prediction, f"round {i}: replay differs")
        values = numbers(values)
        when, before, defense, base_mr, protected, barrier = numbers(only(data, (i, "DEF")))
        end, alive, after, cd = numbers(only(data, (i, "RESULT")))
        require(
            0 <= t - (2 + 6 * (i - 1)) < 0.35
            and t <= float(received) < when < end
            and abs(when - (3.5 + 6 * (i - 1))) < 0.1
            and abs(end - when - 1) < 0.1,
            "late or invalid prediction",
        )
        require(
            (actor, level) == ((1, 4) if i < 8 else (2, 1))
            and before == hp
            and defense == armor == {2: 15, 3: -9}.get(i, 3)
            and amp == 0
            and kaya == (6 if i == 5 else 0)
            and protected == grave == int(i in (7, 9) or (i == 10 and grave_final))
            and barrier == pipe == int(i == 6),
            f"round {i}: wrong fixture",
        )
        require(
            abs(base_mr - (52.875 if i == 4 else 27.875)) < 0.01
            and abs(mr - (0.46916 if i == 6 else base_mr / 100)) < 0.0001,
            "wrong magic resistance",
        )
        hits = data[i, "HIT"]
        events = data[i, "DAMAGE_EVENT"]
        if i <= 7:
            require(alive == 1 and cd == 0 and not data[i, "REGEN"], "unexpected lethal hit or blade")
            if i <= 5:
                require(kind == "hits" and hp == 760, "wrong damage trial")
                raw, low, high, magic, pure = values
                expected = [(1, raw, [low, high])] * 8 + [(2, raw, [magic]), (4, raw, [pure])]
            elif i == 6:
                require(kind == "fresh_pipe" and hp == 760, "wrong Pipe trial")
                raw, first, second, left = values
                require(first == left == 0 and second > 0, "expected partial depletion then overflow")
                expected = [(2, raw, [first]), (2, 2 * raw, [second])]
            else:
                require(kind == "grave" and hp == 200, "wrong Grave trial")
                raw, incoming, loss = values
                require(loss == 199, "Grave must leave one HP")
                expected = [(4, raw, [incoming])]
            require(len(events) == len(hits) == len(expected), "missing damage event or pulse")
            blocked = 0
            for hit, event, (damage_type, size, options) in zip(hits, events, expected):
                stamp, actual_type, value, initial, actual, final = numbers(hit)
                event_t, name, event_loss, health = event
                require(
                    actual_type == damage_type
                    and value == size
                    and initial == hp
                    and float(event_t) == stamp == when
                    and name == "bane_brain_sap",
                    f"round {i}: pulse identity",
                )
                require(min(abs(actual - v) for v in options) <= 0.001, f"round {i}: damage mismatch")
                if actual_type == 1 and abs(actual - options[0]) <= 0.001:
                    blocked += 1
                require(
                    float(health) == final
                    and initial - final == float(event_loss)
                    and initial - final == (loss if i == 7 else math.ceil(actual)),
                    f"round {i}: HP and event disagree",
                )
            if i <= 5:
                results.append(f"{i} {prediction} blocked={blocked}/8")
            else:
                results.append(f"{i} {prediction} last_hp_loss={int(initial - final)}")
        else:
            require(kind == "blade" and hp == (275 if i == 10 else 276) and not hits, "wrong blade setup")
            raw, kill, remaining = values
            stamp, name, amount, health = only(data, (i, "DAMAGE_EVENT"))
            regen, max_hp = numbers(only(data, (i, "REGEN")))
            boundary_stats.add((regen, max_hp))
            require(
                len(boundary_stats) == 1
                and (regen, max_hp) in ((3.05, 760), (0, 450))
                and (regen != 0 or after == remaining)
                and name == "axe_culling_blade"
                and when < float(stamp) < end
                and raw == float(amount) == 275
                and float(health) == remaining == hp - float(amount),
                "wrong blade impact",
            )
            require(
                alive == 1 - kill
                and (
                    (kill == 1 and after == cd == 0) or (kill == 0 and after >= remaining > 0 and cd > 79)
                ),
                "wrong death or reset",
            )
            results.append(f"{i} {prediction} hp={int(hp)} grave={int(grave)} cd={cd:g}")
    if post_death:
        results.append("warning: rejected order 20 after lethal Culling Blade")
    return results


def report(binary, folder):
    require((folder / "lineup").read_text().strip() == "damage", "wrong lineup")
    require(
        (folder / "build-id").read_text().strip()
        == subprocess.check_output([binary, "--build"], timeout=10).decode().strip(),
        "wrong build",
    )
    mode = (folder / "grave").read_text().strip()
    require(mode in ("true", "false"), "unknown final protection")
    lines = (folder / "stdout.log").read_text(errors="replace").splitlines()
    return check(binary, folder / "numbers.tsv", lines, mode == "true")


if __name__ == "__main__":
    try:
        print(*report(str(Path(sys.argv[1]).resolve()), Path(sys.argv[2])), sep="\n")
    except (OSError, ValueError, IndexError, subprocess.SubprocessError) as exc:
        sys.exit(f"damage failed: {exc}")
