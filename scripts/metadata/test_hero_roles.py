import unittest

from hero_roles import profile


class RoleTests(unittest.TestCase):
    def test_levels_do_not_imply_position(self):
        row = dict(
            id=2, name="npc_dota_hero_axe", name_loc="斧王", name_english_loc="Axe"
        )
        fields = [
            ("HeroID", "2"),
            ("Role", "Initiator,Durable"),
            ("Rolelevels", "3,3"),
            ("AttackCapabilities", "DOTA_UNIT_CAP_MELEE_ATTACK"),
        ]
        p = profile(row, fields)
        self.assertEqual(p["roles"], dict(Initiator=3, Durable=3))
        self.assertNotIn("position", p)
        for key, value in [
            ("HeroID", "3"),
            ("Role", "Carry,Carry"),
            ("Rolelevels", "3"),
            ("Rolelevels", "3,4"),
            ("AttackCapabilities", "unknown"),
        ]:
            with self.assertRaises(ValueError):
                profile(row, list({**dict(fields), key: value}.items()))
        with self.assertRaises(ValueError):
            profile(row, fields + fields[:1])
