"""Compare trusted Rust builds on immutable AXE_IN logs, without launching a game."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess


def scores(binary, run, payload, threads):
    result = subprocess.run(
        [binary, run, "--scores", str(threads)],
        input=payload,
        stdout=subprocess.PIPE,
        check=True,
        timeout=120,
    )
    rows = []
    for i, line in enumerate(result.stdout.splitlines(), 1):
        fields = line.split()
        if len(fields) == 8 and all(v.isdigit() for v in fields[4:]):
            if fields[4] not in (b"0", b"1") or (
                fields[4] == b"0" and fields[5:7] != [b"0", b"0"]
            ):
                raise ValueError(f"{run} #{i}: invalid risk counts")
            fields.pop()  # elapsed nanoseconds, not a decision input
        elif len(fields) != 4:
            raise ValueError(f"{run} #{i}: malformed score")
        if (
            fields[0] != run.encode()
            or not fields[1].isdigit()
            or fields[2] != str(i).encode()
        ):
            raise ValueError(f"{run} #{i}: malformed score")
        rows.append(fields)
    return rows


def compare(before, after, folder):
    run = folder.name
    with (folder / "stdout.log").open("rb") as log:
        inputs = []
        for line in log:
            if line.startswith(b"AXE_IN "):
                parts = line.split(None, 2)
                if len(parts) != 3 or not line.endswith(b"\n"):
                    raise ValueError(f"{run}: truncated input")
                inputs.append(parts[2])
    if not inputs:
        raise ValueError(f"{run}: no inputs")
    payload = b"".join(inputs)
    reference = scores(before, run, payload, 1)
    candidate = scores(after, run, payload, "auto")
    if not len(reference) == len(candidate) == len(inputs):
        raise ValueError(f"{run}: missing scores")
    decisions = []
    for i, (row, old, new) in enumerate(zip(inputs, reference, candidate), 1):
        fields = row.split()
        legacy = len(fields) == 15
        if old != new or old[:3] != fields[:3] or len(old) != (4 if legacy else 7):
            raise ValueError(f"{run} #{i}: decision or risk mismatch {old} vs {new}")
        decisions.append(b" ".join(new[:4]))
    ordered = subprocess.run(
        [after, run, "--replay", "auto"],
        input=payload,
        stdout=subprocess.PIPE,
        check=True,
        timeout=120,
    ).stdout.splitlines()
    if ordered != decisions:
        raise ValueError(f"{run}: replay order or decision mismatch")
    return dict(
        run=run,
        observations=len(inputs),
        grid_searches=sum(row[4:5] == [b"1"] for row in reference),
        actions=Counter(row[3].decode() for row in reference),
        input_sha256=hashlib.sha256(payload).hexdigest(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("folders", type=Path, nargs="+")
    args = parser.parse_args()
    before, after = args.before.resolve(), args.after.resolve()
    if before.samefile(after) or len({f.resolve() for f in args.folders}) != len(
        args.folders
    ):
        parser.error("use two separate trusted builds and unique matches")
    matches = [compare(before, after, f) for f in args.folders]
    print(
        json.dumps(
            dict(
                before_sha256=hashlib.sha256(before.read_bytes()).hexdigest(),
                after_sha256=hashlib.sha256(after.read_bytes()).hexdigest(),
                threads=int(subprocess.check_output([after, "--auto-threads"])),
                observations=sum(r["observations"] for r in matches),
                grid_searches=sum(r["grid_searches"] for r in matches),
                identical=True,
                matches=matches,
            ),
            indent=2,
            sort_keys=True,
        )
    )
