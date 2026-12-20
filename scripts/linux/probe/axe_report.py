"""Recompute Rust choices from the original bot-visible inputs, then audit Lua receipts."""

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

if __package__:
    from . import match
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import match


def require(condition, message):
    if not condition:
        raise ValueError(message)


FEATURES = (
    "hp_percent",
    "enemies",
    "allies",
    "recovering",
    "tower_risk",
    "blade",
    "call",
    "hunger",
    "last",
    "fight",
    "farm",
    "push",
)


def death_summary(samples):
    """Describe the last five observed seconds, never treating a retreat order as an escape."""
    if not samples:
        return {"last_seq": None}
    end = samples[-1]["time"]
    window = [s for s in samples if end - s["time"] <= 5]
    # Time refers to sampling, not when the engine applied an action or declared death.
    retreat = next((s for s in window if s.get("sent") in ("back", "heal")), None)
    return dict(
        last_seq=window[-1]["seq"],
        last_hp=window[-1]["hp"],
        last_enemies=window[-1]["enemies"],
        last_allies=window[-1]["allies"],
        first_retreat_seq=retreat["seq"] if retreat else None,
        first_retreat_hp=retreat["hp"] if retreat else None,
        retreat_lead_seconds=round(end - retreat["time"], 3) if retreat else None,
    )


def audit(lines, run, replay, trace=None):
    inputs, receipts, casts = [], {}, {}
    score, status = None, []
    drops, sent, cancelled, cooldown = Counter(), Counter(), Counter(), Counter()
    life = seq = deaths = interrupted = 0
    samples, death_windows = [], []
    previous, active, pending = -math.inf, False, False
    purchases, levels = [], []
    emergency, shop_waits = Counter(), Counter()
    first_ten = Counter()
    times, discarded, equipment = [], {}, {}
    for line in lines:
        if not line.startswith("AXE_"):
            continue
        event, *fields = line.split()
        if event in ("AXE_LIFE", "AXE_DEAD"):
            generation, last = map(int, fields)
            entering = event == "AXE_LIFE"
            require(
                entering != active and generation == life + entering and last == seq,
                "invalid life transition",
            )
            life, active = generation, entering
            if not entering:
                deaths += 1
                death_windows.append(death_summary(samples))
                samples.clear()
                interrupted += int(pending)
                pending = False
        elif event == "AXE_IN":
            t, match_id, generation, number, *values = fields
            require(
                active
                and not pending
                and match_id == run
                and int(generation) == life
                and int(number) == seq + 1
                and len(values) == 12,
                "unexpected observation",
            )
            require(
                math.isfinite(float(t)) and float(t) >= previous, "clock regression"
            )
            previous, seq, pending = float(t), int(number), True
            inputs.append(" ".join(fields[1:]))
            times.append(previous)
            samples.append(
                dict(
                    seq=seq,
                    time=previous,
                    hp=int(values[0]),
                    enemies=int(values[1]),
                    allies=int(values[2]),
                )
            )
            if 0 <= previous < 600:
                first_ten["inputs"] += 1
                first_ten["at_most_30"] += int(int(values[0]) <= 30)
        elif event in ("AXE_OUT", "AXE_DROP", "AXE_CAST"):
            match_id, generation, number, choice, *result = fields
            require(
                active and (match_id, int(generation), int(number)) == (run, life, seq),
                "stale receipt",
            )
            if event == "AXE_CAST":
                require(
                    seq not in casts
                    and choice in ("blade", "call", "hunger")
                    and receipts.get(seq) == (choice, "sent")
                    and result in (["cooldown"], ["unknown"]),
                    "unmatched cast",
                )
                casts[seq] = result[0]
                if result == ["cooldown"]:
                    cooldown[choice] += 1
                continue
            require(pending, "duplicate reply")
            pending = False
            if event == "AXE_DROP":
                require(not result and choice in ("invalid", "expired"), "unknown drop")
                drops[choice] += 1
                discarded[seq] = choice
                continue
            (outcome,) = result
            require(
                outcome
                in ("sent", "changed", "unsafe", "unavailable", "blocked", "missing"),
                "bad receipt",
            )
            receipts[seq] = choice, outcome
            if outcome == "sent":
                sent[choice] += 1
                samples[-1]["sent"] = choice
                if 0 <= previous < 600:
                    first_ten[choice] += 1
            else:
                cancelled[outcome] += 1
        elif event == "AXE_LOCAL":
            generation, number, outcome = fields
            require(
                active
                and int(generation) == life
                and int(number) == seq
                and not pending
                and outcome in ("blocked", "missing", "sent"),
                "invalid fallback",
            )
            emergency[outcome] += 1
        elif event == "AXE_STATUS":
            generation, number, t, level, hp, gold, points, inventory = fields
            require(
                active and int(generation) == life and int(number) == seq,
                "misplaced status",
            )
            status.append(
                dict(
                    seconds=float(t),
                    level=int(level),
                    hp=int(hp),
                    gold=int(gold),
                    points=int(points),
                    equipped=inventory.split(",") if inventory != "-" else [],
                )
            )
            for item in status[-1]["equipped"]:
                equipment.setdefault(item, float(t))
        elif event in ("AXE_LEVEL", "AXE_BUY"):
            require(active and int(fields[0]) == life, "misplaced progression")
            (purchases if event == "AXE_BUY" else levels).append(fields[1])
        elif event == "AXE_SCORE":
            require(
                score is None and len(fields) == 4 and all(s.isdigit() for s in fields),
                "invalid score",
            )
            score = dict(
                zip(("last_hits", "kills", "deaths", "assists"), map(int, fields))
            )
        elif event == "AXE_SHOP_WAIT":
            item, reason = fields
            shop_waits[item + " " + reason] += 1
        else:
            raise ValueError("unrecognized event: " + event)
    require(
        inputs and receipts and status and score is not None,
        "missing observations, replies, inventory or score",
    )
    predictions = replay(inputs)
    require(len(predictions) == len(inputs), "incomplete replay")
    for i, (row, prediction) in enumerate(zip(inputs, predictions), 1):
        key = " ".join(row.split()[:3])
        require(prediction.startswith(key + " "), "replay key mismatch")
        if i in receipts:
            require(
                prediction == key + " " + receipts[i][0], f"decision mismatch at {i}"
            )
    require(
        len(receipts) + sum(drops.values()) + interrupted + int(pending) == seq,
        "unaccounted request",
    )
    example = None
    if trace is not None:
        require(1 <= trace <= seq, "unknown sequence")
        _, generation, _, *values = inputs[trace - 1].split()
        action, outcome = receipts.get(trace, (None, discarded.get(trace, "no_reply")))
        example = dict(
            seq=trace,
            life=int(generation),
            seconds=times[trace - 1],
            observation=dict(zip(FEATURES, map(int, values))),
            replay=predictions[trace - 1].split()[-1],
            received=action,
            receipt=outcome,
            spell_evidence=casts.get(trace),
        )
    return dict(
        trace=example,
        observations=seq,
        first_equipped=equipment,
        first_ten=first_ten,
        local_retreats=emergency,
        shop_waits=shop_waits,
        verified=len(receipts),
        dropped=drops,
        interrupted_by_death=interrupted,
        pending_at_end=int(pending),
        lives=life,
        observed_deaths=deaths,
        death_windows=death_windows,
        submitted=sent,
        cancelled=cancelled,
        cooldowns=cooldown,
        spells_unconfirmed=sum(
            sent[k] - cooldown[k] for k in ("call", "hunger", "blade")
        ),
        score=score,
        last_status=status[-1],
        purchases=purchases,
        level_orders=levels,
    )


def check_shop(folder, game, result):
    lua = folder / "vscripts/bots/axe_items.lua"
    if not lua.exists():
        return ["legacy_unchecked_shop"]
    shop = json.loads((folder / "shop.json").read_text())
    orders = shop["orders"]
    expected = "return {" + ",".join(json.dumps(order) for order in orders) + "}\n"
    require(
        str(shop["build"]) == game["build"] and lua.read_text() == expected,
        "shop mismatch",
    )
    purchases = result["purchases"]
    require(orders[: len(purchases)] == purchases, "purchases deviate from plan")
    result["shop"] = shop
    return []


def report(binary, folder, trace=None):
    game = match.summarize(folder, write=False)
    require(
        game["completed"] and game["lineup"] == "axe", "expected a completed Axe match"
    )
    require(
        game == json.loads((folder / "result.json").read_text()),
        "changed engine result or scripts",
    )

    def replay(rows):
        return subprocess.run(
            [str(binary), folder.name, "--replay"],
            input="\n".join(rows) + "\n",
            text=True,
            stdout=subprocess.PIPE,
            check=True,
            timeout=30,
        ).stdout.splitlines()

    with (folder / "stdout.log").open(errors="replace") as f:
        result = audit(f, folder.name, replay, trace)
    warnings = check_shop(folder, game, result)
    if (
        "item_recipe_blade_mail" in result["purchases"]
        and "item_blade_mail" not in result["first_equipped"]
    ):
        warnings.append("blade_mail_not_observed")
    if not game["probe_ok"]:
        warnings.append("failed_game_probe")
    if result["observed_deaths"] != result["score"]["deaths"]:
        warnings.append("death_count_mismatch")
    if result["dropped"].get("invalid"):
        warnings.append("invalid_response")
    result.update(
        game=game,
        warnings=warnings,
        live_sha256=hashlib.sha256((folder / "axe").read_bytes()).hexdigest(),
        replay_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
    )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="Trusted Rust build from the project")
    parser.add_argument("folder", type=Path)
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--save", action="store_true")
    output.add_argument(
        "--seq", type=int, help="Show one decision after validating the full run"
    )
    args = parser.parse_args()
    try:
        data = report(args.binary.resolve(), args.folder, args.seq)
        if args.save:
            match.save(args.folder / "axe.json", data)
        print(
            json.dumps(
                data
                if args.seq is None
                else dict(trace=data["trace"], warnings=data["warnings"]),
                indent=2,
                sort_keys=True,
                allow_nan=False,
            )
        )
        sys.exit(int(bool(data["warnings"])))
    except (
        OSError,
        ValueError,
        subprocess.SubprocessError,
        IndexError,
        KeyError,
        TypeError,
    ) as error:
        sys.exit(f"Axe audit failed: {error}")
