"""Join Valve names to verified client role tags. Never infer a farm position."""

import argparse
import json
from pathlib import Path

from check import FEED, fetch, index
from snapshot import entities, sections
from verify import load

URL = FEED + "herolist?language=schinese"


def profile(row, fields):
    (hero_id,) = sections(fields, "HeroID")
    (tags,) = sections(fields, "Role")
    (weights,) = sections(fields, "Rolelevels")
    (attack,) = sections(fields, "AttackCapabilities")
    names = tags.split(",")
    roles = dict(zip(names, map(int, weights.split(",")), strict=True))
    if (
        int(hero_id) != row["id"]
        or not all(names)
        or len(names) != len(roles)
        or not all(1 <= n <= 3 for n in roles.values())
        or attack not in ("DOTA_UNIT_CAP_MELEE_ATTACK", "DOTA_UNIT_CAP_RANGED_ATTACK")
    ):
        raise ValueError("Review hero fields for " + row["name"])
    return dict(
        id=row["id"],
        name=row["name_loc"],
        english=row["name_english_loc"],
        internal=row["name"],
        attack=attack.split("_")[3],
        roles=roles,
    )


def export(folder, feed):
    meta, _ = load(folder)
    rows = feed["result"]["data"]["heroes"]
    if index(rows) != meta["catalogs"]["heroes"]:
        raise ValueError("Valve catalog differs from the local snapshot")
    files = {k: (folder / "raw" / k).read_bytes() for k in meta["files"]}
    heroes = {}
    for kind, name, fields in entities(files, []):
        if kind == "hero":
            if name in heroes:
                raise ValueError("Ambiguous hero " + name)
            heroes[name] = fields
    return dict(
        snapshot=folder.resolve().name,
        client=meta["client"],
        roster_url=URL,
        roster=[
            profile(r, heroes[r["name"]]) for r in sorted(rows, key=lambda r: r["id"])
        ],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument(
        "--feed", type=Path, help="Saved official herolist response for offline use"
    )
    args = parser.parse_args()
    feed = json.loads(args.feed.read_text()) if args.feed else fetch(URL)
    print(json.dumps(export(args.snapshot, feed), ensure_ascii=False, indent=2))
