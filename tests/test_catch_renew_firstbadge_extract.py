"""Offline regression tests. No network, profiles, agents or private inputs."""

import copy
import json
import unittest
from unittest.mock import patch

from optional import catch_renew_firstbadge_extract as subject
from optional import catch_renew_firstbadge_extract_live as lab


class FirstBadgeExtract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manual = subject.frozen(subject.FROZEN, subject.PIN)
        cls.auto = subject.frozen(subject.AUTO, subject.AUTO_PIN)
        cls.pages = {p["name"]: p for p in cls.manual["pages"]}
        cls.plugin = {p["name"]: p for p in cls.auto["pages"]}
        cls.report = subject.verify()

    def test_offline_replay(self):
        with patch.object(lab, "fixtures", side_effect=AssertionError):
            result = subject.verify()
        self.assertEqual(result["distinctHTML"], 61)
        totals = result["totals"]
        self.assertEqual(
            [totals[key] for key in ("fetch", "cut", "browser")], [408, 120, 68]
        )

    def test_match_sku_unit_window_and_order(self):
        again = lab.path_label("again")
        other = lab.path_label("again", "OW-D0")
        prices = (105000, 120000, 105000)
        self.assertEqual(subject.visible([other, again]), prices)
        self.assertEqual(subject.visible(["가방입니다." + again]), prices)
        self.assertEqual(
            subject.visible([lab.path_label("same")]), (105000, 104000, 105000)
        )
        self.assertNotEqual(
            subject.visible([again.replace("105,000", "119,000", 1)]), prices
        )
        for bad in (
            [other],
            [again[:30]],
            [again, again],
            [again, lab.path_label("same")],
            [again, "상품 OW-D ·"],
            [again + " → 10,000원"],
            ["할인 " + again],
            [again.replace("1~3", "2~4")],
            [again.replace("→", "←")],
            [again.replace("원", "엔")],
            [again.replace("120,000", "12,00")],
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(subject.visible(bad))

    def test_attribute_rejects_wrong_scope_and_invalid_numbers(self):
        (node,) = self.pages["native/body"]["dom"]["nodes"]
        raw, label = node
        obj = json.loads(raw)
        self.assertEqual(subject.attribute([node]), ((105000, 104000, 105000), label))
        self.assertIsNone(subject.attribute([node, node]))
        self.assertIsNone(subject.attribute([['{"sku":"OW-D",' + raw[1:], label]]))
        for edit in (
            {"sku": "OW-D0"},
            {"store": "other"},
            {"currency": "USD"},
            {"first": True},
            {"last": 4},
            {"prices": [105000, False, 105000]},
            {"prices": [105000, -1, 105000]},
            {"prices": [105000, 105000]},
            {"prices": [105000, "104000", 105000]},
            {"prices": [105000, 104000.0, 105000]},
            {"extra": True},
        ):
            with self.subTest(edit=edit):
                self.assertIsNone(subject.attribute([[json.dumps(obj | edit), label]]))

    def test_hidden_and_stale_are_different_failures(self):
        groups = self.report["groups"]
        for state in ("again", "same", "filtered"):
            short = groups["native/" + state]
            self.assertEqual(
                [short[key] for key in ("first", "cut", "visible", "attribute")],
                [0, 0, 1, 0],
            )
        self.assertEqual(groups["native/body"]["agreesAndCurrent"], 1)
        self.assertEqual(groups["native/stale"]["agrees"], 1)
        self.assertEqual(groups["native/stale"]["agreesAndCurrent"], 0)
        self.assertEqual(groups["native/plain"]["domToken105"], 1)
        self.assertEqual(groups["native/plain"]["visible"], 0)

    def test_lost_conflicts(self):
        groups = self.report["groups"]
        self.assertEqual(groups["extra/other"]["agrees"], 0)
        self.assertEqual(groups["extra/nearby"]["agrees"], 2)
        self.assertEqual(groups["extra/duplicate"]["firstMultiple"], 12)
        self.assertEqual(groups["extra/competing"]["recoveredWrong"], 12)
        self.assertEqual(groups["extra/mismatch"]["visibleWrong"], 2)
        for name in ("duplicate", "competing", "mismatch"):
            self.assertEqual(groups["extra/" + name]["agrees"], 0)

    def test_paired_plugin_pages(self):
        for state in lab.STATES:
            for case in ("body", "summary", "rolled"):
                page = self.plugin[state + "/" + case]
                window = (4, 8) if case == "rolled" else (1, 3)
                expected = (
                    subject.ROLLED
                    if case == "rolled"
                    else (105000, lab.PRICE[state], 105000)
                )
                for obs in page["fetch"]:
                    self.assertEqual(
                        subject.visible(obs["text"]["lines"], window), expected
                    )
                self.assertEqual(
                    subject.visible(page["dom"]["lines"], window), expected
                )
                nodes = page["dom"]["nodes"]
                self.assertIsNone(subject.attribute(nodes))
                self.assertEqual(
                    subject.attribute(nodes, subject.STORES[state], window)[0], expected
                )
        groups = self.report["plugin"]
        for name in ("body", "summary", "rolled"):
            self.assertEqual(groups[name]["agreesAndCurrent"], 2)
        for name in ("before", "override", "disabled"):
            self.assertEqual(groups[name]["recovered"] + groups[name]["agrees"], 0)

    def test_long_copy_and_ablations(self):
        plugin = self.report["plugin"]
        expectations = {
            "label": [12, 12, 2, 0],
            "attribute": [0, 0, 0, 2],
            "front": [12, 12, 2, 2],
            "tail": [4, 12, 2, 2],
        }
        for key, expected in expectations.items():
            self.assertEqual(
                [
                    plugin[key][k]
                    for k in ("first", "recovered", "visible", "attribute")
                ],
                expected,
            )
        for state in lab.STATES:
            for obs in self.plugin[state + "/tail"]["fetch"]:
                self.assertEqual(bool(obs["text"]["lines"]), obs["limit"] is None)
                self.assertEqual(len(obs["reads"]), int(obs["limit"] is not None))

    def test_malformed_measurements_rejected(self):
        with self.assertRaises(ValueError):
            subject.frozen(subject.AUTO, subject.PIN)
        for mutation in (
            {"gets": 2},
            {"limit": None},
            {"saved": None},
            {"reads": []},
            {"truncated": False},
        ):
            page = copy.deepcopy(self.plugin["same/tail"])
            page["fetch"][1].update(mutation)
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                subject.verify_page(page)
        with self.assertRaises(ValueError):
            subject.summarize(self.manual | {"pages": self.manual["pages"][:-1]})
        with self.assertRaises(ValueError):
            subject.summarize(self.manual | {"sources": {}})


if __name__ == "__main__":
    unittest.main()
