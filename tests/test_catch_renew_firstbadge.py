"""Read-only replay of minimised Woo guest output, including two real store transcripts."""

import copy
import unittest
from unittest.mock import patch

from optional import catch_renew_firstbadge as badge
from optional import catch_renew_firstbadge_capture as cap
from tools import offerwatch_renew_firstbadge as fmt


def read(doc, case, index=0):
    return next(s for s in doc["automatic"][index]["actions"] if s.get("name") == case)


class FirstBadgeReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = fmt.decode(cap.FROZEN.read_bytes())
        cls.report = badge.check()

    def test_frozen_source_pins_and_counts(self):
        with patch.object(cap, "capture", side_effect=AssertionError):
            report = badge.check()
        self.assertEqual(
            report["totals"],
            {
                "manualPages": 6,
                "automaticPages": 28,
                "automaticActions": 74,
                "publishedPageAndAPI": 16,
                "withheldPageAndAPI": 12,
                "distinctPermissions": 6,
                "readerCrossChecks": 18,
            },
        )
        for key in cap.INPUTS:
            self.assertEqual(
                self.doc["sources"][key], cap.digest((cap.ROOT / key).read_bytes())
            )
        with patch.object(badge, "PIN", "0" * 64), self.assertRaises(ValueError):
            badge.replay()

    def test_frozen_data_contains_only_public_fragments(self):
        text = cap.FROZEN.read_text().lower()
        for forbidden in (
            "<html",
            "<script",
            "<form",
            "<input",
            "nonce",
            "quantity_",
            "/home/",
            "http://",
            "https://",
            "password",
            "cookie",
        ):
            self.assertNotIn(forbidden, text)
        self.assertNotIn("110000", text)
        self.assertNotIn("110,000", text)

    def test_transcript_minimisation(self):
        raw = '<bdi>105,000</bdi><input value="never publish"><script>const value="never publish"</script>'
        source = cap.TEMPLATE | {
            "html": raw,
            "bytes": len(raw.encode()),
            "price": 105000,
        }
        api = {
            "price": 105000,
            "currency": "KRW",
            "stock": True,
            "extension": [],
            "short": "never publish",
            "description": "",
        }
        sample = cap.snapshot(source, api)
        self.assertNotIn("never publish", cap.encode(sample))
        self.assertEqual(sample["page"]["sha256"], cap.digest(raw.encode()))
        with self.assertRaises(ValueError):
            cap.snapshot(source | {"bytes": 0}, api)
        with self.assertRaises(ValueError):
            cap.event(
                {
                    "action": "form",
                    "params": {},
                    "result": {
                        "nonce": "never publish",
                        "label": True,
                        "checked": False,
                    },
                }
            )

    def test_refuse_non_fixture_markup(self):
        row = fmt.record("demo", "OW-D", 1, [105000, 120000, 105000])
        p = fmt.badge(row)
        self.assertTrue(cap.view(p, 105000)["matchesCurrent"])
        self.assertFalse(cap.view(p, 135000)["matchesCurrent"])
        for bad in (
            p + p,
            p.replace("<p ", "<p id='unexpected' "),
            p.replace("120,000원", "114,000원"),
            p.replace("demo", "site-without-permission"),
            p.replace("OW-D", "OW-Z"),
        ):
            with self.subTest(fragment=bad), self.assertRaises(ValueError):
                cap.view(bad, 105000)

    def test_store_api_and_page_diverge_at_excerpt(self):
        rows = self.report["manual"]
        for name in ("again", "same", "filtered"):
            row = rows[name]
            self.assertTrue(
                row["storedAttribute"] and row["apiAttribute"] and row["pageLabel"]
            )
            self.assertFalse(row["pageAttribute"])
            self.assertEqual(row["pageDecision"], "hold")
        self.assertEqual(rows["again"]["apiDecision"], "check")
        self.assertEqual(rows["same"]["apiDecision"], "quiet")
        self.assertEqual(rows["filtered"]["apiDecision"], "quiet")
        self.assertEqual(rows["body"]["pageDecision"], "quiet")
        self.assertEqual(
            [rows["stale"][k] for k in ("price", "pageDecision", "apiDecision")],
            [135000, "hold", "hold"],
        )

    def test_order_rolling_scope_and_no_repeat(self):
        for index, (state, decision) in enumerate(
            (("again", "check"), ("same", "quiet"))
        ):
            rows = self.report["automatic"][index]["reads"]
            self.assertEqual(rows[state]["decision"], decision)
            self.assertEqual(rows["summary"], rows[state])
            self.assertEqual(rows["repeat"], rows[state])
            self.assertEqual(rows["rolled"], rows["restored"])
            self.assertEqual(
                rows["rolled"]["prices"], [106000, 103000, 109000, 119000, 105000]
            )
            self.assertEqual(
                [rows["rolled"][k] for k in ("first", "last", "decision", "witnessed")],
                [4, 8, "unknown", "check"],
            )
            for name in (
                "before",
                "override",
                "unavailable",
                "disabled",
                "public_again",
                "after_reset",
            ):
                self.assertFalse(rows[name]["published"])
                self.assertEqual(rows[name]["decision"], "hold")
            for name in ("reenabled", "before_reset"):
                self.assertTrue(rows[name]["published"])
                self.assertEqual(rows[name]["decision"], "hold")

    def test_reject_reused_permission_even_on_matching_html(self):
        doc = copy.deepcopy(self.doc)
        target = read(doc, "reenabled")
        existing = read(doc, "first")
        target["api"] = existing["api"]
        target["page"] = existing["page"]
        with self.assertRaises(ValueError):
            badge.verify(doc)

    def test_reject_bad_guest_or_action_order(self):
        for pos in (3, 4):
            doc = copy.deepcopy(self.doc)
            doc["automatic"][0]["actions"][pos]["saved"] = True
            with self.assertRaises(ValueError):
                badge.verify(doc)
        doc = copy.deepcopy(self.doc)
        doc["automatic"].reverse()
        with self.assertRaises(ValueError):
            badge.verify(doc)
        for i in (0, 20, 36):
            doc = copy.deepcopy(self.doc)
            doc["automatic"][1]["actions"].pop(i)
            with self.assertRaises(ValueError):
                badge.verify(doc)

    def test_reject_stale_verdict_and_different_reader_snapshot(self):
        for key, value in (
            ("matchesCurrent", True),
            ("sha256", "0" * 64),
            ("displayPrice", 105000),
        ):
            doc = copy.deepcopy(self.doc)
            doc["manual"]["steps"][-1]["page"][key] = value
            with self.assertRaises(ValueError):
                badge.verify(doc)
        doc = copy.deepcopy(self.doc)
        read(doc, "summary", 1)["page"]["sha256"] = read(doc, "same", 1)["page"][
            "sha256"
        ]
        with self.assertRaises(ValueError):
            badge.verify(doc)

    def test_reject_structured_conflicts(self):
        for key, value in (
            ("prices", [105000, 104000, 105000]),
            ("first", True),
            ("currency", "USD"),
            ("sku", "OW-D0"),
        ):
            doc = copy.deepcopy(self.doc)
            read(doc, "again")["api"]["extension"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                badge.verify(doc)


if __name__ == "__main__":
    unittest.main()
