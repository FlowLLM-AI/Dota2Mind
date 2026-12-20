import json
import unittest
from unittest.mock import Mock

import check
import notify


class MetadataTests(unittest.TestCase):
    def setUp(self):
        self.old = json.loads(check.BASELINE.read_text())
        self.new = json.loads(check.BASELINE.read_text())

    def test_order_and_translations_are_ignored(self):
        entries = [{"id": 1, "name": "a"}, {"id": 2, "name": "b"}]
        before = check.index(entries)
        entries[0]["name_loc"] = "A"
        self.assertEqual(check.index(entries[::-1]), before)
        entries[0]["name"] = "c"
        self.assertNotEqual(check.index(entries), before)

    def test_bad_catalog(self):
        row = {"id": 1, "name": "a"}
        for rows in ([], [row, row], [row, dict(row, id=2)]):
            with self.assertRaises(ValueError):
                check.index(rows)

    def test_no_change(self):
        self.assertEqual(check.report(self.old, self.new), "")

    def test_hotfix_without_patch(self):
        self.new["client"] += 1
        diff = check.report(self.old, self.new)
        self.assertIn("ClientVersion", diff)
        self.assertNotIn("--blink", diff)

    def test_field_without_version_change(self):
        self.new["item_blink"]["blink_range"] = [1111]
        diff = check.report(self.old, self.new)
        self.assertIn("item_blink.blink_range", diff)
        self.assertIn("→ [1111]", diff)
        self.assertIn("--blink", diff)
        self.assertNotIn("蚀脑", diff)

    def test_changes_need_two_consistent_reads(self):
        self.new["client"] += 1
        with self.assertRaises(ValueError):
            check.confirmed_report(self.old, self.new, lambda: self.old)
        self.assertTrue(check.confirmed_report(self.old, self.new, lambda: self.new))
        check.confirmed_report(self.old, self.old, lambda: self.fail("unnecessary read"))

    def test_missing_field(self):
        del self.new["axe_berserkers_call"]["radius"]
        with self.assertRaises(ValueError):
            check.report(self.old, self.new)

    def test_missing_hero_blocks_partial_report(self):
        responses = iter(
            [
                {"result": {"active_version": 1, "success": True}},
                {"success": True, "patches": [{"patch_number": "7.42", "patch_timestamp": 1}]},
                {"result": {"data": {"heroes": [{"id": 1, "name": "other"}]}}},
                {"result": {"data": {"itemabilities": [{"id": 1, "name": "item_blink"}]}}},
            ]
        )
        with self.assertRaisesRegex(ValueError, "npc_dota_hero_axe"):
            check.sample(lambda url: next(responses))


class NotificationTests(unittest.TestCase):
    def setUp(self):
        self.issue = {
            "number": 8,
            "user": {"login": "github-actions[bot]"},
            "state": "open",
            "body": notify.MARKER + "\nold",
        }

    def test_empty_diff_never_calls_github(self):
        api = Mock()
        notify.notify("owner/repo", "", api)
        api.assert_not_called()

    def test_create_ignores_other_issues_and_prs(self):
        api = Mock(
            return_value=[
                dict(self.issue, user={"login": "owner"}),
                dict(self.issue, pull_request={}),
                dict(self.issue, body=None),
            ]
        )
        notify.notify("owner/repo", "new", api)
        api.assert_called_with(
            "POST", "repos/owner/repo/issues", {"title": notify.TITLE, "body": notify.MARKER + "\nnew"}
        )

    def test_no_duplicate_even_after_closure(self):
        for state in ("open", "closed"):
            api = Mock(return_value=[dict(self.issue, state=state)])
            notify.notify("owner/repo", "old", api)
            self.assertEqual(api.call_count, 1)

    def test_update_latest_report(self):
        api = Mock(return_value=[self.issue])
        notify.notify("owner/repo", "new", api)
        api.assert_called_with("PATCH", "repos/owner/repo/issues/8", {"body": notify.MARKER + "\nnew"})

    def test_api_failure_does_not_create(self):
        api = Mock(side_effect=OSError)
        with self.assertRaises(OSError):
            notify.notify("owner/repo", "change", api)
        self.assertEqual(api.call_count, 1)


if __name__ == "__main__":
    unittest.main()
