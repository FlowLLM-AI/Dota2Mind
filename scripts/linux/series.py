#!/usr/bin/env python3
"""Run one home/away pair, then optionally measure simultaneous home/away pairs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
LEGS = ("regression", "swapped")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def read_result(run, leg, scale):
    report = json.loads((run / "result.json").read_text())
    require(report["run"] == run.name and report["lineup"] == leg and report["timescale"] == scale,
            "Run metadata mismatch: " + run.name)
    require(report["completed"], "No validated winner: " + run.name + " " + str(report["problems"]))
    print("{}: {} won ({}) after {} game seconds, probe_ok={}".format(
        run.name, report["winner"], report["winning_roster"], report["game_seconds"], report["probe_ok"]),
        flush=True)
    return report


def launch(folder, label, leg, args, first=None):
    scale = args.timescale
    record = folder / (label + ".log")
    print("Starting {} ({})".format(label, leg), flush=True)
    with record.open("w") as out:
        if first:
            # Resume only the first leg. Revalidate its raw evidence before swapping.
            deadline = time.monotonic() + 3650
            while not (first / "exit-code").exists():
                require(time.monotonic() < deadline, "First leg did not finish")
                time.sleep(2)
            run = first
            print("run=" + str(run), file=out, flush=True)
            command = [sys.executable, "-I", str(HERE / "probe/match.py"), str(run)]
        else:
            command = ["bash", str(HERE / "smoke.sh"), "--full", "--" + leg, "--timescale", str(scale)]
            if args.aggressive:
                command.append("--aggressive")
        rc = subprocess.call(command, stdout=out, stderr=subprocess.STDOUT)
    require(rc == 0, "Match failed, see " + str(record))
    run = Path(next(line[4:] for line in record.read_text().splitlines() if line.startswith("run=")))
    report = read_result(run, leg, scale)
    require(report["profile"] == ("aggressive" if args.aggressive else "standard"), "Profile mismatch")
    return report


def phase(matches, parallel):
    count = len(matches)
    require(count >= 2 and count % 2 == 0, "Expected complete pairs")
    require(len({m["run"] for m in matches}) == count, "A run cannot be paired with itself")
    for field in ("build", "script_sha256", "timescale", "profile"):
        require(len({m[field] for m in matches}) == 1, "Mismatch between matches: " + field)
    for first, second in zip(matches[::2], matches[1::2]):
        require([first["lineup"], second["lineup"]] == list(LEGS), "Expected home then away")
        require(first["heroes"][5:] + first["heroes"][:5] == second["heroes"], "Swap not observed")
    overlap = min(m["end"] for m in matches) - max(m["start"] for m in matches)
    if parallel:
        require(overlap > 0, "No concurrent engine runtime")
    else:
        require(count == 2 and matches[1]["start"] >= matches[0]["end"], "The serial legs overlapped")
    seconds = max(m["end"] for m in matches) - min(m["start"] for m in matches)
    return dict(matches=matches, all_probes_ok=all(m["probe_ok"] for m in matches),
                overlap_seconds=round(max(0, overlap), 3),
                game_seconds_per_second=round(sum(m["game_seconds"] for m in matches) / seconds, 3),
                wall_seconds=round(seconds, 3), completed_per_hour=round(count*3600 / seconds, 2))


def series(args, folder, first):
    results = {}

    def save():
        temp = folder / "series.tmp"
        temp.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")
        temp.replace(folder / "series.json")

    try:
        home = launch(folder, "home", LEGS[0], args, first)
        away = launch(folder, "away", LEGS[1], args)
        results["serial"] = phase([home, away], False)
        save()
        if args.parallel:
            with ThreadPoolExecutor(max_workers=args.parallel) as pool:
                runs = [pool.submit(launch, folder, "parallel-{}-{}".format(i, leg), leg, args)
                        for i in range(1, args.parallel // 2 + 1) for leg in LEGS]
                finished = [run.result() for run in runs]
            for field in ("build", "script_sha256"):
                require(finished[0][field] == home[field], "Changed between phases: " + field)
            results["parallel"] = phase(finished, True)
            save()
    except Exception as err:
        results["error"] = str(err)
        save()
        raise
    for label, data in results.items():
        print("{}: {}s, {} completed/hour".format(label, data["wall_seconds"], data["completed_per_hour"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parallel", type=int, nargs="?", default=0, const=2,
                        help="Even number of simultaneous matches after serial validation (default 2 if set)")
    parser.add_argument("--timescale", type=int, default=32)
    parser.add_argument("--aggressive", action="store_true", help="Use the same group push adjustments for both teams")
    parser.add_argument("--first", help="Resume a full-XXXXXXXX regression run under the same runs directory")
    args = parser.parse_args()
    if args.parallel < 0 or args.parallel % 2:
        parser.error("Parallel matches must form home/away pairs")
    if args.timescale < 1:
        parser.error("Expected a positive integer timescale")
    os.umask(0o077)
    base = Path(os.environ.get("DOTA2_HOME", str(Path.home() / ".local/share/dota2mind")))
    if (not base.is_absolute() or base.resolve() == Path("/") or ":" in str(base)
            or HERE.parents[1] in (base.resolve(), *base.resolve().parents)):
        parser.error("Choose an absolute DOTA2_HOME outside the repository")
    runs = base.resolve() / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    first = None
    if args.first:
        if not re.fullmatch(r"full-[a-zA-Z0-9]{8}", args.first):
            parser.error("Expected a run name, not a path")
        first = runs / args.first
        if not first.is_dir() or first.is_symlink() or not (first / "start").is_file():
            parser.error("Missing first leg")
    folder = Path(tempfile.mkdtemp(prefix="series-", dir=str(runs)))
    print("series=" + str(folder), flush=True)
    series(args, folder, first)


if __name__ == "__main__":
    main()
