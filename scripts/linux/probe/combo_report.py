"""Recompute the pre-cast forecast and verify two real casts against the engine."""

import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from duo_report import ERRORS, require

SAP = "bane_brain_sap"
BLADE = "axe_culling_blade"
MODES = ("sap-first", "blade-first", "expire")
TAGS = ("SETUP", "OBS", "FORECAST", "CAST", "IMPACT", "CAST", "IMPACT", "FINAL", "COMBO_END")
REJECTION = "Client (account 0) tried to execute invalid order (20). Unit is dead."


def events(lines):
    active = warning = False
    records = []
    for line in lines:
        if line == REJECTION and len(records) == 7 and records[6][3] == "0" and not warning:
            warning = True
            continue
        require(not any(msg in line for msg in ERRORS), line[:140])
        if "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS" in line:
            require(not active, "game restarted")
            active = True
        if line.startswith("MIND_"):
            tag, *fields = line[5:].split()
            require(active and len(records) < len(TAGS) and tag == TAGS[len(records)], "unexpected " + tag)
            records.append(fields)
    require(len(records) == len(TAGS) and records[-1] == ["ok"], "incomplete combo")
    return records, warning


def check(binary, table, lines, mode):
    require(mode in MODES, "unknown schedule")
    rows, warning = events(lines)
    setup, obs, forecast, cast1, hit1, cast2, hit2, final, _ = rows
    t, label, regen, cap, sap, blade = setup
    require(9 <= float(t) < 9.1 and label == mode and float(regen) == 3.05, "wrong case or regen")
    require(
        [cap, sap, blade] == ["760", "1", "1"] and obs[1:] == ["350", cap, sap, blade, "1", "0"],
        "wrong initial observation",
    )
    seen, received, latency = map(float, (obs[0], forecast[0], forecast[1]))
    require(10 <= seen <= received < float(cast1[0]) and 0 <= latency < 0.150, "late prediction")
    # No schedule, actual order, hit points after the first hit or server-only labels in the replay.
    request = "1 " + " ".join(obs[1:]) + "\n"
    replay = subprocess.check_output([binary, "--combo", str(table)], input=request.encode(), timeout=10)
    values = replay.decode().split()
    require(values == forecast[2:] and len(values) == 18 and tuple(values[::6]) == MODES, "replay differs")
    offset = MODES.index(mode) * 6
    low, high, final_low, final_high = map(int, values[offset + 1 : offset + 5])
    verdict = values[offset + 5]
    order = (SAP, BLADE) if mode == "sap-first" else (BLADE, SAP)
    impacts = []
    for i, (cast, hit, ability) in enumerate(zip((cast1, cast2), (hit1, hit2), order)):
        order_t, skill, start_hp, start_grave, rate = cast
        stamp, source, amount, hp, grave, sample_t, sample_hp, sample_grave = hit
        start, time, sample = map(float, (order_t, stamp, sample_t))
        loss, after, before = map(int, (amount, hp, sample_hp))
        expected_grave = int(i == 0 or mode != "expire")
        require(skill == source == ability and float(rate) == 3.05, "wrong spell or regeneration")
        require(
            0 <= start - (11.5 + 1.2 * i) < 0.1
            and start < sample <= time < start + 0.5
            and time - sample < 0.07,
            "wrong cast or sample time",
        )
        require(int(start_grave) == int(sample_grave) == expected_grave, "wrong pre-hit protection")
        # A lethal execution can remove Grave before entity_hurt is delivered.
        require(
            int(grave) in (0, 1) and (int(grave) == expected_grave or (ability == BLADE and after == 0)),
            "wrong post-hit protection",
        )
        initial = loss + after
        require(loss > 0 and int(start_hp) <= before <= initial <= before + 1, "inconsistent HP sample")
        if i == 0:
            require(initial == int(start_hp) == 350 and after == low, "first impact differs")
        else:
            require(
                low <= int(start_hp) <= initial <= high and final_low <= after <= final_high,
                "second impact outside forecast",
            )
        impacts.append(
            dict(
                spell=ability,
                time=time,
                hp_before=initial,
                hp_after=after,
                loss=loss,
                grave_before=bool(expected_grave),
                grave_after=bool(int(grave)),
            )
        )
    end, alive, later, sap_cd, blade_cd = final
    alive, later = int(alive), int(later)
    require(13.6 <= float(end) < 13.7 and float(end) > impacts[-1]["time"], "bad final time")
    require(
        (verdict, alive) in (("alive", 1), ("dead", 0))
        and alive == int(after > 0)
        and (after <= later <= after + 4 if alive else later == 0),
        "wrong survival",
    )
    require(
        14 < float(sap_cd) < 18
        and (float(blade_cd) == 0 if mode == "sap-first" else 77 < float(blade_cd) < 80),
        "wrong cooldown or execution",
    )
    return dict(
        case=mode,
        forecast=verdict,
        before_second=[low, high],
        predicted_final=[final_low, final_high],
        impacts=impacts,
        alive=bool(alive),
        later_hp=later,
        latency_ms=round(latency * 1000, 3),
        post_death_rejection=warning,
    )


def report(binary, folder):
    def read(name):
        return (folder / name).read_text().strip()

    require(read("lineup") == "combo" and read("profile") == "standard", "wrong experiment")
    build = subprocess.check_output([binary, "--build"], timeout=10).decode().strip()
    require(read("build-id") == build, "wrong build")
    lines = (folder / "stdout.log").read_text(errors="replace").splitlines()
    result = check(binary, folder / "numbers.tsv", lines, read("combo-case"))
    return dict(run=folder.name, build=build, timescale=int(read("timescale")), **result)


if __name__ == "__main__":
    try:
        print(json.dumps(report(str(Path(sys.argv[1]).resolve()), Path(sys.argv[2])), sort_keys=True))
    except (OSError, ValueError, IndexError, subprocess.SubprocessError) as exc:
        sys.exit(f"combo failed: {exc}")
