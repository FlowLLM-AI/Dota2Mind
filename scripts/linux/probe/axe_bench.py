"""Compare thread budgets on the same captured Axe observations, without the game."""

import argparse
import json
from pathlib import Path
import statistics
import subprocess
import sys

if __package__:
    from .axe_report import percentiles, require
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from axe_report import percentiles, require


def measure(binary, folder):
    # Freeze the input before the first pass. Only measure actual grid searches.
    with (folder / "stdout.log").open(errors="replace") as log:
        rows = [
            line.split(maxsplit=2)[2].strip()
            for line in log
            if line.startswith("AXE_IN ")
        ]
    require(
        rows
        and all(
            len(row.split()) in (29, 30, 31) and row.split()[0] == folder.name
            for row in rows
        ),
        "expected v2/v3/v4 Axe observations",
    )
    data = "\n".join(rows) + "\n"
    reference = None
    limit = int(subprocess.check_output([str(binary), "--auto-threads"], text=True))
    require(1 <= limit <= 8, "invalid CPU budget")
    samples = {n: [] for n in range(1, limit + 1)}
    for trial in range(4):
        for i in range(limit):
            n = 1 + ((trial + i) % limit)
            raw = subprocess.run(
                [str(binary), folder.name, "--scores", str(n)],
                input=data,
                text=True,
                stdout=subprocess.PIPE,
                check=True,
                timeout=60,
            ).stdout
            results = [line.rsplit(" ", 1) for line in raw.splitlines()]
            scores = [s for s, _ in results]
            require(len(scores) == len(rows), "missing response")
            if reference is None:
                reference = scores
            require(reference == scores, "different risk counts or decisions")
            times = [int(ns) / 1000 for s, ns in results if s.split()[4] == "1"]
            require(len(times) > 20, "need at least 21 risk searches")
            samples[n].append(percentiles(times[20:]))
    medians = {
        n: {
            p: round(statistics.median(r[p] for r in reps), 3)
            for p in ("p50", "p95", "p99")
        }
        for n, reps in samples.items()
    }
    return dict(
        run=folder.name,
        observations=len(rows),
        risk_searches=len(times),
        auto_threads=limit,
        warmup=20,
        repeats=4,
        identical=True,
        median_us=medians,
        p50_speedup={
            n: round(medians[1]["p50"] / v["p50"], 3) for n, v in medians.items()
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "binary", type=Path, help="Rebuild the Rust application from trusted source"
    )
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    print(json.dumps(measure(args.binary.resolve(), args.folder), indent=2))
