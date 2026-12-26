"""Run with python3 -m unittest discover -s scripts."""

import unittest
from unittest.mock import patch

import sync_projects as sync

PROFILE = """# Public tools

## Open-source projects

| Project | What you can do |
| --- | --- |
| [First](https://github.com/deepsearchapp/first) | Check `this`. |

## Other

Leave this alone.
"""


def release(tag, day, **extra):
    return dict(tag_name=tag, published_at=f"2026-01-{day:02}T00:00:00Z",
                id=day, draft=False, prerelease=False) | extra


FIRST = ("first", "Different description", release("v1", 1))
SECOND = ("second", "Second tool", release("v2", 2))


class TestSync(unittest.TestCase):
    def test_new_project_and_followup(self):
        current = sync.render(PROFILE, [FIRST, SECOND], {"second": ("Second", "Try it.")})
        self.assertIn("[Second]", current)
        self.assertIn("Try it.", current)
        self.assertIn("Check `this`.", current)
        self.assertTrue(current.startswith("# Public tools\n\n## Open-source projects\n\n"))
        self.assertTrue(current.endswith("\n\n## Other\n\nLeave this alone.\n"))
        self.assertLess(current.index("[Second]"), current.index("[First]"))
        self.assertEqual(sync.render(current, [SECOND, FIRST], {}), current)
        updated = sync.render(current, [SECOND, ("first", None, release("v3", 3))], {})
        self.assertLess(updated.index("[First]"), updated.index("[Second]"))
        self.assertEqual(updated.count("[First]"), 1)
        self.assertIn("first/releases/tag/v3", updated)
        self.assertNotIn("first/releases/tag/v1", updated)

    def test_no_private_or_unpublished_entries(self):
        def repo(name, private=False):
            return dict(name=name, visibility="private" if private else "public",
                        private=private, owner={"login": "deepsearchapp"})
        repos = [repo("secret", True), repo(".github"), repo("draft"), repo("first")]
        draft = release("draft", 5, draft=True)
        with patch.object(sync, "api", side_effect=[
                repos, [draft], [release("v2", 2), draft, release("v1", 1)]]) as api:
            entries = list(sync.catalog())
        self.assertEqual(api.call_count, 3)
        self.assertEqual(entries, [("first", None, release("v2", 2))])

    def test_metadata_cannot_add_rows_or_links(self):
        second = ("second", "Hi |\n[click](https://example.org) <b>", release("v2/rc", 2, prerelease=True))
        result = sync.render(PROFILE, [FIRST, second], {})
        self.assertIn("v2%2Frc", result)
        self.assertIn("(pre-release)", result)
        self.assertNotIn("[click]", result)
        self.assertNotIn("<b>", result)
        self.assertEqual(sync.render(result, [FIRST, second], {}), result)

    def test_missing_or_ambiguous_input_fails_closed(self):
        for old, data in [(PROFILE, [SECOND]), (PROFILE, [FIRST, FIRST]),
                          (PROFILE + PROFILE, [FIRST]), (PROFILE.replace("Project |", "Custom |"), [FIRST])]:
            with self.assertRaises(ValueError):
                sync.render(old, data, {})

    def test_preview_and_unchanged_runs_never_write(self):
        current = sync.render(PROFILE, [FIRST], {})
        with patch.object(sync, "api") as api, patch.object(sync, "catalog", return_value=[FIRST]), \
                patch.object(sync, "read_profile", side_effect=[(PROFILE, "a"), (current, "b")]), \
                patch("builtins.print"):
            sync.sync(False, {})
            sync.sync(True, {})
            api.assert_not_called()

    def test_write_uses_current_file_sha_and_verifies_result(self):
        with patch.object(sync, "read_profile", side_effect=[(PROFILE, "current"), ("unexpected", "b")]), \
                patch.object(sync, "catalog", return_value=[FIRST]), patch.object(sync, "api") as api, \
                patch("builtins.print"):
            with self.assertRaises(RuntimeError):
                sync.sync(True, {})
        self.assertEqual(api.call_args.args[0], sync.FILE)
        self.assertEqual(api.call_args.args[1]["sha"], "current")
