import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

import snapshot
import verify


def fixture():
    return {
        "npc_heroes.txt": b'#base "base.txt"\n#base "axe.txt"\n"DOTAHeroes" {}',
        "base.txt": b'"DOTAHeroes" { "npc_dota_hero_base" {} }',
        "axe.txt": b"""// hero
        "DOTAHeroes" { "npc_dota_hero_axe" { "HeroID" "2" "AbilityDefinitions" {
           "spell" { "AbilityBehavior" "DOTA_ABILITY_BEHAVIOR_NO_TARGET"
               "AbilityValues" { "radius" { "value" "315" "talent" "+70" }
               "damage" "0 10 20" "dynamic" { "dynamic_value" "true" } }
               "AbilityCooldown" "1" "AbilityCooldown" "2" }
           "AbilityCastPoint" "0.3"
        } } }""",
        "npc_abilities.txt": b'"DOTAAbilities" { "Version" "1" }',
        "items.txt": b'"DOTAAbilities" { "item_blink" { "ItemCost" "100" } }',
        "npc_ability_ids.txt": b'"DOTAAbilityIDs" { "ItemAbilities" { "Locked" { "item_blink" "1" } } }',
        "npc_units.txt": b'"DOTAUnits" { "creep" { "Level" "1" } }',
    }


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_vpk_inline_and_external_archive_with_preload(self):
        data = b"abc"
        for part in (0x7FFF, 3):
            tree = (
                b"txt\0scripts/npc\0sample\0"
                + snapshot.ENTRY.pack(zlib.crc32(data), 1, part, 0, 2, 65535)
                + b"a\0\0\0"
            )
            info = struct.pack("<7I", 0x55AA1234, 2, len(tree), 2, 0, 0, 0)
            (self.tmp / "pak01_dir.vpk").write_bytes(info + tree + (b"bc" if part == 0x7FFF else b""))
            (self.tmp / "pak01_003.vpk").write_bytes(b"bc")
            self.assertEqual(snapshot.read_npc(self.tmp), {"sample.txt": data})
        (self.tmp / "pak01_003.vpk").write_bytes(b"xx")
        with self.assertRaisesRegex(ValueError, "checksum"):
            snapshot.read_npc(self.tmp)

    def test_keyvalues_preserves_duplicates_and_quoted_comments(self):
        self.assertEqual(snapshot.parse(b'"k" "//" // comment\n"k" "0"'), [("k", "//"), ("k", "0")])
        for data in (b'"k" {', b'"k"', b"}", b'"k" "unfinished'):
            with self.assertRaises(ValueError):
                snapshot.parse(data)

    def test_archive_replay_and_conflicts(self):
        with (
            patch.object(snapshot, "version", return_value=(55, 5)),
            patch.object(snapshot, "read_npc", return_value=fixture()),
        ):
            path = snapshot.extract(self.tmp, self.tmp)
            self.assertEqual(snapshot.extract(self.tmp, self.tmp), path)
            meta, fields = verify.load(path)
            self.assertIn("ability/spell/AbilityCooldown", meta["conflicts"])
            self.assertNotIn(("ability", "spell", "AbilityCooldown"), fields)
            self.assertNotIn(("ability", "spell", "dynamic"), fields)
            self.assertEqual(fields["ability", "spell", "damage"], [0, 10, 20])
            self.assertEqual(fields["ability", "spell", "radius"], [315])
            self.assertEqual(fields["item", "item_blink", "ItemID"], [1])
            self.assertEqual(meta["skipped"], ["axe.txt/AbilityDefinitions/AbilityCastPoint"])
            baseline = {"client": 5, **meta["catalogs"], "spell": {"radius": [315], "cast_ranges": [0]}}
            with patch.object(verify, "WATCH", ["spell"]):
                self.assertEqual(verify.compare(meta, fields, baseline), (1, [], ["spell.cast_ranges"]))
                baseline["spell"]["cast_ranges"] = [10]
                self.assertTrue(verify.compare(meta, fields, baseline)[1])
            for target in (path / "numbers.tsv", path / "raw/axe.txt", path / "manifest.json"):
                original = target.read_bytes()
                target.write_bytes(original + b" ")
                with self.assertRaises(ValueError):
                    verify.load(path)
                with self.assertRaises(ValueError):
                    snapshot.extract(self.tmp, self.tmp)
                target.write_bytes(original)

    def test_incomplete_snapshot_fails(self):
        files = fixture()
        del files["axe.txt"]
        with self.assertRaises(ValueError):
            snapshot.project(files)
        with (
            patch.object(snapshot, "version", side_effect=[(1, 2), (2, 3)]),
            patch.object(snapshot, "read_npc", return_value=fixture()),
        ):
            with self.assertRaisesRegex(ValueError, "Game changed"):
                snapshot.extract(self.tmp, self.tmp)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_diff_add_remove_change(self):
        a, b, c = [("ability", "spell", name) for name in "abc"]
        self.assertEqual(
            list(verify.changes({a: [1], b: [2]}, {b: [3], c: [4]})),
            [
                "ability/spell/a: [1] -> None",
                "ability/spell/b: [2] -> [3]",
                "ability/spell/c: None -> [4]",
            ],
        )


if __name__ == "__main__":
    unittest.main()
