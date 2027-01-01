"""Verify actual WooCommerce and framebuffer traces with no running services."""

import json
import unittest

from optional import beacon_check as first
from optional import beacon_frozen_check as last
from optional import beacon_review_check as follow


class BeaconLive(unittest.TestCase):
    def test_three_separate_runs(self):
        for module, n, eligible in ((first, 16, 5), (follow, 16, 5), (last, 8, 1)):
            results = module.report()
            self.assertEqual(results, json.loads(module.RESULT.read_text()))
            self.assertEqual(len(results["cases"]), n)
            self.assertEqual(results["eligible"], eligible)
            for row in results["cases"].values():
                self.assertEqual(len(row["methods"]), 5)
                for obs in row["methods"].values():
                    self.assertLessEqual(obs["gap_ms"], 100)
                    self.assertEqual(
                        obs["hit"], row["valid"] and obs["valid_ms"] >= 3000
                    )
                    self.assertFalse(obs["hit"] and obs["stale_seen"])

    def test_shared_information(self):
        for r in first.report()["cases"].values():
            x = r["methods"]
            for k in ("hit", "shown", "http", "stale_seen", "reason"):
                self.assertEqual(x["text"][k], x["both"][k])
        r = first.report()["cases"]["fee"]["methods"]
        self.assertTrue(r["html"]["stale_seen"])
        self.assertTrue(r["product"]["stale_seen"])
        self.assertFalse(r["both"]["shown"])

    def test_unchanged_terms_and_usage(self):
        data = follow.report()
        for k in ("same", "back", "lost", "unavailable"):
            x = data["cases"][k]["methods"]
            self.assertFalse(x["both"]["hit"])
            self.assertTrue(x["combined"]["hit"])
        for name, row in data["cases"].items():
            for key, m in row["methods"].items():
                self.assertLessEqual(m["probes"], 8)
                self.assertEqual(
                    m["http"],
                    m["probes"] + len(follow.record(name)["lanes"][key]["polls"]),
                )
        self.assertEqual(data["totals"]["combined"]["hit"], 5)
        self.assertEqual(data["totals"]["push"]["hit"], 5)

    def test_changes_cannot_disappear(self):
        for fn in (
            lambda r: r["after"].update(shipping=0),
            lambda r: r["truth"].update(total=100000),
            lambda r: r["cart"]["proof"].update(sku="other"),
            lambda r: r["lanes"]["both"]["polls"].pop(),
            lambda r: r["lanes"]["text"]["polls"][1].__setitem__(3, 503),
            lambda r: r["lanes"]["push"]["frames"]["states"][1].__setitem__(1, "wrong"),
            lambda r: r["lanes"]["html"]["frames"]["ticks"].__setitem__(2, 2000),
            lambda r: r["lanes"]["html"].update(reason="revision"),
            lambda r: r.update(controller="0" * 64),
        ):
            data = first.record("fee")
            fn(data)
            with self.assertRaises(ValueError):
                first.verify("fee", data)

    def test_probe_errors(self):
        for fn in (
            lambda r: r["lanes"]["select"]["probes"].clear(),
            lambda r: r["lanes"]["direct"]["probes"][0][5].update(stock=1),
            lambda r: r["lanes"]["combined"]["probes"][0][5].update(shipping=2500),
            lambda r: r["lanes"]["select"]["probes"][0].__setitem__(4, 0),
            lambda r: r["lanes"]["push"].update(probes=[]),
            lambda r: r.update(review="0" * 64),
        ):
            data = follow.record("fee")
            fn(data)
            with self.assertRaises(ValueError):
                follow.verify("fee", data)

    def test_stale_feed_even_with_http_200(self):
        for name in ("rise", "reset", "fee", "stock"):
            r = last.record(name)
            result = follow.verify(name, r, frozen=True)["methods"]
            self.assertTrue(result["select"]["stale_seen"])
            self.assertEqual(result["select"]["probes"], 0)
            self.assertFalse(result["combined"]["shown"])
            self.assertEqual(result["combined"]["probes"], 1)
            r["frozen"] = r["after"]
            with self.assertRaises(ValueError):
                follow.verify(name, r, frozen=True)
