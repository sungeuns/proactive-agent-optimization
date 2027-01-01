"""Only the three self-contained screens and guides belong in the decision kit."""

import posixpath
import re
import unittest

from optional import catch_renew_alarm_kit as kit


class DecisionKit(unittest.TestCase):
    def test_consistent_references_and_screens(self):
        data = kit.package()
        self.assertEqual(kit.package(), data)
        files = kit.files()
        self.assertEqual(kit.check(data)["files"], sorted(files))
        self.assertEqual(len(files), 5)
        for path, raw in files.items():
            source = raw.decode()
            if path.endswith(".md"):
                for target in re.findall(r"\]\(([^)]+)\)", source):
                    if not target.startswith("https://"):
                        self.assertIn(
                            posixpath.normpath(
                                posixpath.join(posixpath.dirname(path), target)
                            ),
                            files,
                        )
            else:
                self.assertNotRegex(
                    source,
                    r"(?i)\b(?:href|src)\s*=\s*[\"'](?:https?:)?//|\b(?:fetch|WebSocket|XMLHttpRequest|sendBeacon)\s*\(",
                )

    def test_reject_extras_or_replaced_data(self):
        for patch in ({"private.txt": b""}, {kit.PAGES[1]: b""}):
            with self.assertRaises(ValueError):
                kit.check(kit._zip(kit.files() | patch))
