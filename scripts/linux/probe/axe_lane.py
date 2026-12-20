"""Audit a bounded Axe laning trial. The server's 15-minute score is never a win."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from probe import axe_report, match
from probe.axe_report import require


def opening(lines):
    """Count requests from the horn to 15:00 and time between same-life samples."""
    counts = Counter()
    orders = Counter()
    latency = {}
    by_outcome = {}
    previous = None
    seconds = Counter()
    for line in lines:
        if line.startswith(("AXE_DEAD ", "AXE_LIFE ")):
            previous = None
        elif line.startswith("AXE_IN "):
            _, t, _, life, seq, *values = line.split()
            t = float(t)
            if previous is not None:
                then, prior, _, old = previous
                if life == prior:
                    dt = max(0, min(t, 900) - max(0, then))
                    seconds["observed"] += dt
                    if old[3] == "1":
                        seconds["recovering"] += dt
                    elif old[10] == "1":
                        seconds["creep_target"] += dt
            previous = (t, life, seq, values)
            if 0 <= t < 900:
                counts["requests"] += 1
                counts["creep_offers"] += int(values[10])
                counts["last_offers"] += int(values[8])
        elif line.startswith("AXE_LATENCY "):
            _, _, _, seq, _, ms = line.split()
            latency[seq] = float(ms)
        elif line.startswith("AXE_OUT ") and previous and 0 <= previous[0] < 900:
            _, _, _, seq, action, state = line.split()
            require(seq == previous[2], "unmatched opening receipt")
            orders[action + "/" + state] += 1
            if action == "last" and seq in latency:
                by_outcome.setdefault(state, []).append(latency[seq])
    return dict(
        counts=counts,
        orders=orders,
        seconds={k: round(x, 3) for k, x in seconds.items()},
        last_game_ms=by_outcome,
    )


def history(binary, folders):
    require(len({f.name for f in folders}) == len(folders), "duplicate match")
    samples = {}
    excluded = {}
    total = Counter()
    times = Counter()
    orders = Counter()
    delays = {}
    for folder in folders:
        data = axe_report.report(binary, folder)
        if data["warnings"] or not data["cpu"] or data["dropped"]:
            excluded[folder.name] = data["warnings"] or ["missing_cpu_or_dropped"]
            continue
        with (folder / "stdout.log").open(errors="replace") as stream:
            sample = opening(stream)
        samples[folder.name] = sample
        total.update(sample["counts"])
        times.update(sample["seconds"])
        orders.update(sample["orders"])
        for state, ms in sample["last_game_ms"].items():
            delays.setdefault(state, []).extend(ms)
    require(samples, "no eligible history")
    return dict(
        matches=samples,
        excluded=excluded,
        counts=total,
        seconds={k: round(x, 3) for k, x in times.items()},
        orders=orders,
        last_game_ms={s: axe_report.percentiles(ms) for s, ms in delays.items()},
    )


def lane_events(lines, run, arm):
    require(arm in ("baseline", "finish"), "unknown lane arm")
    scores, actions, reasons = [], Counter(), Counter()
    retries, key, stamp, check = [], None, None, None
    for line in lines:
        if line.startswith("MIND_LANE "):
            _, mark, t, *values = line.split()
            mark, t = int(mark), float(t)
            require(
                mark == (len(scores) + 1) * 300 and mark <= t < mark + 1,
                "bad checkpoint",
            )
            require(
                len(values) == 5 and all(s.isdigit() for s in values), "bad counters"
            )
            row = dict(
                zip(
                    ("last_hits", "kills", "deaths", "assists", "level"),
                    map(int, values),
                )
            )
            require(
                1 <= row["level"] <= 30
                and (not scores or all(row[k] >= scores[-1][k] for k in row)),
                "invalid progress",
            )
            scores.append(dict(seconds=t, **row))
        elif line.startswith("AXE_IN "):
            _, t, name, life, seq, *_ = line.split()
            require(name == run and check is None, "stale last-hit check")
            key, stamp = (name, life, seq), float(t)
        elif line.startswith("MIND_LAST "):
            _, name, life, seq, cause, used = line.split()
            require(
                key == (name, life, seq) and not check and 0 <= stamp < 900,
                "invalid last-hit identity",
            )
            require(
                cause in ("gone", "invalid", "far", "health", "ready"),
                "unknown last-hit cause",
            )
            expected = arm == "finish" and cause == "ready"
            require(used == str(int(expected)), "wrong retry policy")
            reasons[cause] += 1
            if expected:
                retries.append(int(seq))
            check = "sent" if expected else "changed"
        elif line.startswith("AXE_OUT "):
            _, name, life, seq, action, state = line.split()
            require(key == (name, life, seq), "wrong lane receipt")
            if check:
                require(
                    action == "last" and state == check, "retry disagrees with receipt"
                )
            if 0 <= stamp < 900:
                if action == "last":
                    require(
                        state != "changed" or check or stamp >= 899.15,
                        "missing last-hit detail",
                    )
                    actions[state] += 1
                if action == "heal" and state == "sent":
                    actions["heal_orders"] += 1
            key, check = None, None
    require(len(scores) == 3 and check is None, "incomplete lane test")
    return dict(
        checkpoints=scores, orders=actions, stale_targets=reasons, retried_seq=retries
    )


def normalized(folder, arm):
    """Only the run name and assigned experiment arm may differ across trials."""
    root = folder / "vscripts"
    config = root / "bots/axe_options.lua"
    identity = root / "bots/axe_run.lua"
    suffix = f', laneTest="{arm}"}}'
    options = config.read_text().strip()
    require(
        options.endswith(suffix) and options.count("laneTest") == 1, "lane arm mismatch"
    )
    require(
        identity.read_text().strip() == f'return "{folder.name}"',
        "lane identity mismatch",
    )
    digest = hashlib.sha256(options[: -len(suffix)].encode())
    for source in sorted(root.rglob("*.lua")):
        if source not in (config, identity):
            digest.update(source.relative_to(root).as_posix().encode() + b"\0")
            digest.update(hashlib.sha256(source.read_bytes()).digest())
    return digest.hexdigest()


def compare(rows):
    require(len(rows) in (2, 4), "expected AB or ABBA trials")
    require(
        [r["arm"] for r in rows]
        == ["baseline", "finish", "finish", "baseline"][: len(rows)],
        "unexpected trial order",
    )
    require(len({r["run"] for r in rows}) == len(rows), "duplicate run")
    require(
        all(prev["end"] <= curr["start"] for prev, curr in zip(rows, rows[1:])),
        "overlapping runs",
    )
    for k in (
        "build",
        "draft",
        "normalized",
        "binary",
        "shop",
        "timescale",
        "threads",
        "cpu_limit",
    ):
        require(all(r[k] == rows[0][k] for r in rows), f"mismatched {k}")
    summary = {}
    for arm in ("baseline", "finish"):
        group = [r for r in rows if r["arm"] == arm]
        summary[arm] = dict(
            last_hits=[
                sum(r["checkpoints"][i]["last_hits"] for r in group) for i in range(3)
            ],
            deaths=sum(r["checkpoints"][-1]["deaths"] for r in group),
            eligible=sum(r["stale_targets"].get("ready", 0) for r in group),
            retries=sum(len(r["retried_seq"]) for r in group),
        )
    return dict(
        matches=rows,
        totals=summary,
        exercised=bool(summary["finish"]["retries"]),
        promote=False,
    )


def audit(binary, folder):
    arm = (folder / "lane-test").read_text().strip()
    game = match.summarize(folder, write=False)
    require(
        game["lineup"] == "axe"
        and game["probe_ok"]
        and game["engine_exit"] in (0, 143)
        and not game["evidence"]
        and game["problems"] == ["incomplete_game", "missing_winner"],
        "invalid bounded game",
    )
    signature = normalized(folder, arm)
    with (folder / "stdout.log").open(errors="replace") as f:
        metrics = lane_events(f, folder.name, arm)
        f.seek(0)
        metrics["opening"] = opening(f)
    data = axe_report.replay_log(binary, folder, lane=True)
    require(
        not data["dropped"]
        and not data["teammate_only_warnings"]
        and not axe_report.check_shop(folder, game, data),
        "unhealthy lane trial",
    )
    return dict(
        run=folder.name,
        arm=arm,
        build=game["build"],
        speed=game["speed"],
        draft=game["draft_sha256"],
        scripts=game["script_sha256"],
        normalized=signature,
        start=game["start"],
        end=game["end"],
        binary=hashlib.sha256((folder / "axe").read_bytes()).hexdigest(),
        shop=hashlib.sha256((folder / "shop.json").read_bytes()).hexdigest(),
        timescale=game["timescale"],
        observations=data["observations"],
        verified=data["verified"],
        interrupted=data["interrupted_by_death"],
        pending=data["pending_at_end"],
        threads=data["cpu"]["threads"],
        cpu_limit=data["cpu"]["limit"],
        log_sha256=hashlib.sha256((folder / "stdout.log").read_bytes()).hexdigest(),
        cpu_log_sha256=hashlib.sha256((folder / "axe.log").read_bytes()).hexdigest(),
        **metrics,
    )


if __name__ == "__main__":
    from axe_pipeline import compile_tool

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="+")
    parser.add_argument(
        "--history", action="store_true", help="Audit openings of completed Axe matches"
    )
    args = parser.parse_args()
    base = Path(os.environ.get("DOTA2_HOME", Path.home() / ".local/share/dota2mind"))
    with tempfile.TemporaryDirectory() as tmp:
        binary = compile_tool(base, Path(tmp))
        folders = [folder.resolve() for folder in args.folder]
        if args.history:
            result = history(binary, folders)
        else:
            rows = [audit(binary, folder) for folder in folders]
            result = compare(rows) if len(rows) > 1 else rows[0]
    print(json.dumps(result, indent=2, sort_keys=True))
