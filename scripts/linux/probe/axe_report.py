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


def audit(lines, run, replay):
    inputs, receipts, casts = [], {}, {}
    score, status = None, []
    drops, sent, cancelled, cooldown = Counter(), Counter(), Counter(), Counter()
    life = seq = deaths = interrupted = 0
    previous, active, pending = -math.inf, False, False
    purchases, levels = [], []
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
            else:
                cancelled[outcome] += 1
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
        elif event != "AXE_SHOP_WAIT":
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
    return dict(
        observations=seq,
        verified=len(receipts),
        dropped=drops,
        interrupted_by_death=interrupted,
        pending_at_end=int(pending),
        lives=life,
        observed_deaths=deaths,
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


def report(binary, folder):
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
        result = audit(f, folder.name, replay)
    warnings = []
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
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    try:
        data = report(args.binary.resolve(), args.folder)
        if args.save:
            match.save(args.folder / "axe.json", data)
        print(json.dumps(data, indent=2, sort_keys=True, allow_nan=False))
        sys.exit(int(bool(data["warnings"])))
    except (OSError, ValueError, subprocess.SubprocessError, IndexError) as error:
        sys.exit(f"Axe audit failed: {error}")
