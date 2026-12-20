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


EXTRA = (
    "version",
    "health",
    "max_hp",
    "armor10",
    "nearest",
    "raw_dps",
    "focused_dps",
    "recent_loss",
    "isolated",
    "impact_hp",
    "blade_damage",
    "grave",
    "mail",
    "blink",
)
SPELLS = ("blade", "call", "hunger", "mail", "blink")


def percentiles(values):
    ordered = sorted(values)
    return {
        "n": len(values),
        **{
            f"p{q}": round(ordered[math.ceil(len(ordered) * q / 100) - 1], 3)
            for q in (50, 95, 99)
            if ordered
        },
    }


def thread_config(folder):
    threads = int((folder / "threads").read_text())
    requested = folder / "threads-requested"
    limit = folder / "cpu-limit"
    if not requested.exists() and not limit.exists():
        require(1 <= threads <= 4, "invalid legacy thread count")
        return threads, "legacy", 4
    mode = requested.read_text().strip()
    cap = int(limit.read_text())
    require(
        1 <= threads <= cap <= 8 and mode in ("auto", str(threads)),
        "inconsistent CPU configuration",
    )
    return threads, mode, cap


def check_cpu(lines, run, threads, scores, received, trace=None):
    """Match every logged service result and both risk counts to a serial replay."""
    it = iter(lines)
    require(
        1 <= threads <= 8 and next(it, "").strip() == f"AXE_POOL {run} {threads} 16384",
        "pool configuration mismatch",
    )
    seen = set()
    risk_times, fast_times = [], []
    state = None
    high_risk_back = 0
    for line in it:
        tag, *row, ns = line.split()
        require(
            tag == "AXE_CPU" and len(row) == 7 and ns.isdigit(), "bad service event"
        )
        number = int(row[2])
        require(
            1 <= number <= len(scores)
            and number not in seen
            and row == scores[number - 1].split()[:-1],
            "service differs from serial replay",
        )
        seen.add(number)
        if row[4] == "1":
            hold, leave = map(int, row[5:])
            require(0 <= leave <= hold <= 16384, "impossible risk counts")
            high_risk_back += int(row[3] == "back" and hold >= 4096 and leave < hold)
            if number == trace:
                state = dict(
                    hold=hold, leave=leave, cases=16384, compute_us=int(ns) / 1000
                )
        (risk_times if row[4] == "1" else fast_times).append(int(ns) / 1000)
    require(set(received) <= seen, "missing service decisions")
    return dict(
        threads=threads,
        trace=state,
        high_risk_back=high_risk_back,
        cases=16384,
        verified=len(seen),
        risk_us=percentiles(risk_times),
        fast_us=percentiles(fast_times),
    )


def exposure_deadline(values, ms, deadline):
    """Independently check Lua's 2.5s window, using logged requests only."""
    if ms < 720000:
        return -1
    enemies, allies = int(values[1]), int(values[2])
    close = int(values[16]) <= 700
    attacked = int(values[18]) > 0 or int(values[19]) > 0
    alone = not allies and (int(values[20]) or close or attacked)
    if enemies and (alone or enemies > allies + 1):
        return ms + 2500
    return deadline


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


def compare_guard(inputs, times, decisions, receipts, deaths, replay):
    """Change just the guard flag on a fixed trajectory. Never infer a saved life."""
    variants = []
    life, deadline = None, -1
    live_guard = len(inputs[0].split()) == 3 + 28  # identity and v4 fields
    for row, t in zip(inputs, times):
        run, generation, seq, *values = row.split()
        if life != generation:
            life, deadline = generation, -1
        ms = round(t * 1000)
        deadline = exposure_deadline(values, ms, deadline)
        wave = values[26] if len(values) >= 27 else "0"
        values = values[:26] + [wave]
        if live_guard:
            values[12] = "3"
        else:
            values[12] = "4"
            values.append(str(int(720000 <= ms < deadline)))
        variants.append(" ".join([run, generation, seq, *values]))
    other = replay(variants)
    require(len(other) == len(inputs), "incomplete guard comparison")
    changed, sent, original = Counter(), Counter(), Counter()
    changes = set()
    for i, (recorded, alternate) in enumerate(zip(decisions, other), 1):
        before, after = (alternate, recorded) if live_guard else (recorded, alternate)
        key, action = before.rsplit(" ", 1)
        require(key == after.rsplit(" ", 1)[0], "guard key mismatch")
        original[action] += 1
        if before == after:
            continue
        require(
            after == key + " back" and times[i - 1] >= 720,
            f"unexpected guard change at {i}: {before} -> {after}",
        )
        changes.add(i)
        changed[action] += 1
        if receipts.get(i, (None, None))[1] == "sent":
            sent[action] += 1
    windows = []
    for death in deaths:
        end = death["last_seq"]
        if not end or death["last_allies"] != 0:
            continue
        start = end
        while (
            start > 1
            and times[end - 1] - times[start - 2] <= 10
            and inputs[start - 2].split()[1] == inputs[end - 1].split()[1]
        ):
            start -= 1
        window = range(start, end + 1)
        submitted = {
            i: receipts[i][0]
            for i in window
            if i in receipts and receipts[i][1] == "sent"
        }
        contact = next((i for i in window if int(inputs[i - 1].split()[4]) > 0), None)
        retreat = next((i for i, a in submitted.items() if a in ("back", "heal")), None)
        windows.append(
            dict(
                last_seq=end,
                changed=[i for i in window if i in changes],
                first_visible_enemy_seq=contact,
                first_retreat_sent_seq=retreat,
                retreat_lead_seconds=round(times[end - 1] - times[retreat - 1], 3)
                if retreat
                else None,
                resumed_orders=[
                    i
                    for i, a in submitted.items()
                    if retreat
                    and i > retreat
                    and a in ("lane", "group", "wave", "farm", "last")
                ],
            )
        )
    return dict(
        live_guard=live_guard,
        baseline=original,
        changed_to_back=changed,
        changed_with_live_sent=sent,
        isolated_deaths=windows,
    )


def task_windows(inputs, receipts, chains, seen_at, latency):
    """Use request order, even when inventory sampling and callbacks interleave."""
    families = {
        "farm": {"last", "farm", "lane", "wave", "group", "push"},
        "retreat": {"heal", "back"},
        "initiate": {"call", "blink"},
        "other": {"blade", "fight", "hunger", "mail"},
    }
    windows = {}
    has_blink_field = len(inputs[0].split()) >= 29
    for seq, row in enumerate(inputs, 1):
        phase = (
            "blink_seen" if seen_at is not None and seq > seen_at else "blink_unseen"
        )
        if phase not in windows:
            windows[phase] = dict(
                first_seq=seq,
                observations=0,
                missing_reply=0,
                blink_offers=0 if has_blink_field else None,
                blink_outcomes=Counter() if has_blink_field else None,
                blink_samples=[],
                submitted=Counter(),
                actions=Counter(),
                vetoes=Counter(),
                chains=Counter(),
            )
        bucket = windows[phase]
        bucket["observations"] += 1
        fields = row.split()
        if has_blink_field and fields[28] == "1":
            bucket["blink_offers"] += 1
            outcome = "/".join(receipts[seq]) if seq in receipts else "no_reply"
            bucket["blink_outcomes"][outcome] += 1
            wall, game = latency.get(seq, (None, None))
            bucket["blink_samples"].append(
                dict(
                    seq=seq,
                    outcome=outcome,
                    nearest=int(fields[19]),
                    wall_ms=wall,
                    game_ms=game,
                    chain=chains.get(seq),
                )
            )
        if seq not in receipts:
            bucket["missing_reply"] += 1
            continue
        action, outcome = receipts[seq]
        if outcome != "sent":
            bucket["vetoes"][outcome] += 1
            continue
        family = next((k for k, names in families.items() if action in names), None)
        require(family is not None, "unclassified submitted action")
        bucket["submitted"][family] += 1
        bucket["actions"][action] += 1
        if seq in chains:
            bucket["chains"][chains[seq]] += 1
    return windows


def audit(
    lines,
    run,
    replay,
    trace=None,
    service=None,
    compare=False,
    tasks=False,
    *,
    lane=False,
):
    blink_seen_at = None
    inputs, receipts, casts = [], {}, {}
    latency, chains, forecasts = {}, {}, set()
    width = None
    deadline = -1
    score, status = None, []
    drops, sent, cancelled, cooldown = Counter(), Counter(), Counter(), Counter()
    life = seq = deaths = interrupted = 0
    samples, death_windows = [], []
    previous, active, pending = -math.inf, False, False
    purchases, levels, trained = [], [], []
    pending_level = None
    emergency, shop_waits = Counter(), Counter()
    first_ten = Counter()
    times, discarded, equipment = [], {}, {}
    recovering = False
    recovery_seconds = 0.0
    recovery_starts = 0
    restricted = Counter()
    for line in lines:
        if "not a teammate!" in line:
            restricted[line.split()[0].strip("'")] += 1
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
            deadline = -1
            if not entering:
                deaths += 1
                death_windows.append(death_summary(samples))
                samples.clear()
                recovering = False
                interrupted += int(pending)
                pending = False
        elif event == "AXE_IN":
            t, match_id, generation, number, *values = fields
            width = width or len(values)
            require(
                active
                and not pending
                and match_id == run
                and int(generation) == life
                and int(number) == seq + 1
                and len(values) == width
                and (
                    width == 12
                    or (width == 26 and values[12] == "2")
                    or (width == 27 and values[12] == "3")
                    or (width == 28 and values[12] == "4")
                ),
                "unexpected observation",
            )
            require(
                math.isfinite(float(t)) and float(t) >= previous, "clock regression"
            )
            if width == 28:
                ms = round(float(t) * 1000)
                deadline = exposure_deadline(values, ms, deadline)
                require(
                    values[27] == str(int(720000 <= ms < deadline)),
                    "wrong exposure window",
                )
            # Only the distance between successive observations in the same life.
            # No time is inferred while dead or after the final observation.
            if recovering:
                recovery_seconds += max(0.0, float(t) - max(previous, 0.0))
            if values[3] == "1" and not recovering and float(t) >= 0:
                recovery_starts += 1
            recovering = values[3] == "1"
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
        elif event in ("AXE_LATENCY", "AXE_CHAIN", "AXE_FORECAST"):
            match_id, generation, number, *rest = fields
            require(
                width in (26, 27, 28)
                and active
                and (match_id, int(generation), int(number)) == (run, life, seq),
                "stale action detail",
            )
            if event == "AXE_LATENCY":
                wall, game_ms = map(float, rest)
                require(
                    pending
                    and seq not in latency
                    and 0 <= wall <= 350.001
                    and 0 <= game_ms <= 850.001,
                    "invalid latency",
                )
                latency[seq] = (wall, game_ms)
            elif event == "AXE_FORECAST":
                require(
                    pending and not rest and seq not in forecasts, "invalid forecast"
                )
                forecasts.add(seq)
            else:
                (state,) = rest
                prev = chains.get(seq)
                require(
                    receipts.get(seq) == ("blink", "sent")
                    and casts.get(seq) == "cooldown"
                    and (
                        (prev is None and state in ("sent", "cancelled"))
                        or (prev == "sent" and state in ("cooldown", "unknown"))
                    ),
                    "invalid blink follow-up",
                )
                chains[seq] = state
        elif event in ("AXE_OUT", "AXE_DROP", "AXE_CAST"):
            match_id, generation, number, choice, *result = fields
            require(
                active and (match_id, int(generation), int(number)) == (run, life, seq),
                "stale receipt",
            )
            if event == "AXE_CAST":
                require(
                    seq not in casts
                    and choice in SPELLS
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
                if item == "item_blink" and blink_seen_at is None:
                    blink_seen_at = seq
        elif event in ("AXE_LEVEL", "AXE_BUY"):
            require(active and int(fields[0]) == life, "misplaced progression")
            if event == "AXE_BUY":
                purchases.append(fields[1])
            else:
                levels.append(fields[1])
                pending_level = fields[1]
        elif event == "AXE_TRAINED":
            generation, name, level, before, after = fields
            require(
                active
                and int(generation) == life
                and pending_level == name
                and int(level) > 0
                and int(before) > 0
                and int(after) >= 0,
                "invalid level confirmation",
            )
            pending_level = None
            trained.append(
                dict(
                    name=name,
                    level=int(level),
                    points_before=int(before),
                    points_after=int(after),
                )
            )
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
        inputs and receipts and status, "missing observations, replies or inventory"
    )
    if lane:
        require(score is None, "unexpected final score in lane trial")
    else:
        require(score is not None, "missing final score")
    if width in (26, 27, 28):
        require(latency.keys() == receipts.keys(), "missing latency")
        require(
            all(receipts.get(k) == ("last", "sent") for k in forecasts),
            "unexpected last-hit forecast",
        )
    predictions = replay(inputs)
    cpu = service(inputs, receipts) if service and width in (26, 27, 28) else None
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
    comparison = None
    if compare:
        require(width in (26, 27, 28), "guard requires v2 or later")
        comparison = compare_guard(
            inputs, times, predictions, receipts, death_windows, replay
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
            observation=dict(
                zip(FEATURES + EXTRA + ("wave", "recently_exposed"), map(int, values))
            ),
            latency_ms=latency.get(trace),
            chain=chains.get(trace),
            risk=cpu["trace"] if cpu else None,
            replay=predictions[trace - 1].split()[-1],
            received=action,
            receipt=outcome,
            spell_evidence=casts.get(trace),
        )
    result = dict(
        trace=example,
        guard_comparison=comparison,
        teammate_only_warnings=restricted,
        cpu=cpu,
        wall_ms=percentiles([x[0] for x in latency.values()]),
        game_ms=percentiles([x[1] for x in latency.values()]),
        predicted_last_orders=len(forecasts),
        recovery_starts=recovery_starts,
        recovery_game_seconds=round(recovery_seconds, 3),
        blink_followup=Counter(chains.values()),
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
        spells_unconfirmed=sum(sent[k] - cooldown[k] for k in SPELLS),
        score=score,
        last_status=status[-1],
        purchases=purchases,
        level_orders=levels,
        trained=trained,
    )
    if tasks:
        result["task_windows"] = task_windows(
            inputs, receipts, chains, blink_seen_at, latency
        )
    return result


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


def replay_log(binary, folder, trace=None, compare=False, tasks=False, *, lane=False):
    def replay(rows, mode="--replay"):
        return subprocess.run(
            [str(binary), folder.name, mode] + (["1"] if mode == "--scores" else []),
            input="\n".join(rows) + "\n",
            text=True,
            stdout=subprocess.PIPE,
            check=True,
            timeout=30,
        ).stdout.splitlines()

    def service(inputs, received):
        threads, requested, limit = thread_config(folder)
        with (folder / "axe.log").open() as events:
            cpu = check_cpu(
                events,
                folder.name,
                threads,
                replay(inputs, "--scores"),
                received,
                trace,
            )
            cpu.update(requested=requested, limit=limit)
            return cpu

    with (folder / "stdout.log").open(errors="replace") as f:
        return audit(f, folder.name, replay, trace, service, compare, tasks, lane=lane)


def report(binary, folder, trace=None, compare=False, tasks=False):
    game = match.summarize(folder, write=False)
    require(
        game["completed"] and game["lineup"] == "axe", "expected a completed Axe match"
    )
    require(
        game == json.loads((folder / "result.json").read_text()),
        "changed engine result or scripts",
    )
    result = replay_log(binary, folder, trace, compare, tasks)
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
        "--tasks",
        action="store_true",
        help="Group verified orders before and after Blink first appears in inventory",
    )
    output.add_argument(
        "--compare-guard",
        action="store_true",
        help="Compare retreat decisions on the same recorded inputs",
    )
    output.add_argument(
        "--seq", type=int, help="Show one decision after validating the full run"
    )
    args = parser.parse_args()
    try:
        data = report(
            args.binary.resolve(), args.folder, args.seq, args.compare_guard, args.tasks
        )
        if args.tasks:
            data = dict(
                run=args.folder.name,
                observations=data["observations"],
                score=data["score"],
                first_equipped=data["first_equipped"],
                task_windows=data["task_windows"],
                warnings=data["warnings"],
            )
        if args.compare_guard:
            data = dict(
                run=args.folder.name,
                observations=data["observations"],
                warnings=data["warnings"],
                **data["guard_comparison"],
            )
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
