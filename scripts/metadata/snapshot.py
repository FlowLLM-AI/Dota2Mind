"""Extract a versioned, offline Dota 2 NPC snapshot from a local Steam installation."""

import argparse
import hashlib
import json
import math
import re
import struct
import tempfile
import zlib
from collections import defaultdict
from pathlib import Path

from check import index

HEADER = struct.Struct("<III")
ENTRY = struct.Struct("<IHHIIH")
SCHEMA = 1


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_npc(directory):
    """Read only scripts/npc from a Valve VPK. Check preloaded + archive bytes together."""
    with (directory / "pak01_dir.vpk").open("rb") as index:
        signature, version, size = HEADER.unpack(index.read(HEADER.size))
        if signature != 0x55AA1234 or version not in (1, 2):
            raise ValueError("Unsupported VPK")
        offset = 28 if version == 2 else 12
        index.seek(offset)
        tree = index.read(size)
        if len(tree) != size:
            raise ValueError("Truncated VPK tree")
        pos = 0

        def string():
            nonlocal pos
            end = tree.index(0, pos)
            value = tree[pos:end].decode("utf-8")
            pos = end + 1
            return value

        result = {}
        for ext in iter(string, ""):
            for folder in iter(string, ""):
                for name in iter(string, ""):
                    crc, preload, part, start, length, end = ENTRY.unpack_from(tree, pos)
                    pos += ENTRY.size
                    pos += preload
                    if end != 65535 or pos > size:
                        raise ValueError("Corrupt VPK entry")
                    path = f"{folder}/{name}.{ext}"
                    if not path.startswith("scripts/npc/"):
                        continue
                    key = path[len("scripts/npc/") :]
                    if (
                        not re.fullmatch(r"[A-Za-z0-9_./-]+", key)
                        or any(p in ("", ".", "..") for p in key.split("/"))
                        or key in result
                    ):
                        raise ValueError(f"Unsafe or duplicate path: {path}")
                    data = tree[pos - preload : pos]
                    if length:
                        if part == 0x7FFF:
                            index.seek(offset + size + start)
                            data += index.read(length)
                        else:
                            with (directory / f"pak01_{part:03d}.vpk").open("rb") as archive:
                                archive.seek(start)
                                data += archive.read(length)
                    if len(data) != length + preload or zlib.crc32(data) != crc:
                        raise ValueError(f"VPK checksum mismatch: {key}")
                    result[key] = data
        if pos != size:
            raise ValueError("Unexpected trailing VPK tree data")
        return result


# Keep pairs in order, including duplicate keys. Reject unrecognized KV syntax.
TOKEN = re.compile(r'\s+|//[^\r\n]*|"(?:\\.|[^"\\])*"|[{}]|[^\s"{}]+')


def parse(data):
    text = data.decode("utf-8-sig")
    stack = []
    pairs = []
    key = None
    pos = 0
    for match in TOKEN.finditer(text):
        if match.start() != pos:
            raise ValueError(f"Invalid KeyValues at byte/character {pos}")
        pos = match.end()
        token = match[0]
        if token.isspace() or token.startswith("//"):
            continue
        if token == "{":
            if key is None:
                raise ValueError("Missing section name")
            child = []
            pairs.append((key, child))
            stack.append(pairs)
            pairs, key = child, None
        elif token == "}":
            if key is not None or not stack:
                raise ValueError("Unexpected closing brace")
            pairs = stack.pop()
        else:
            value = token[1:-1] if token.startswith('"') else token
            if key is None:
                key = value
            else:
                pairs.append((key, value))
                key = None
    if key is not None or stack or pos != len(text):
        raise ValueError("Incomplete KeyValues")
    return pairs


def sections(pairs, key):
    return [value for name, value in pairs if name == key]


def root(files, path, key):
    try:
        (block,) = sections(parse(files[path]), key)
        if not isinstance(block, list):
            raise ValueError(key)
        return block
    except (KeyError, ValueError) as exc:
        raise ValueError(f"Cannot read {path} / {key}: {exc}") from exc


def entities(files, skipped):
    hero_index = parse(files["npc_heroes.txt"])
    paths = sections(hero_index, "#base")
    if not paths or len(paths) != len(set(paths)):
        raise ValueError("Missing or duplicate hero imports")
    for path in paths:
        for name, hero in root(files, path, "DOTAHeroes"):
            if not isinstance(hero, list):
                continue
            yield "hero", name, hero
            for abilities in sections(hero, "AbilityDefinitions"):
                for spell, fields in abilities:
                    if isinstance(fields, list):
                        yield "ability", spell, fields
                    else:
                        skipped.append(f"{path}/AbilityDefinitions/{spell}")
    for kind, path, group in (
        ("ability", "npc_abilities.txt", "DOTAAbilities"),
        ("item", "items.txt", "DOTAAbilities"),
        ("unit", "npc_units.txt", "DOTAUnits"),
    ):
        for name, fields in root(files, path, group):
            if isinstance(fields, list):
                yield kind, name, fields


def base_fields(fields):
    for key, value in fields:
        if key == "AbilityValues":
            for field, special in value:
                if isinstance(special, str):
                    yield field, special
                else:
                    for base in sections(special, "value"):
                        yield field, base
        elif isinstance(value, str):
            yield key, value


def project(files):
    definitions = defaultdict(set)
    names = defaultdict(set)
    skipped = []
    behavior = defaultdict(list)
    for kind, name, fields in entities(files, skipped):
        names[kind].add(name)
        if kind in ("ability", "item"):
            behavior[kind, name].append(sections(fields, "AbilityBehavior"))
        for field, value in base_fields(fields):
            values = value.split()
            if not values:
                continue
            try:
                numbers = tuple(map(float, values))
            except ValueError:
                continue
            if all(math.isfinite(n) for n in numbers):
                definitions[kind, name, field].add(numbers)
    if set(names) != {"hero", "ability", "item", "unit"}:
        raise ValueError("Incomplete NPC groups")
    if "npc_dota_hero_base" not in names["hero"]:
        raise ValueError("Missing hero templates")
    ids = root(files, "npc_ability_ids.txt", "DOTAAbilityIDs")
    (groups,) = sections(ids, "ItemAbilities")
    item_ids = {}
    for _, group in groups:
        for item, number in group:
            if item in item_ids and item_ids[item] != int(number):
                raise ValueError(f"Ambiguous item ID: {item}")
            item_ids[item] = int(number)
    for name in names["item"]:
        definitions["item", name, "ItemID"].add((float(item_ids[name]),))

    def catalog(kind, field, exclude=()):
        entries = []
        for name in names[kind].difference(exclude):
            ((number,),) = definitions[kind, name, field]
            if not number.is_integer():
                raise ValueError(f"Invalid ID: {name}")
            entries.append({"name": name, "id": int(number)})
        return index(entries)

    catalogs = {
        "heroes": catalog("hero", "HeroID", ("npc_dota_hero_base", "npc_dota_hero_target_dummy")),
        "items": catalog("item", "ItemID"),
    }
    # Skip only the range comparison for unambiguously untargeted abilities.
    no_range = []
    for (kind, name), modes in sorted(behavior.items()):
        if (kind, name, "AbilityCastRange") in definitions or len(modes) != 1 or len(modes[0]) != 1:
            continue
        flags = {v.strip() for v in modes[0][0].split("|")}
        if "DOTA_ABILITY_BEHAVIOR_NO_TARGET" in flags and not flags.intersection(
            {"DOTA_ABILITY_BEHAVIOR_POINT", "DOTA_ABILITY_BEHAVIOR_UNIT_TARGET"}
        ):
            no_range.append(f"{kind}/{name}")

    rows = []
    conflicts = {}
    for key, choices in sorted(definitions.items()):
        if len(choices) != 1:
            conflicts["/".join(key)] = sorted(choices)
            continue
        if any(not part or any(c in part for c in "\r\n\t") for part in key):
            raise ValueError(f"Invalid field: {key}")
        levels = " ".join(str(x) for x in next(iter(choices)))
        rows.append("\t".join((*key, levels)) + "\n")
    return (
        "".join(rows).encode(),
        {k: len(v) for k, v in names.items()},
        conflicts,
        skipped,
        catalogs,
        no_range,
    )


def version(game):
    manifest = parse((game / "steamapps/appmanifest_570.acf").read_bytes())
    (state,) = sections(manifest, "AppState")
    app = dict(state)
    steam = (game / "game/dota/steam.inf").read_text()
    client = re.search(r"^ClientVersion=(\d+)\s*$", steam, re.M)
    if app["appid"] != "570" or app["StateFlags"] != "4" or not client:
        raise ValueError("Expected a fully installed Dota 2")
    return int(app["buildid"]), int(client[1])


def header(manifest):
    return "dota2mind-v{schema}\t{build}\t{client}\t{fields}\t{table_sha256}\n".format(
        **manifest
    ).encode()


def extract(game, output):
    build, client = version(game)
    files = read_npc(game / "game/dota")
    if version(game) != (build, client):
        raise ValueError("Game changed while extracting")
    table, counts, conflicts, skipped, catalogs, no_range = project(files)
    manifest = {
        "schema": SCHEMA,
        "build": build,
        "client": client,
        "files": {key: digest(data) for key, data in files.items()},
        "definitions": counts,
        "fields": table.count(b"\n"),
        "catalogs": catalogs,
        "no_target_without_range": no_range,
        "conflicts": conflicts,
        "skipped": skipped,
        "table_sha256": digest(table),
    }
    encoded = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode()
    target = output / f"{build}-{digest(encoded)[:16]}"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        stage = Path(tmp)
        for key, data in files.items():
            path = stage / "raw" / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        (stage / "numbers.tsv").write_bytes(header(manifest) + table)
        (stage / "manifest.json").write_bytes(encoded)
        if target.exists():
            for path in stage.rglob("*"):
                if (
                    path.is_file()
                    and (target / path.relative_to(stage)).read_bytes() != path.read_bytes()
                ):
                    raise ValueError(f"Existing snapshot differs: {path.name}")
        else:
            stage.rename(target)
    print(
        f"{target}  files={len(files)} definitions={counts} fields={manifest['fields']} conflicts={len(conflicts)}"
    )
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", type=Path, help="Steam install containing steamapps/ and game/")
    parser.add_argument("output", type=Path, help="Parent of immutable snapshots")
    args = parser.parse_args()
    extract(args.game, args.output)
