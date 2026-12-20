"""Check the fixed Axe build against installed Valve recipes before launching."""

import argparse
from collections import Counter
import json
from pathlib import Path

from snapshot import digest, read_npc, root, sections, version

# Explicit home-shop recipes only. Refuse changes rather than silently
# spending on a different item or on ingredients from a secret shop.
BUILD = [
    ("quelling_blade", []),
    ("bracer", ["gauntlets", "circlet"]),
    ("phase_boots", ["boots", "chainmail", "blades_of_attack"]),
    ("blade_mail", ["broadsword", "splintmail"]),
    ("blink", []),
]


LATE = [
    ("sange_and_yasha", ["sange", "yasha"]),
    ("basher", ["mithril_hammer", "belt_of_strength"]),
]
COMPONENTS = {
    "sange": ["ogre_axe", "belt_of_strength"],
    "yasha": ["blade_of_alacrity", "boots_of_elves"],
}


def plan(items, build=BUILD):
    orders = []

    def expand(goal, parts):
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
            for part in parts:
                expand(part, COMPONENTS.get(part))
            (price,) = sections(fields, "ItemCost")
            if goal == "sange_and_yasha" and int(price) != 0:
                raise ValueError("Review recipe cost for " + recipe)
            if int(price) > 0:
                orders.append(recipe)
        else:
            orders.append("item_" + goal)

    for goal, parts in build:
        expand(goal, parts)
    for order in orders:
        (fields,) = sections(items, order)
        (cost,) = sections(fields, "ItemCost")
        if int(cost) <= 0 or "1" in sections(fields, "SecretShop"):
            raise ValueError("Unsupported purchase: " + order)
    return orders


def generate(game, folder, growth=False):
    stamp = version(game)
    files = read_npc(game / "game/dota")
    if version(game) != stamp or int((folder / "build-id").read_text()) != stamp[0]:
        raise ValueError("Game build changed")
    items = root(files, "items.txt", "DOTAAbilities")
    orders = plan(items, BUILD + LATE if growth else BUILD)
    checked = dict(
        build=stamp[0],
        client=stamp[1],
        items_sha256=digest(files["items.txt"]),
        orders=orders,
        growth=growth,
    )
    if growth:
        costs = [
            int(sections(sections(items, name)[0], "ItemCost")[0]) for name in orders
        ]
        checked["late_cost"] = sum(costs[orders.index("item_blink") + 1 :])
    (folder / "shop.json").write_text(
        json.dumps(checked, sort_keys=True, indent=2) + "\n"
    )
    lua = "return {" + ",".join(json.dumps(order) for order in orders) + "}\n"
    (folder / "vscripts/bots/axe_items.lua").write_text(lua)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("game", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--growth", action="store_true")
    generate(**vars(parser.parse_args()))
