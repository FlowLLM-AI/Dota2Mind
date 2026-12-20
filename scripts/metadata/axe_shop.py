"""Check the fixed Axe build against installed Valve recipes before launching."""

from collections import Counter
import json
from pathlib import Path
import sys

from snapshot import digest, read_npc, root, sections, version

# Single-level, home-shop recipes only. Refuse changes rather than silently
# spending on a different item or on ingredients from a secret shop.
BUILD = [
    ("quelling_blade", []),
    ("bracer", ["gauntlets", "circlet"]),
    ("phase_boots", ["boots", "chainmail", "blades_of_attack"]),
    ("blade_mail", ["broadsword", "splintmail"]),
    ("blink", []),
]


def plan(items, build=BUILD):
    orders = []
    for goal, parts in build:
        recipe = "item_recipe_" + goal
        if parts:
            (fields,) = sections(items, recipe)
            (requirements,) = sections(fields, "ItemRequirements")
            ((_, raw),) = requirements
            expected = ["item_" + part for part in parts]
            if sections(fields, "ItemResult") != ["item_" + goal] or Counter(
                v.removesuffix("*") for v in raw.split(";")
            ) != Counter(expected):
                raise ValueError("Review components for " + recipe)
            orders.extend(expected)
            (price,) = sections(fields, "ItemCost")
            if int(price) > 0:
                orders.append(recipe)
        else:
            orders.append("item_" + goal)
    for order in orders:
        (fields,) = sections(items, order)
        (cost,) = sections(fields, "ItemCost")
        if int(cost) <= 0 or "1" in sections(fields, "SecretShop"):
            raise ValueError("Unsupported purchase: " + order)
    return orders


def generate(game, folder):
    stamp = version(game)
    files = read_npc(game / "game/dota")
    if version(game) != stamp or int((folder / "build-id").read_text()) != stamp[0]:
        raise ValueError("Game build changed")
    orders = plan(root(files, "items.txt", "DOTAAbilities"))
    checked = dict(
        build=stamp[0],
        client=stamp[1],
        items_sha256=digest(files["items.txt"]),
        orders=orders,
    )
    (folder / "shop.json").write_text(
        json.dumps(checked, sort_keys=True, indent=2) + "\n"
    )
    lua = "return {" + ",".join(json.dumps(order) for order in orders) + "}\n"
    (folder / "vscripts/bots/axe_items.lua").write_text(lua)


if __name__ == "__main__":
    generate(Path(sys.argv[1]), Path(sys.argv[2]))
