"""Verify a local NPC archive, compare with a website baseline and optionally diff snapshots."""

import argparse
import json
from pathlib import Path

from check import BASELINE, WATCH
from snapshot import SCHEMA, digest, header, version

FIELDS = {
    "cast_ranges": "AbilityCastRange",
    "cast_points": "AbilityCastPoint",
    "cooldowns": "AbilityCooldown",
    "mana_costs": "AbilityManaCost",
    "item_cost": "ItemCost",
}


def load(path):
    encoded = (path / "manifest.json").read_bytes()
    meta = json.loads(encoded)
    if meta["schema"] != SCHEMA or path.resolve().name != f"{meta['build']}-{digest(encoded)[:16]}":
        raise ValueError("Snapshot identity mismatch")
    for key, expected in meta["files"].items():
        if Path(key).is_absolute() or ".." in Path(key).parts:
            raise ValueError("Invalid snapshot path")
        if digest((path / "raw" / key).read_bytes()) != expected:
            raise ValueError(f"File checksum mismatch: {key}")
    raw = (path / "numbers.tsv").read_bytes()
    table = raw[len(header(meta)) :]
    if not raw.startswith(header(meta)) or digest(table) != meta["table_sha256"]:
        raise ValueError("Table checksum mismatch")
    fields = {}
    for line in table.decode().splitlines():
        kind, name, field, values = line.split("\t")
        fields[kind, name, field] = list(map(float, values.split()))
    if not fields or len(fields) != meta["fields"]:
        raise ValueError("Field count mismatch")
    return meta, fields


def compare(meta, fields, baseline):
    errors = []
    if meta["client"] != baseline["client"]:
        errors.append(f"client: {meta['client']} != {baseline['client']}")
    for key in ("heroes", "items"):
        if meta["catalogs"][key] != baseline[key]:
            errors.append(f"{key} index mismatch")
    matched = 0
    na = []
    for name in WATCH:
        kind = "item" if name.startswith("item_") else "ability"
        for field, expected in baseline[name].items():
            actual = fields.get((kind, name, FIELDS.get(field, field)))
            if actual == expected:
                matched += 1
            elif (
                field == "cast_ranges"
                and actual is None
                and expected == [0]
                and f"{kind}/{name}" in meta["no_target_without_range"]
            ):
                na.append(f"{name}.{field}")
            else:
                errors.append(f"{name}.{field}: VPK={actual} website={expected}")
    return matched, errors, na


def changes(before, after):
    for key in sorted(before.keys() | after.keys()):
        if before.get(key) != after.get(key):
            yield f"{'/'.join(key)}: {before.get(key)} -> {after.get(key)}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--baseline", type=Path, default=BASELINE)
    parser.add_argument("--game", type=Path, help="Require this installation to match the snapshot")
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    meta, fields = load(args.snapshot)
    if args.game and version(args.game) != (meta["build"], meta["client"]):
        raise SystemExit("Snapshot and installed game versions differ")
    print(f"Verified build={meta['build']} client={meta['client']} fields={len(fields)}")
    if args.previous:
        previous, old = load(args.previous)
        for key in sorted(previous["files"].keys() | meta["files"].keys()):
            if previous["files"].get(key) != meta["files"].get(key):
                print("Changed file:", key)
        for line in changes(old, fields):
            print(line)
    matched, errors, na = compare(meta, fields, json.loads(args.baseline.read_text()))
    print(f"Website fields matched={matched} differences={len(errors)} not_applicable={na}")
    for error in errors:
        print(error)
    if errors:
        raise SystemExit(1)
