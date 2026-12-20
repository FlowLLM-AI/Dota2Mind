import unittest

from axe_shop import COMPONENTS, LATE, plan

BUILD = [
    ("phase_boots", ["boots", "chainmail", "blades_of_attack"]),
    ("blade_mail", ["broadsword", "splintmail"]),
]


def fixture():
    items = []
    for goal, parts in BUILD:
        for part in parts:
            items.append(("item_" + part, [("ItemCost", "100")]))
        ingredients = ";".join("item_" + p for p in parts).replace("boots", "boots*")
        items.append(
            (
                "item_recipe_" + goal,
                [
                    ("ItemResult", "item_" + goal),
                    ("ItemCost", "400" if goal == "blade_mail" else "0"),
                    ("ItemRequirements", [("01", ingredients)]),
                ],
            )
        )
    return items


class ShopTests(unittest.TestCase):
    def test_only_buy_paid_recipe(self):
        self.assertEqual(
            plan(fixture(), BUILD),
            [
                "item_boots",
                "item_chainmail",
                "item_blades_of_attack",
                "item_broadsword",
                "item_splintmail",
                "item_recipe_blade_mail",
            ],
        )

    def test_nested_growth_plan(self):
        items = {}
        for goal, parts in [*COMPONENTS.items(), *LATE]:
            for name in parts:
                items["item_" + name] = [("ItemCost", "100")]
            items["item_recipe_" + goal] = [
                ("ItemCost", "0" if goal == "sange_and_yasha" else "500"),
                ("ItemResult", "item_" + goal),
                ("ItemRequirements", [("01", ";".join("item_" + p for p in parts))]),
            ]
        self.assertEqual(
            plan(list(items.items()), LATE),
            [
                "item_ogre_axe",
                "item_belt_of_strength",
                "item_recipe_sange",
                "item_blade_of_alacrity",
                "item_boots_of_elves",
                "item_recipe_yasha",
                "item_mithril_hammer",
                "item_belt_of_strength",
                "item_recipe_basher",
            ],
        )
        items["item_recipe_sange_and_yasha"][0] = ("ItemCost", "10")
        with self.assertRaisesRegex(ValueError, "recipe cost"):
            plan(list(items.items()), LATE)
        del items["item_recipe_sange"]
        with self.assertRaises(ValueError):
            plan(list(items.items()), LATE)

    def test_old_blade_mail_cannot_start(self):
        bad = [("blade_mail", ["broadsword", "chainmail"])]
        with self.assertRaisesRegex(ValueError, "item_recipe_blade_mail"):
            plan(fixture(), bad)

    def test_missing_ambiguous_and_remote_ingredients(self):
        cases = [fixture()[:-1], fixture() + fixture()[:1]]
        remote = fixture()
        remote[1][1].append(("SecretShop", "1"))
        cases.append(remote)
        for case in cases:
            with self.assertRaises(ValueError):
                plan(case, BUILD)


if __name__ == "__main__":
    unittest.main()
