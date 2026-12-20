"""Validate observed Axe retreat orders, then compare only matched experimental arms."""

from collections import Counter
import hashlib
import math

from .axe_report import require


def route_stats(lines, run, mode):
    orders, routes, steps, outcomes = {}, {}, {}, {}
    life = None
    missing = 0
    pending = None
    for line in lines:
        if not line.startswith(("AXE_", "MIND_ROUTE ", "MIND_STEP ")):
            continue
        tag, *f = line.split()
        if tag in ("AXE_LIFE", "AXE_DEAD"):
            if pending is not None:
                missing += 1
                pending = None
            life = f[0] if tag == "AXE_LIFE" else None
        if tag == "AXE_IN":
            orders[int(f[3])] = (f[2], float(f[0]))
        if tag == "AXE_OUT":
            outcomes[int(f[2])] = tuple(f[3:])
        if tag == "AXE_LOCAL" and f[2] == "sent":
            outcomes[int(f[1])] = ("heal", "sent")
        if tag not in ("MIND_ROUTE", "MIND_STEP"):
            continue
        name, generation, number, stamp, *rest = f
        seq, t = int(number), float(stamp)
        require(
            name == run
            and generation == life
            and seq == len(orders)
            and orders[seq][0] == life
            and orders[seq][1] <= t
            and math.isfinite(t),
            "stale route event",
        )
        x, y = map(float, rest[-2:])
        require(math.isfinite(x) and math.isfinite(y), "invalid position")
        if tag == "MIND_ROUTE":
            action, enemies, angle, applied, gain, _, _ = rest
            enemies, angle, applied, gain = (
                int(enemies),
                int(angle),
                int(applied),
                float(gain),
            )
            require(
                pending is None
                and seq not in routes
                and action in ("back", "heal")
                and enemies >= 0
                and abs(angle) in (0, 40, 65)
                and applied == (angle if mode == "live" else 0)
                and (
                    (angle == 0 and gain == 0)
                    or (angle and enemies and 80 <= gain <= 481)
                ),
                "invalid route proposal or execution",
            )
            routes[seq] = (action, angle, applied)
            pending = seq, t, x, y
        else:
            require(len(rest) == 2 and pending and pending[0] == seq, "unmatched step")
            _, start, x0, y0 = pending
            elapsed = t - start
            require(elapsed >= 0.299, "early step")
            steps[seq] = (elapsed, math.hypot(x - x0, y - y0))
            pending = None
    require(routes, "no retreat telemetry")
    for seq, (action, _, _) in routes.items():
        outcome = outcomes.get(seq)
        require(
            outcome == (action, "sent")
            or (action == "back" and outcome and outcome[1] == "unsafe"),
            "route without order",
        )
    for seq, (action, state) in outcomes.items():
        if state == "sent" and action in ("back", "heal"):
            require(seq in routes, "missing route")
    proposed = [i for i, (_, angle, _) in routes.items() if angle]
    measured = [steps[i][1] for i in proposed if i in steps and steps[i][0] <= 0.901]
    return dict(
        orders=len(routes),
        proposals=len(proposed),
        applied=sum(bool(r[2]) for r in routes.values()),
        missing_steps=missing + int(pending is not None),
        measured_proposals=len(measured),
        low_displacement=sum(d < 24 for d in measured),
        examples=proposed[:10],
    )


def normalized_scripts(folder, mode):
    root = folder / "vscripts"
    options = root / "bots/axe_options.lua"
    run = root / "bots/axe_run.lua"
    expected = (
        'return {wave=false, guard=true, growth=true, drill=false, route="'
        + mode
        + '"}'
    )
    require(
        options.read_text().strip() == expected
        and run.read_text().strip() == f'return "{folder.name}"',
        "unexpected route arm or identity",
    )
    h = hashlib.sha256()
    for file in sorted(root.rglob("*.lua")):
        if file not in (options, run):
            h.update(file.relative_to(root).as_posix().encode() + b"\0")
            h.update(hashlib.sha256(file.read_bytes()).digest())
    return h.hexdigest()


def summarize(folder, data, mode):
    game, cpu, score = data["game"], data["cpu"], data["score"]
    require(
        not data["warnings"]
        and not data["dropped"]
        and not data["teammate_only_warnings"]
        and not data["pending_at_end"]
        and game["probe_ok"]
        and game["completed"]
        and data["verified"] + data["interrupted_by_death"] == data["observations"]
        and cpu["requested"] == "auto"
        and 1 <= cpu["threads"] <= cpu["limit"] <= 8,
        "match health check failed",
    )
    with (folder / "stdout.log").open(errors="replace") as stream:
        routes = route_stats(stream, folder.name, mode)
    return dict(
        run=folder.name,
        mode=mode,
        start=game["start"],
        end=game["end"],
        build=game["build"],
        draft=game["draft_sha256"],
        profile=game["profile"],
        scripts=normalized_scripts(folder, mode),
        binary=data["live_sha256"],
        shop=data["shop"],
        threads=cpu["threads"],
        limit=cpu["limit"],
        scale=game["timescale"],
        seconds=game["game_seconds"],
        winner=game["winner"],
        score=score,
        isolated=sum(w.get("last_allies") == 0 for w in data["death_windows"]),
        observations=data["observations"],
        interrupted=data["interrupted_by_death"],
        latency_p95=data["wall_ms"]["p95"],
        rejected=sum(game["rejected"].values()),
        routes=routes,
    )


def aggregate(rows):
    seconds = sum(r["seconds"] for r in rows)
    totals = Counter()
    for row in rows:
        totals.update(row["score"])
        totals["isolated"] += row["isolated"]
    return dict(
        games=len(rows),
        seconds=round(seconds, 3),
        deaths_per_10=600 * totals["deaths"] / seconds,
        isolated_per_10=600 * totals["isolated"] / seconds,
        last_hits_per_10=600 * totals["last_hits"] / seconds,
        involvement_per_10=600 * (totals["kills"] + totals["assists"]) / seconds,
    )


def schedule(pairs):
    return [
        mode
        for i in range(pairs)
        for mode in (("shadow", "live") if i % 2 == 0 else ("live", "shadow"))
    ]


def compare(rows, pairs):
    require(
        pairs >= 1 and [r["mode"] for r in rows] == schedule(pairs),
        "incomplete or wrong arm order",
    )
    require(len({r["run"] for r in rows}) == len(rows), "duplicate match")
    require(
        all(a["end"] <= b["start"] for a, b in zip(rows, rows[1:])),
        "overlapping matches",
    )
    for key in (
        "build",
        "draft",
        "profile",
        "scripts",
        "binary",
        "shop",
        "threads",
        "limit",
        "scale",
    ):
        require(all(r[key] == rows[0][key] for r in rows), f"changed {key}")
    rates = {
        mode: aggregate([r for r in rows if r["mode"] == mode])
        for mode in ("shadow", "live")
    }
    a, b = rates["shadow"], rates["live"]
    reasons = []
    if pairs < 2:
        reasons.append("need_both_orders")
    if any(not r["routes"]["measured_proposals"] for r in rows):
        reasons.append("missing_exposure")
    if b["deaths_per_10"] >= a["deaths_per_10"]:
        reasons.append("no_survival_improvement")
    if b["isolated_per_10"] > a["isolated_per_10"]:
        reasons.append("more_isolated_deaths")
    if b["last_hits_per_10"] < a["last_hits_per_10"]:
        reasons.append("less_farm")
    if b["involvement_per_10"] < a["involvement_per_10"]:
        reasons.append("less_involvement")
    return dict(
        rates=rates,
        reasons=reasons,
        strategy_win_rate=None,
        decision="keep_baseline" if reasons else "independent_review",
        matches=rows,
    )
