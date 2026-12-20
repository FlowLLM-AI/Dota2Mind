"""Run or re-audit a bounded, serial Axe route or lane screen. Nothing promotes automatically."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from probe import axe_lane, axe_report, axe_routes, match  # noqa: E402
from probe.axe_report import require  # noqa: E402

BASE = ["--axe", "--full", "--growth", "--guard", "--timescale", "32"]
RULES = "axe-route-v1"
LANE = "axe-lane-v1"
LANE_ARGS = ["--axe", "--growth", "--wave", "--guard", "--timescale", "32"]


def schedule(schema, pairs):
    require(isinstance(pairs, int) and pairs > 0, "pairs must be positive")
    if schema == LANE:
        require(pairs in (1, 2), "lane screen expects one or two pairs")
        return ["baseline", "finish", "finish", "baseline"][: pairs * 2]
    require(schema == RULES, "unknown screen")
    return axe_routes.schedule(pairs)


def compare(schema, rows, pairs):
    if schema == LANE:
        return axe_lane.compare(rows)
    return axe_routes.compare(rows, pairs)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sources():
    paths = [
        ROOT / "crates/tasks/Cargo.toml",
        HERE / "smoke.sh",
        HERE / "axe_pipeline.py",
        HERE.parent / "metadata/axe_shop.py",
        HERE.parent / "metadata/snapshot.py",
    ]
    for folder in (
        ROOT / "bots/axe",
        ROOT / "bots/tasks",
        ROOT / "crates/tasks/src",
        ROOT / "crates/tasks/examples",
        ROOT / "crates/axe/src",
        ROOT / "crates/combat/src",
        HERE / "probe",
    ):
        paths.extend(
            f
            for f in folder.rglob("*")
            if f.suffix in (".lua", ".py", ".sh", ".rs", ".awk")
        )
    paths.extend(HERE.glob("test_axe*.py"))
    return {str(p.relative_to(ROOT)): digest(p) for p in sorted(paths)}


def rustc(base):
    bundled = base / "runtime/rust/bin/rustc"
    return os.getenv("RUSTC") or (bundled if bundled.exists() else "rustc")


def check_smoke_example(base, tmp):
    lib = tmp / "libdota2mind_tasks.rlib"
    test = tmp / "smoke-tests"
    build = [rustc(base), "--edition=2021"]
    subprocess.run(
        [
            *build,
            "--crate-name",
            "dota2mind_tasks",
            "--crate-type=rlib",
            "crates/tasks/src/lib.rs",
            "-o",
            lib,
        ],
        cwd=ROOT,
        check=True,
    )
    subprocess.run(
        [
            *build,
            "--test",
            "--extern",
            f"dota2mind_tasks={lib}",
            "crates/tasks/examples/smoke.rs",
            "-o",
            test,
        ],
        cwd=ROOT,
        check=True,
    )
    subprocess.run([test, "--test-threads", "1"], check=True)


def compile_tool(base, tmp, test=False):
    compiler = rustc(base)
    out = tmp / ("test" if test else "replay")
    subprocess.run(
        [
            compiler,
            "--edition=2021",
            "--test" if test else "-O",
            "crates/axe/src/main.rs",
            "-o",
            out,
        ],
        cwd=ROOT,
        check=True,
    )
    return out


def preflight(base, tmp, history):
    subprocess.run(["bash", "-n", HERE / "smoke.sh"], check=True)
    subprocess.run(["lua", HERE / "probe/test-axe.lua"], cwd=ROOT, check=True)
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "unittest",
            "discover",
            "-s",
            HERE,
            "-p",
            "test_axe*.py",
        ],
        check=True,
    )
    check_smoke_example(base, tmp)
    subprocess.run([compile_tool(base, tmp, True), "--test-threads", "1"], check=True)
    tool = compile_tool(base, tmp)
    old = axe_report.report(tool, history, compare=True)
    require(not old["warnings"] and not old["dropped"], "unhealthy history")
    return tool, dict(
        run=history.name,
        build=old["game"]["build"],
        observations=old["observations"],
        guard=old["guard_comparison"],
        score=old["score"],
    )


def launch(base, batch, index, mode):
    lane = mode in ("baseline", "finish")
    args = [*LANE_ARGS, "--lane-test"] if lane else [*BASE, "--route"]
    log = batch / f"{index:02d}-{mode}.log"
    with log.open("x") as out:
        subprocess.run(
            ["bash", HERE / "smoke.sh", *args, mode],
            cwd=ROOT,
            stdout=out,
            stderr=subprocess.STDOUT,
            check=True,
        )
    (run,) = [Path(s[4:]) for s in log.read_text().splitlines() if s.startswith("run=")]
    require(
        run.parent == base / "runs"
        and run.name.startswith("lane-" if lane else "full-"),
        "unexpected run directory",
    )
    return run


def inspect(tool, folder, mode):
    if mode in ("baseline", "finish"):
        row = axe_lane.audit(tool, folder)
        require(
            row["arm"] == mode
            and row == json.loads((folder / "lane.json").read_text()),
            "lane evidence changed",
        )
        return row
    data = axe_report.report(tool, folder)
    saved = json.loads((folder / "axe.json").read_text())
    for obj in (data, saved):
        obj.pop("replay_sha256", None)
    require(data == saved, "saved audit differs from raw evidence")
    row = axe_routes.summarize(folder, data, mode)
    row["stdout_sha256"] = digest(folder / "stdout.log")
    row["service_sha256"] = digest(folder / "axe.log")
    return row


def run(base, history, pairs, schema=RULES):
    arms = schedule(schema, pairs)
    lane = schema == LANE
    batches = base / "axe-batches"
    batches.mkdir(exist_ok=True)
    batch = Path(tempfile.mkdtemp(prefix="lane-" if lane else "route-", dir=batches))
    print("batch=" + str(batch), flush=True)
    plan = dict(
        schema=schema,
        source=sources(),
        pairs=pairs,
        arms=arms,
        args=LANE_ARGS if lane else BASE,
        history=history.name,
        limits=dict(cpu=8, concurrency=1),
    )
    match.save(batch / "plan.json", plan)
    state = dict(status="preflight", matches=[])
    progress = batch / "progress.json"
    match.save(progress, state)
    try:
        with tempfile.TemporaryDirectory(dir=batch) as tmp:
            tool, prior = preflight(base, Path(tmp), history)
            match.save(batch / "history.json", prior)
            for i, mode in enumerate(plan["arms"], 1):
                require(sources() == plan["source"], "sources changed during batch")
                state.update(status="running", attempt=i, mode=mode)
                match.save(progress, state)
                print(f"attempt={i} mode={mode}", flush=True)
                folder = launch(base, batch, i, mode)
                row = inspect(tool, folder, mode)
                require(
                    row["timescale" if lane else "scale"] == 32
                    and row["build"] == prior["build"],
                    "changed game configuration",
                )
                state["matches"].append(row)
                match.save(progress, state)
                require(sources() == plan["source"], "sources changed during match")
                score = row["checkpoints"][-1] if lane else row["score"]
                print(f"run={folder.name} score={score}", flush=True)
                if i % 2 == 0:
                    result = compare(schema, state["matches"], i // 2)
            result["plan_sha256"] = digest(batch / "plan.json")
            result["history_sha256"] = digest(batch / "history.json")
            match.save(batch / "report.json", result)
            state["status"] = "complete"
            match.save(progress, state)
            return result
    except (Exception, KeyboardInterrupt) as exc:
        state.update(status="failed", error=str(exc))
        match.save(progress, state)
        raise


def audit(base, batch):
    plan = json.loads((batch / "plan.json").read_text())
    saved = json.loads((batch / "report.json").read_text())
    require(
        plan["schema"] in (RULES, LANE)
        and plan["args"] == (LANE_ARGS if plan["schema"] == LANE else BASE)
        and plan["source"] == sources()
        and plan["arms"] == schedule(plan["schema"], plan["pairs"]),
        "pipeline version or plan changed",
    )
    require(len(saved["matches"]) == len(plan["arms"]), "incomplete batch")
    rows = []
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        tool = compile_tool(base, Path(tmp))
        for mode, row in zip(plan["arms"], saved["matches"]):
            name = row["run"]
            prefix = "lane-" if plan["schema"] == LANE else "full-"
            require(Path(name).name == name and name.startswith(prefix), "bad run id")
            rows.append(inspect(tool, base / "runs" / name, mode))
    result = compare(plan["schema"], rows, plan["pairs"])
    result["plan_sha256"] = digest(batch / "plan.json")
    result["history_sha256"] = digest(batch / "history.json")
    require(result == saved, "batch evidence changed")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for op in ("check", "run", "lane"):
        p = sub.add_parser(op)
        p.add_argument("--history", type=Path, required=True)
        if op != "check":
            p.add_argument("--pairs", type=int, default=1)
    sub.add_parser("audit").add_argument("batch", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    base = Path(
        os.environ.get("DOTA2_HOME", Path.home() / ".local/share/dota2mind")
    ).resolve()
    os.environ["DOTA2_HOME"] = str(base)
    with (base / "axe-pipeline.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.action == "audit":
            result = audit(base, args.batch.resolve())
        elif args.action == "check":
            with tempfile.TemporaryDirectory(dir=base) as tmp:
                _, prior = preflight(base, Path(tmp), args.history.resolve())
                print("preflight ok", prior["run"], prior["observations"])
                return
        else:
            require(args.pairs > 0, "pairs must be positive")
            result = run(
                base,
                args.history.resolve(),
                args.pairs,
                LANE if args.action == "lane" else RULES,
            )
        print(json.dumps({k: v for k, v in result.items() if k != "matches"}, indent=2))


if __name__ == "__main__":
    main()
