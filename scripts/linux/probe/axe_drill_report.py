"""Require actual engine evidence in addition to orders in the isolated Axe drill."""

import argparse
import json
from pathlib import Path


def events(lines):
    for line in lines:
        if any(
            bad in line
            for bad in (
                "Script Runtime Error",
                "Script Compile Error",
                "AXE_DROP",
                "cannot be seen",
                "not a teammate",
                "FATAL ERROR",
                "currently running bot",
            )
        ):
            raise ValueError(line)
        fields = line.split()
        if fields:
            yield fields


def check(lines):
    stamps, steps = {}, []
    blink = None
    for fields in events(lines):
        if fields[0] == "MIND_DRILL":
            event = fields[1]
            if event in stamps:
                raise ValueError("duplicate server event")
            stamps[event] = float(fields[2]) if len(fields) > 2 else 0
        elif (
            fields[0] == "AXE_OUT"
            and fields[-1] == "sent"
            and fields[-2] in ("blink", "mail", "blade")
        ):
            if fields[-2] == "blink":
                blink = fields[1:4]
            steps.append(fields[-2])
        elif fields[0] == "AXE_CHAIN":
            if fields[1:4] != blink:
                raise ValueError("chain not linked to original blink")
            steps.append(fields[-1])
        elif fields[0] == "MIND_AXE_DRILL_END":
            steps.append(fields[1])
    if steps != ["blink", "sent", "cooldown", "mail", "blade", "ok"]:
        raise ValueError(f"unexpected action trace {steps}")
    if list(stamps) != ["setup", "taunted", "reflecting", "threshold", "blade"] or not (
        0
        <= stamps["taunted"]
        <= stamps["reflecting"]
        <= stamps["threshold"]
        <= stamps["blade"]
        <= 16
    ):
        raise ValueError(f"missing server confirmation {stamps}")
    return stamps


TALENTS = (
    "special_bonus_unique_axe_8",
    "special_bonus_unique_axe_7",
    "special_bonus_strength_15",
    "special_bonus_unique_axe_2",
)
GEAR = {
    "item_bracer",
    "item_phase_boots",
    "item_blade_mail",
    "item_blink",
    "item_sange_and_yasha",
    "item_basher",
}


def check_growth(lines, shop):
    purchases, learned, markers = [], [], []
    tiers = {}
    state = None
    for fields in events(lines):
        if fields[0] == "AXE_BUY":
            purchases.append(fields[2])
        elif fields[0] == "AXE_LEVEL" and fields[2] in TALENTS:
            learned.append(fields[2])
        elif fields[:2] == ["MIND_GROW", "setup"]:
            markers.append("setup")
        elif fields[:2] == ["MIND_GROW", "state"]:
            if markers != ["setup"]:
                raise ValueError("state outside drill")
            state = fields[2:]
            _, level, _, _, _, talents, _ = state
            if talents != "-":
                for name in talents.split(","):
                    tiers.setdefault(name, int(level))
        elif fields[0] == "MIND_AXE_DRILL_END":
            markers.append(fields[1])
    if markers != ["setup", "ok"] or not state:
        raise ValueError(f"incomplete growth drill: {markers} {state}")
    if not shop["growth"] or shop["orders"] != purchases or not purchases:
        raise ValueError("purchases deviate from plan")
    seconds, level, gold, points, radius, talents, gear = state
    if (int(level), int(points), int(radius)) != (25, 0, 385):
        raise ValueError(f"unexpected hero state: {state}")
    if (
        tiers != dict(zip(TALENTS, (10, 15, 20, 25)))
        or tuple(learned) != TALENTS
        or set(talents.split(",")) != set(TALENTS)
    ):
        raise ValueError(f"talent mismatch: {learned} vs {talents}")
    if set(gear.split(",")) != GEAR:
        raise ValueError(f"unexpected active slots: {gear}")
    return dict(
        seconds=float(seconds),
        talent_levels=tiers,
        level=int(level),
        points=int(points),
        gold=int(gold),
        radius=int(radius),
        talents=talents.split(","),
        equipped=gear.split(","),
        purchases=len(purchases),
        late_cost=shop["late_cost"],
        build=shop["build"],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("log", type=Path)
    parser.add_argument("--growth", action="store_true")
    args = parser.parse_args()
    with args.log.open(errors="replace") as stream:
        if args.growth:
            shop = json.loads((args.log.parent / "shop.json").read_text())
            print(json.dumps(check_growth(stream, shop), indent=2))
        else:
            print("Axe drill passed", check(stream))
