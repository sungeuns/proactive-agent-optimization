"""Regression tests for the two pinned Hermes readers. No local installation needed."""

import json
import unittest
from unittest.mock import patch
from xml.etree.ElementTree import fromstring

from optional import catch_renew_nowfeed_host as host


class NowFeedHostTest(unittest.TestCase):
    def setUp(self):
        self.source = json.loads(host.DATA.read_bytes())

    def test_frozen_offline(self):
        with patch.object(host, "capture", side_effect=AssertionError("no scripts")):
            self.assertEqual(
                host.compute(),
                {
                    "entries": [1, 1, 1, 11],
                    "emitted": {
                        "default": [0, 0, 1, 10, 0],
                        "uncapped": [0, 0, 1, 11, 0],
                        "late": [0, 0],
                        "raise_after": [0, 10, 0],
                    },
                },
            )
        with patch.object(host, "PIN", ""), self.assertRaises(ValueError):
            host.compute()

    def test_atom_ids_and_same_product(self):
        ns = {"a": "http://www.w3.org/2005/Atom"}
        first, edit, notice = [
            fromstring(host.atom(i)).find("a:entry", ns) for i in range(3)
        ]
        self.assertEqual(
            first.findtext("a:id", namespaces=ns), edit.findtext("a:id", namespaces=ns)
        )
        self.assertNotEqual(
            edit.findtext("a:id", namespaces=ns), notice.findtext("a:id", namespaces=ns)
        )
        self.assertEqual(
            edit.find("a:link", ns).get("href"), notice.find("a:link", ns).get("href")
        )
        self.assertNotIn("id", self.source["read"][2]["entries"][0])
        self.assertEqual(
            self.source["watch"]["default"][2]["stdout"],
            "## A two now\nhttps://shop.invalid/pair\n",
        )

    def test_flags_and_hidden_tail(self):
        rows = self.source["watch"]
        self.assertEqual(rows["default"][3]["seen"], rows["uncapped"][3]["seen"])
        self.assertEqual(len(rows["default"][3]["seen"]), 13)
        self.assertIn("urn:example:later", rows["default"][3]["seen"])
        self.assertNotIn("A two again", rows["default"][3]["stdout"])
        self.assertIn(
            "## A two again\nhttps://shop.invalid/feed/help\n\nA2 176640",
            rows["uncapped"][3]["stdout"],
        )
        self.assertEqual(
            self.source["read"][-1]["entries"][-1]["link"], "https://shop.invalid/pair"
        )
        self.assertEqual(rows["raise_after"][-1]["stdout"], "")

    def test_mutated_observation(self):
        for path, change in [
            (("watch", "default", 0, "stdout"), "fake"),
            (("watch", "default", 3, "seen"), []),
            (("watch", "late", 1, "stdout"), "## A two now"),
            (("read", 3, "entries", 10, "summary"), "wrong"),
            (("documents", 1), "unknown"),
            (("hermes",), "other"),
        ]:
            data = json.loads(host.DATA.read_bytes())
            parent = data
            for k in path[:-1]:
                parent = parent[k]
            parent[path[-1]] = change
            with self.subTest(path=path), self.assertRaises(ValueError):
                host.audit(data)
