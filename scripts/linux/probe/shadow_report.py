"""Audit advisory Rust forecasts against a complete OpenHyperAI match. No orders are issued."""

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from typing import NamedTuple
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import match
import shadow_holdout

SPELL = {1: "bane_brain_sap", 2: "axe_culling_blade"}
MAX_RTT_MS = 150
MAX_FLIGHT = 3.0


def require(condition, message):
    if not condition:
        raise ValueError(message)


def number(value):
    x = float(value)
    require(math.isfinite(x) and x >= 0, "bad clock or delay")
    return x


def mean(values):
    return round(sum(values) / len(values), 3) if values else None


def fraction(a, b):
    return round(a / b, 4) if b else None


class Hit(NamedTuple):
    time: float
    actor: int
    target: int
    spell: str
    damage: int
    hp: int


def parse(lines, rejected=()):
    failures = set()
    pending = Counter(rejected)
    actors, requests, replies, hits, deaths = {}, {}, {}, [], []
    active = ended = False
    for index, line in enumerate(lines):
        line = line.rstrip()
        if line == match.STATE + "GAME_IN_PROGRESS'":
            active = True
        if line == match.STATE + "POST_GAME'":
            ended = True
        if not line.startswith("MIND_SH_"):
            continue
        # Some inflictors have an empty name. Preserve the space-delimited field.
        tag, *parts = line[8:].split(" ")
        require(active, "record before game")
        if tag == "HERO":
            actor, hero = parts
            require(int(actor) not in actors and not ended, "duplicate/late actor")
            actors[int(actor)] = hero
        elif tag in ("IN", "OUT"):
            key = tuple(parts[:4])
            actor, kind, t, target = key
            require(
                kind in ("cast", "risk") and int(actor) in SPELL and 5 <= int(target) < 10,
                "invalid identity",
            )
            when = number(t)
            if tag == "IN":
                require(not ended and key not in requests, "duplicate/late request")
                require(len(parts) == (15 if kind == "cast" else 11), "malformed input")
                requests[key] = " ".join(parts)
            else:
                received, latency = map(number, parts[4:6])
                require(
                    key in requests and key not in replies and key not in failures and received >= when,
                    "invalid reply",
                )
                replies[key] = (received, latency, parts[6:])
        elif tag == "BAD":
            key = tuple(parts)
            require(
                key in requests
                and key not in replies
                and key not in failures
                and key[1] == "risk"
                and pending[requests[key]] == 1,
                "unverified bad reply",
            )
            all_dps, focus = map(float, requests[key].split()[8:10])
            require(
                math.isfinite(all_dps) and math.isfinite(focus) and (focus < 0 or all_dps < focus),
                "unexpected risk error",
            )
            pending[requests[key]] -= 1
            failures.add(key)
        elif tag == "HIT":
            t, actor, target, name, damage, hp = parts
            h = Hit(number(t), int(actor), int(target), name, int(damage), int(hp))
            require(
                0 <= h.actor < 10
                and 0 <= h.target < 10
                and (h.actor < 5) != (h.target < 5)
                and h.damage >= 0
                and h.hp >= 0,
                "invalid damage event",
            )
            if not ended:
                hits.append(h)
        elif tag == "DEATH":
            t, actor, target = parts
            require(-1 <= int(actor) < 10 and 0 <= int(target) < 10, "invalid death")
            if not ended:
                deaths.append((number(t), int(actor), int(target)))
        else:
            raise ValueError(f"shadow error on line {index + 1}: {line[:150]}")
    expected = {i: "npc_dota_hero_" + v for i, v in enumerate(match.ORDERS["shadow"])}
    require(not any(pending.values()), "missing rejection witness")
    require(actors == expected, "server roster mismatch")
    require(requests and hits, "missing observations or damage")
    return requests, replies, sorted(hits, key=lambda h: h.time), deaths


def replay(binary, table, requests, replies):
    # Send exactly the visible observations, never the witness rows.
    text = "\n".join(requests.values()) + "\n"
    decoded = subprocess.check_output([binary, "--shadow", str(table)], input=text.encode(), timeout=30)
    output = decoded.decode().splitlines()
    require(len(output) == len(requests), "incomplete replay")
    for key, line in zip(requests, output):
        parts = line.split()
        require(tuple(parts[:4]) == key, "wrong replay key")
        if key in replies:
            require(parts[4:] == replies[key][2], "Rust replay mismatch: " + " ".join(key))


def confusion(pairs):
    result = Counter(
        ("tp" if truth else "fp") if pred else ("fn" if truth else "tn") for pred, truth in pairs
    )
    n = len(pairs)
    tp, fp, fn, tn = [result[k] for k in ("tp", "fp", "fn", "tn")]
    return dict(
        n=n,
        tp=tp,
        fp=fp,
        fn=fn,
        tn=tn,
        accuracy=fraction(tp + tn, n),
        precision=fraction(tp, tp + fp),
        recall=fraction(tp, tp + fn),
        always_negative=fraction(tn + fp, n),
    )


def cast_scores(rows):
    valid = [r for r in rows if r["status"] == "timely"]
    other = [r for r in valid if r["intervening_damage"] > 0]
    alone = [r for r in valid if not r["intervening_damage"]]
    return dict(
        orders=len(rows),
        timely_fraction=fraction(len(valid), len(rows)),
        with_other_damage=len(other),
        hp_mae_with_other_damage=mean([abs(r["hp_after"] - r["predicted_hp"]) for r in other]),
        hp_mae_without_other_damage=mean([abs(r["hp_after"] - r["predicted_hp"]) for r in alone]),
        status=dict(Counter(r["status"] for r in rows)),
        lethal=confusion([(r["predicted_hp"] == 0, r["hp_after"] == 0) for r in valid]),
        # Same eligible casts, without projecting movement or regeneration.
        hp_only=confusion([(r["hp"] <= r["amount"], r["hp_after"] == 0) for r in valid]),
        hp_only_oha_amount=confusion([(r["hp"] <= r["oha"], r["hp_after"] == 0) for r in valid]),
        mean_abs_hp_error=mean([abs(r["hp_after"] - r["predicted_hp"]) for r in valid]),
        mean_abs_timing_error_s=mean([abs(r["hit_delay"] - r["predicted_delay"]) for r in valid]),
        exact_damage=sum(r["loss"] == r["predicted_loss"] for r in valid),
        mean_abs_damage_error=mean([abs(r["loss"] - r["predicted_loss"]) for r in valid]),
        different_amounts=sum(
            r.get("oha") is not None and r.get("amount") is not None and r["oha"] != r["amount"]
            for r in rows
        ),
    )


def casts(requests, replies, hits, deaths):
    # Pair by player, victim, spell and time. Never disambiguate using damage or the verdict.
    observed = defaultdict(list)
    for i, h in enumerate(hits):
        if SPELL.get(h.actor) == h.spell:
            observed[h.actor, h.target].append(i)
    choices = {}
    for key in requests:
        a, kind, t, b = key
        if kind == "cast":
            choices[key] = [
                i for i in observed[int(a), int(b)] if 0 < hits[i].time - float(t) <= MAX_FLIGHT
            ]
    uses = Counter(i for indices in choices.values() for i in indices)
    links = set()
    rows = []
    for key, candidates in choices.items():
        a, _, t, b = key
        fields = requests[key].split()
        row = dict(
            actor=int(a),
            time=float(t),
            target=int(b),
            level=int(fields[4]),
            hp=int(fields[5]),
            live=int(fields[8]),
            oha=int(fields[9]),
            spell=SPELL[int(a)],
        )
        rows.append(row)
        reply = replies.get(key)
        if reply:
            received, latency, values = reply
            row.update(received=received, rtt_ms=latency)
            if values != ["unknown"]:
                base, amount, delay, before, after = values
                row.update(
                    base=int(base),
                    amount=int(amount),
                    predicted_delay=number(delay),
                    predicted_before=int(before),
                    predicted_hp=int(after),
                    predicted_loss=int(before) - int(after),
                )
        if not candidates:
            row["target_died_in_window"] = any(
                float(t) < d <= float(t) + MAX_FLIGHT and victim == int(b) for d, _, victim in deaths
            )
            row["status"] = "no_impact"
            continue
        if len(candidates) != 1 or uses[candidates[0]] != 1:
            row["status"] = "ambiguous"
            continue
        i = candidates[0]
        links.add(i)
        h = hits[i]
        row.update(hit_time=h.time, hit_delay=round(h.time - float(t), 3), loss=h.damage, hp_after=h.hp)
        death = any(
            abs(d - h.time) < 0.07 and src == h.actor and dst == h.target for d, src, dst in deaths
        )
        row["death_confirmed"] = death
        row["intervening_damage"] = sum(
            x.damage for x in hits if x.target == h.target and float(t) < x.time < h.time
        )
        if not reply:
            status = "no_reply"
        elif values == ["unknown"]:
            status = "unknown"
        elif received >= h.time:
            status = "not_before_hit"
        elif latency >= MAX_RTT_MS:
            status = "expired"
        elif death != (h.hp == 0):
            status = "death_conflict"
        else:
            status = "timely"
        row["status"] = status
    by_spell = {}
    for actor, spell in SPELL.items():
        count = sum(len(v) for (a, _), v in observed.items() if a == actor)
        linked = sum(hits[i].actor == actor for i in links)
        by_spell[spell] = dict(
            cast_scores([r for r in rows if r["actor"] == actor]),
            observed_impacts=count,
            unlinked_impacts=count - linked,
        )
    return dict(summary=cast_scores(rows), by_spell=by_spell, events=rows)


def risk_scores(rows):
    return dict(
        windows=len(rows),
        followed=confusion([(r["nearby"], r["followed"]) for r in rows]),
        hp_lost_mean=mean([r["damage"] for r in rows]),
        focus_mae=mean([abs(r["focus"] - r["damage"]) for r in rows]),
        all_in_range_mae=mean([abs(r["exposed"] - r["damage"]) for r in rows]),
        any_damage=confusion([(r["focus"] > 0, r["damage"] > 0) for r in rows]),
        deaths=sum(r["died"] for r in rows),
    )


def risks(requests, replies, hits, deaths, end):
    clock = [h.time for h in hits]
    reasons = Counter()
    until = defaultdict(float)
    rows = []
    for key, obs in requests.items():
        a, kind, t, b = key
        if kind != "risk":
            continue
        actor, target = int(a), int(b)
        if key not in replies:
            reasons["no_reply"] += 1
            continue
        start, latency, values = replies[key]
        stop = start + 3
        if latency >= MAX_RTT_MS:
            reasons["expired"] += 1
        elif stop > end:
            reasons["truncated"] += 1
        elif start < until[actor]:
            reasons["overlap"] += 1
        elif any(float(t) < d <= start and victim in (actor, target) for d, _, victim in deaths):
            reasons["stale"] += 1
        else:
            until[actor] = stop
            focus, exposed, nearby = map(int, values)
            window = hits[bisect_right(clock, start) : bisect_right(clock, stop)]
            # Only direct hero-to-hero damage. Do not confuse a nearby teammate with a confirmed hit.
            damage = sum(h.damage for h in window if h.target == actor)
            followed = any(
                h.actor < 5
                and h.actor != actor
                and h.target == target
                and h.damage > 0
                and h.time <= start + 2
                for h in window
            )
            died = any(start < d <= stop and victim == actor for d, _, victim in deaths)
            rows.append(
                dict(
                    actor=actor,
                    target=target,
                    mode=obs.split()[4],
                    time=float(t),
                    start=start,
                    hp=int(obs.split()[5]),
                    distance=round(number(obs.split()[7]), 1),
                    ally_eta=round(number(obs.split()[10]), 3),
                    focus=focus,
                    exposed=exposed,
                    nearby=bool(nearby),
                    followed=followed,
                    damage=damage,
                    died=died,
                )
            )
    return dict(
        summary=risk_scores(rows),
        excluded=dict(reasons),
        by_mode={
            mode: risk_scores([r for r in rows if r["mode"] == mode])
            for mode in ("attack", "retreat", "other")
        },
        by_actor={str(a): sum(r["actor"] == a for r in rows) for a in SPELL},
        events=rows,
    )


def report(binary, folder):
    game = match.summarize(folder, write=False)
    require(
        game["completed"] and game["profile"] == "standard" and game["lineup"] == "shadow",
        f"not a completed standard shadow game: {game['problems']}",
    )
    saved = json.loads((folder / "result.json").read_text())
    for key in (
        "run",
        "build",
        "timescale",
        "profile",
        "lineup",
        "script_sha256",
        "draft_sha256",
        "heroes",
        "completed",
        "winner",
        "game_seconds",
        "probe_ok",
    ):
        require(game[key] == saved[key], "archived game mismatch: " + key)
    build = subprocess.check_output([binary, "--build"], timeout=10).decode().strip()
    require(game["build"] == build, "wrong build")
    service = (folder / "shadow.log").read_text().splitlines()
    prefix = "shadow: invalid risk input "
    rejected = [line[len(prefix) :] for line in service if line.startswith(prefix)]
    with (folder / "stdout.log").open(errors="replace") as stream:
        inputs, answers, hits, deaths = parse(stream, rejected)
    # Historical rejects must remain failures. Never rerun a repaired value as a live reply.
    table = folder / "numbers.tsv"
    for body in rejected:
        result = subprocess.run(
            [binary, "--shadow", str(table)],
            input=(body + "\n").encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
        )
        require(
            result.returncode != 0 and b"invalid risk input" in result.stderr, "reject replay mismatch"
        )
    rejected_set = set(rejected)
    replay(binary, table, {key: obs for key, obs in inputs.items() if obs not in rejected_set}, answers)
    risk = risks(inputs, answers, hits, deaths, game["game_seconds"])
    if rejected:
        excluded = risk["excluded"]
        excluded["invalid_risk_input"] = len(rejected)
        excluded["no_reply"] -= len(rejected)
        if not excluded["no_reply"]:
            del excluded["no_reply"]
    samples = sorted(v[1] for v in answers.values())
    warnings = []
    with (folder / "stdout.log").open(errors="replace") as stream:
        restricted = Counter()
        negative = 0
        for line in stream:
            if "not a teammate!" in line:
                restricted[line.split()[0].strip("'")] += 1
            if line.startswith("MIND_RISK_FLOOR "):
                negative += 1
    if restricted:
        warnings.append("teammate_only_api")
    observer = hashlib.sha256((folder / "vscripts/bots/mind_shadow.lua").read_bytes()).hexdigest()
    if observer == "f568aa08bf3f0bf98071fece4184a7155358a8eb3049dbb542eda747c2b299fd":
        warnings.append("shared_risk_clock")
    risk["from_minute_25"] = shadow_holdout.review(risk["events"], confusion)
    plan = folder / "holdout-plan.txt"
    if plan.is_file():
        stamp, note, pinned, code = plan.read_text().split("\n", 3)
        name, sep, last = note.partition(" last tick ")
        digest = hashlib.sha256(code.encode()).hexdigest()
        require(
            name == folder.name
            and sep
            and 0 <= number(last) < shadow_holdout.START
            and digest == pinned.split()[0]
            and code == Path(shadow_holdout.__file__).read_text(),
            "mismatched observation plan",
        )
        risk["comparison_plan"] = dict(recorded_utc=stamp, game_time=number(last), rule_sha256=digest)

    cast = casts(inputs, answers, hits, deaths)
    if cast["summary"]["lethal"]["n"] == 0:
        warnings.append("no_timely_casts")
    if not game["probe_ok"]:
        warnings.append("probe_failed")
    if len(inputs) != len(answers):
        warnings.append("missing_replies")
    if not all(risk["by_actor"].values()):
        warnings.append("missing_actor")
    if service:
        warnings.append("observer_errors")
    return dict(
        game=game,
        observer_sha256=observer,
        teammate_only_warnings=dict(restricted),
        rejected_risk_inputs=rejected,
        negative_attack_readings=negative,
        observations=len(inputs),
        replies=len(answers),
        hits=len(hits),
        deaths=len(deaths),
        rtt_p95_ms=samples[math.ceil(0.95 * len(samples)) - 1] if samples else None,
        numbers_sha256=hashlib.sha256((folder / "numbers.tsv").read_bytes()).hexdigest(),
        warnings=warnings,
        casts=cast,
        risk=risk,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--save", action="store_true", help="Save shadow.json in this run")
    args = parser.parse_args()
    try:
        result = report(str(args.binary.resolve()), args.folder)
        if args.save:
            match.save(args.folder / "shadow.json", result)
            print(
                "shadow",
                result["game"]["run"],
                result["casts"]["summary"]["status"],
                "risk windows",
                result["risk"]["by_actor"],
                "warnings",
                result["warnings"],
            )
        else:
            print(json.dumps(result, sort_keys=True, allow_nan=False, indent=2))
    except (OSError, ValueError, IndexError, subprocess.SubprocessError) as error:
        sys.exit(f"shadow audit failed: {error}")
