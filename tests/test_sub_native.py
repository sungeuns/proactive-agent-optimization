"""No network calls, live subscriptions, WordPress process or downloads are needed."""

import json
import unittest
from copy import deepcopy
from urllib.parse import parse_qsl

from optional.sub_native import BASE, HUBS, PAIR, RELAY, audit


class SubNativeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = json.loads(BASE.read_bytes())
        cls.extra = json.loads(RELAY.read_bytes())

    def test_totals(self):
        self.assertEqual(
            audit(self.main, self.extra),
            {
                "routes_per_installation_state": 10,
                "hub_routes": 6,
                "native_blocked": 12,
                "native_topics": 6,
                "also_advertised": 2,
                "store_edits": 11,
                "store_changes": 8,
                "relay_revisions": 6,
                "discovery_matches": 12,
                "no_hub_controls": 6,
                "guest_quotes": 27,
            },
        )

    def test_html_and_feed_discovery(self):
        for name, before in self.main["before"].items():
            self.assertEqual(before["hub"], [])
            after = self.main["after"][name]
            if name.startswith(("comments_", "reviews_", "site_")):
                self.assertEqual(after["hub"], HUBS)
                self.assertEqual(len(after["self"]), 2)
                self.assertTrue(after["self"][-1].endswith(after["path"]))
            else:
                self.assertEqual(after["hub"], [])
                self.assertEqual(after["self"], before["self"])
        self.assertEqual(self.main["after"]["reviews_atom"]["self"][0], "")

    def test_only_posts_triggered(self):
        for row in self.main["rows"]:
            should_post = row["op"] in {"article", "edit", "notice", "correct"}
            self.assertEqual(len(row["requests"]), 3 if should_post else 0)
            self.assertEqual(row["blocked"], len(row["requests"]))
            for request in row["requests"]:
                pairs = parse_qsl(request["form"], strict_parsing=True)
                self.assertEqual(pairs[0], ("hub.mode", "publish"))
                self.assertEqual([key for key, _ in pairs[1:]], ["hub.url"] * 6)
                self.assertFalse(
                    any("product" in url or "comments" in url for _, url in pairs)
                )

    def test_separate_disclosure(self):
        for row in self.extra["rows"]:
            if row["op"] in {"other", "note", "bounce"}:
                self.assertNotIn("ping", row)
                self.assertIsNone(row["doc"])
                continue
            form = row["ping"]["forms"][0]
            self.assertEqual(
                parse_qsl(form), [("hub.mode", "publish"), ("hub.url", PAIR["self"])]
            )
            self.assertEqual(row["found"]["header"], row["found"]["embedded"])
            self.assertEqual(row["found"]["neither"], "websub_no_hub_found")
        for token in (b"@", b"internal note", b"private", b"demoonly"):
            self.assertNotIn(token, BASE.read_bytes() + RELAY.read_bytes())

    def test_altered_records_fail(self):
        for which, path, value in [
            (0, ("plugin", "version"), "0.1"),
            (0, ("after", "catalog_atom", "hub"), HUBS),
            (0, ("rows", 8, "actions"), []),
            (0, ("rows", 9, "cart", "shipping"), 15000),
            (0, ("rows", 12, "requests", 0, "form"), "hub.mode=subscribe"),
            (0, ("rows", 12, "blocked"), 0),
            (1, ("rows", 0, "revision"), True),
            (1, ("rows", 0, "doc", "email"), "private"),
            (1, ("rows", 2, "found", "header", "self"), "unknown"),
            (1, ("rows", 3, "found", "neither"), PAIR),
            (1, ("rows", 4, "ping", "blocked"), 0),
        ]:
            args = deepcopy((self.main, self.extra))
            item = args[which]
            for key in path[:-1]:
                item = item[key]
            item[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                audit(*args)
