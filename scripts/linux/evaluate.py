"""Read-only evidence audits and a bounded V2/V3 evaluation. JSON on stdout, progress on stderr."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probe import match, motion
import series

HERE = Path(__file__).resolve().parent

METRICS = (
    "controlled",
    "total_sap",
    "taken",
    "net",
    "after_taunt",
    "after_order",
    "after_arrival",
    "unresolved",
)
ERRORS = (
    OSError,
    ValueError,
    IndexError,
    StopIteration,
    KeyError,
    TypeError,
    ArithmeticError,
    RuntimeError,
    subprocess.SubprocessError,
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fresh(scale):
    # Launch identical isolated fixtures concurrently. Only the applied policy differs.
    with redirect_stdout(sys.stderr), ThreadPoolExecutor(max_workers=2) as pool:
        return tuple(
            pool.map(lambda v: motion.launch(v, str(scale), release=False, adaptive=True), ("v2", "v3"))
        )


def totals(rows):
    return {key: sum(row[key] for row in rows) for key in METRICS}


def score_pair(binary, folders):
    a, b = folders
    require(a.name != b.name, "same run twice")
    v2, state, left = motion.read(binary, a, motion.ADAPTIVE)
    v3, other, right = motion.read(binary, b, motion.ADAPTIVE)
    require((v2, v3) == ("v2", "v3") and state == other, "unmatched V2/V3 evidence")
    scale = int((a / "timescale").read_text())
    require(scale in (4, 8), "unexpected timescale")
    for folder in folders:
        require((folder / "lineup").read_text().strip() == "tactics", "wrong lineup")
        require((folder / "profile").read_text().strip() == "standard", "unexpected profile")
    _, hashes, starts = state
    require(
        len(left) == len(right) == len(starts) == len(motion.ADAPTIVE[0]),
        "incomplete pair",
    )
    cases = []
    for n, (base, candidate, start) in enumerate(zip(left, right, starts)):
        # The first scoring input and both suggestions match across legs (motion.read).
        first = start[2]
        inputs = list(map(int, first[1].split()[:7]))
        initial = [first[1].split()[-1], first[2].split()[-1]]
        require(
            initial == [base[0].split("+")[0], candidate[0].split("+")[0]],
            "first action mismatch",
        )
        row = dict(
            case=n + 1,
            path=motion.ADAPTIVE[1][n],
            first_input=dict(
                zip(
                    (
                        "ready_ms",
                        "age_ms",
                        "can_hold",
                        "span_ms",
                        "before",
                        "distance",
                        "range",
                    ),
                    inputs,
                )
            ),
            initial_actions=initial,
            initial_split=initial[0] != initial[1],
        )
        for key, result in (("v2", base), ("v3", candidate)):
            require(
                len(result) == len(METRICS) + 1 and result[4] == result[1] - result[3],
                "inconsistent outcome",
            )
            row[key] = dict(actions=result[0], **dict(zip(METRICS, result[1:])))
        row["net_delta"] = row["v3"]["net"] - row["v2"]["net"]
        cases.append(row)
    split_delta = sum(c["net_delta"] for c in cases if c["initial_split"])
    same_delta = sum(c["net_delta"] for c in cases if not c["initial_split"])
    v2_sum, v3_sum = [totals([c[k] for c in cases]) for k in ("v2", "v3")]
    return dict(
        runs=[a.name, b.name],
        timescale=scale,
        build=(a / "build-id").read_text().strip(),
        fixture_sha256=hashlib.sha256(b"".join(hashes)).hexdigest(),
        binary_sha256=hashes[2].hex(),
        metadata_sha256=hashes[-2].hex() if (a / "numbers.tsv").exists() else None,
        cases=cases,
        initial_split_delta=split_delta,
        same_initial_delta=same_delta,
        v2=v2_sum,
        v3=v3_sum,
        net_delta=v3_sum["net"] - v2_sum["net"],
    )


def adaptive(binary, attempts, launch=False):
    report = dict(
        kind="adaptive",
        baseline="v2",
        candidate="v3",
        attempts=len(attempts),
        accepted=[],
        rejected=[],
        groups=[],
        strategy_win_rate=None,
    )
    seen = set()
    groups = {}
    for attempt in attempts:
        names = []
        try:
            folders = fresh(attempt) if launch else attempt
            names = [f.name for f in folders]
            require(not seen.intersection(names), "reused run")
            seen.update(names)
            pair = score_pair(binary, folders)
            if launch:
                require(pair["timescale"] == attempt, "wrong requested timescale")
            report["accepted"].append(pair)
            groups.setdefault(pair["fixture_sha256"], []).append(pair)
        except ERRORS as exc:
            report["rejected"].append(
                dict(
                    runs=names,
                    requested_scale=attempt if launch else None,
                    reason=str(exc) or type(exc).__name__,
                )
            )
    for key, pairs in groups.items():
        left, right = [totals([p[k] for p in pairs]) for k in ("v2", "v3")]
        delta = [p["net_delta"] for p in pairs]
        case_deltas = [
            dict(
                case=n + 1,
                path=label,
                net_deltas=[p["cases"][n]["net_delta"] for p in pairs],
                initial_splits=sum(p["cases"][n]["initial_split"] for p in pairs),
            )
            for n, label in enumerate(motion.ADAPTIVE[1])
        ]
        report["groups"].append(
            dict(
                fixture_sha256=key,
                timescale=pairs[0]["timescale"],
                case_deltas=case_deltas,
                initial_split_delta=sum(p["initial_split_delta"] for p in pairs),
                same_initial_delta=sum(p["same_initial_delta"] for p in pairs),
                pairs=len(pairs),
                v2=left,
                v3=right,
                net_deltas=delta,
                net_delta=sum(delta),
                min_delta=min(delta),
                max_delta=max(delta),
            )
        )
    report["valid_pairs"] = len(report["accepted"])
    if report["rejected"] or not groups:
        reason = "incomplete_evidence"
    elif any(g["v3"]["unresolved"] for g in report["groups"]):
        reason = "unresolved_exit"
    elif any(g["min_delta"] <= 0 for g in report["groups"]):
        reason = "nonpositive_pair"
    else:
        reason = "needs_independent_validation"
    report["review"] = dict(action="keep_baseline", reason=reason)
    return report


def audit_phase(root, phase, saved, seen):
    matches = []
    require(isinstance(saved["matches"], list), "invalid match list")
    for expected in saved["matches"]:
        name = expected["run"]
        require(
            re.fullmatch(r"full-[a-zA-Z0-9]{8}", name) and name not in seen,
            "invalid or reused run",
        )
        seen.add(name)
        folder = root / name
        require(not folder.is_symlink(), "symlinked match")
        actual = match.summarize(folder, write=False)
        require(
            actual["completed"] and actual["winning_roster"] in ("A", "B"),
            f"{name}: no validated roster win",
        )
        for key in (
            "run",
            "build",
            "timescale",
            "profile",
            "script_sha256",
            "draft_sha256",
            "heroes",
            "lineup",
            "completed",
            "winner",
            "winning_roster",
            "start",
            "end",
            "game_seconds",
            "probe_ok",
        ):
            require(expected[key] == actual[key], f"{name}: archived {key} differs")
        matches.append(actual)
    checked = series.phase(matches, parallel=phase != "serial")
    return dict(
        phase=phase,
        build=matches[0]["build"],
        profile=matches[0]["profile"],
        script_sha256=matches[0]["script_sha256"],
        timescale=matches[0]["timescale"],
        pairs=len(matches) // 2,
        completed=len(matches),
        probe_ok=sum(m["probe_ok"] for m in matches),
        roster_wins={k: sum(m["winning_roster"] == k for m in matches) for k in ("A", "B")},
        rejected_orders=sum(sum(m["rejected"].values()) for m in matches),
        fallback_calls=sum(m["fallback_calls"] for m in matches),
        completed_per_hour=checked["completed_per_hour"],
        runs=[
            {
                k: m[k]
                for k in (
                    "run",
                    "lineup",
                    "winner",
                    "winning_roster",
                    "probe_ok",
                    "requests",
                    "replies",
                    "p95_ms",
                    "rejected",
                )
            }
            for m in matches
        ],
    )


def audit(folders):
    result = dict(
        kind="roster_swap",
        phases=[],
        rejected=[],
        strategy_win_rate=None,
        review=dict(action="keep_baseline", reason="same_policy_both_teams"),
    )
    seen = set()
    for folder in folders:
        try:
            saved = json.loads((folder / "series.json").read_text())
            require(
                isinstance(saved, dict) and any(k in saved for k in ("serial", "parallel", "retest")),
                "no completed phases",
            )
            if "error" in saved:
                result["rejected"].append(dict(series=folder.name, reason=str(saved["error"])))
            for key in ("serial", "parallel", "retest"):
                if key not in saved:
                    continue
                try:
                    data = audit_phase(folder.parent, key, saved[key], seen)
                    result["phases"].append(dict(series=folder.name, **data))
                except ERRORS as exc:
                    result["rejected"].append(dict(series=folder.name, phase=key, reason=str(exc)))
        except ERRORS as exc:
            result["rejected"].append(dict(series=folder.name, reason=str(exc)))
    if result["rejected"]:
        result["review"]["reason"] = "incomplete_evidence"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    full = commands.add_parser("roster", help="Recheck existing OpenHyperAI roster swaps")
    full.add_argument("folders", nargs="+", type=Path)
    scenario = commands.add_parser("adaptive", help="Evaluate matched V2/V3 scenarios")
    source = scenario.add_mutually_exclusive_group(required=True)
    source.add_argument("--pair", nargs=2, action="append", type=Path, metavar=("V2", "V3"))
    source.add_argument("--run", type=int, choices=(4, 8), action="append", help="Launch a fresh pair")
    args = parser.parse_args()
    if args.action == "roster":
        report = audit([p.resolve() for p in args.folders])
    else:
        with tempfile.TemporaryDirectory() as tmp:
            # Compile from the checkout. Do not execute code from an archived match.
            home = Path(os.getenv("DOTA2_HOME", Path.home() / ".local/share/dota2mind"))
            local = home / "runtime/rust/bin/rustc"
            compiler = os.getenv("RUSTC") or (str(local) if local.is_file() else "rustc")
            binary = str(Path(tmp) / "trial")
            subprocess.run(
                [
                    compiler,
                    "--edition=2021",
                    "-O",
                    str(HERE / "probe/duo.rs"),
                    "-o",
                    binary,
                ],
                check=True,
            )
            report = adaptive(binary, args.run or args.pair, bool(args.run))
            report["replay_sha256"] = hashlib.sha256(Path(binary).read_bytes()).hexdigest()
    print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False))
    return int(bool(report["rejected"]))


if __name__ == "__main__":
    sys.exit(main())
