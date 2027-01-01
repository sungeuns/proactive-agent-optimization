"""Reconstruct the first paired two-zone study from its store, cart and pixel traces."""

import json
import unittest
from collections import Counter

from optional.woo import screen, zone_reader, zone_trial
from tools.zone_offer import START, block, sentence

ARMS = {
    "a": "price",
    "b": "page",
    "c": "region",
    "d": "region_typed",
    "e": "known",
    "f": "known_typed",
    "g": "always",
    "h": "estimate_typed",
}
CASES = ("stable", "reword", "english", "first_stale", "all_stale", "near_miss")
SECONDS = (0, 3, 6, 9, 12, 15)


def checkout(data):
    price = data["price"]
    rule = data["zones"]["KR"]
    subtotal = price - 10000
    basis = price if rule["before_coupon"] else subtotal
    shipping = rule["fee"] if basis < rule["minimum"] else 0
    return [subtotal + shipping, shipping, 10000]


def signals(data, style, order):
    """Independent input to each budget rule, calculated before seeing any cart."""
    terms = data["zones"]
    text = {c: sentence(c, terms[c], style) for c in order}
    price = data["price"]
    return {
        "a": [price, None],
        "b": [price, list(text.values())],
        "c": [price, text["KR"]],
        "d": [price, terms["KR"]],
        "e": [price, terms["KR"]],
        "f": [price, terms["KR"]],
        "g": [price, None],
        "h": [price, terms["KR"]],
    }


class PairedZones(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = json.loads(zone_trial.REPORT.read_bytes())
        cls.arms = data["arms"]
        cls.trials = data["trials"]

    def test_write_windows_and_independent_guest_checks(self):
        self.assertEqual(self.arms, ARMS)
        self.assertEqual([t["case"] for t in self.trials], list(CASES))
        for t in self.trials:
            base = t["origin"] * 1000
            self.assertEqual(t["orders"], 0)
            self.assertEqual(t["initial"][2:], [140000, 0, 10000])
            self.assertTrue(
                t["initial"][0]
                < t["initial"][1]
                <= t["enrolled"]
                <= t["ready"]
                <= t["selected"]
                < base
            )
            self.assertTrue(7700 <= t["begin"] - base <= 8100)
            self.assertEqual(t["end"], base + 14400)
            foreign, activate, revert = t["writes"]
            self.assertTrue(
                base + 1850
                <= foreign[0]
                < foreign[1]
                < t["begin"]
                <= activate[0]
                < activate[1]
                < t["end"]
                <= revert[0]
                < revert[1]
            )
            rows = t["rows"]
            self.assertLess(rows[0]["built"], foreign[0])
            self.assertLess(foreign[1], rows[1]["from"])
            self.assertLess(rows[2]["to"], activate[0])
            self.assertLess(activate[1], rows[3]["from"])
            self.assertLess(rows[4]["to"], t["end"])
            # The last read may start during rollback. Check its returned state.
            self.assertLess(revert[1], rows[5]["built"])
            self.assertLess(revert[1], rows[5]["oracle"][1])
            for i, (offset, row) in enumerate(zip(SECONDS, rows, strict=True)):
                due = base + offset * 1000
                self.assertTrue(
                    due <= row["from"] < row["built"] <= row["to"] < due + 3000
                )
                self.assertTrue(
                    row["from"] <= row["oracle"][0] < row["oracle"][1] <= row["to"]
                )
                fee = {"minimum": 100000, "fee": 15000}
                self.assertEqual(
                    row["data"],
                    {
                        "sku": "UTC",
                        "stock": True,
                        "price": 99999 if t["case"] == "near_miss" else 100000,
                        "zones": {
                            "KR": fee | {"before_coupon": i in (3, 4)},
                            "JP": fee | {"before_coupon": i >= 1},
                        },
                    },
                )
                self.assertEqual(row["oracle"][2:], checkout(row["data"]))
                stale = (t["case"] == "first_stale" and i == 3) or (
                    t["case"] == "all_stale" and i in (3, 4)
                )
                self.assertEqual(row["source"], 2 if stale else i)
                if stale:
                    self.assertEqual(checkout(rows[2]["data"])[0], 105000)
                    self.assertEqual(row["oracle"][2], 90000)

    def test_replay_observed_pages_and_derive_requests(self):
        self.assertEqual(zone_reader.LABELS, ARMS)
        counts = Counter()
        for t in self.trials:
            spent = Counter()
            saved = set()
            previous = {}
            for i, row in enumerate(t["rows"]):
                index = row["source"]
                source = t["rows"][index]["data"]
                style, order = zone_trial.layout(t["case"], SECONDS[index])
                alt = index >= 2 and t["case"] != "stable"
                lang = "en" if t["case"] == "english" else "ko"
                self.assertEqual(style, lang + ("_alt" if alt else ""))
                self.assertEqual(order, ("JP", "KR") if alt else ("KR", "JP"))
                pages = zone_trial.documents(source, style, order)
                for visible, embedded in (("c", "d"), ("e", "f")):
                    self.assertNotIn(START, pages[visible])
                    self.assertEqual(block(pages[embedded]), source)
                    self.assertEqual(
                        zone_reader.visible(pages[visible]),
                        zone_reader.visible(pages[embedded]),
                    )
                expected = set()
                for key, token in signals(source, style, order).items():
                    if key in saved:
                        continue
                    amount = (
                        checkout(source)[0] if key == "h" else source["price"] - 10000
                    )
                    due = amount <= 100000 and (
                        key == "g" or (spent[key] < 2 and previous.get(key) != token)
                    )
                    actual = zone_reader.decide(
                        pages[key],
                        ARMS[key].removesuffix("_typed"),
                        previous.get(key),
                        spent[key],
                    )
                    self.assertEqual(actual, token if due else None)
                    if due:
                        expected.add(key)
                        previous[key] = token
                        spent[key] += 1
                self.assertEqual(set(row["carts"]), expected)
                counts.update(expected)
                self.assertEqual("e" in expected, "f" in expected)
                self.assertEqual("d" in expected, "e" in expected)
                if i == 2:
                    self.assertEqual("c" in expected, t["case"] != "stable")
                eligible = row["oracle"][2] <= 100000
                expected_receipts = expected if eligible else set()
                self.assertEqual(set(row["receipts"]), expected_receipts)
                saved.update(expected_receipts)
            self.assertTrue(all(spent[k] <= 2 for k in ARMS if k != "g"))
        self.assertEqual([counts[k] for k in ARMS], [6, 12, 12, 11, 11, 11, 26, 4])

    def test_receipts_require_current_carts_before_dispatch(self):
        commits = Counter()
        for t in self.trials:
            base = t["origin"] * 1000
            sent = set()
            for row in t["rows"]:
                for key, quote in row["carts"].items():
                    self.assertNotIn(key, sent)
                    self.assertTrue(row["built"] <= quote[0] < quote[1] <= row["to"])
                    self.assertEqual(quote[2:], row["oracle"][2:])
                    self.assertLess(quote[1] // 1000, row["built"] // 1000 + 3)
                for key, receipt in row["receipts"].items():
                    quote = row["carts"][key]
                    self.assertEqual((receipt["sku"], receipt["total"]), ("UTC", 90000))
                    self.assertEqual(receipt["total"], quote[2])
                    requested = t["screens"][key]["requested_ms"] + base
                    self.assertTrue(
                        t["writes"][1][1]
                        <= quote[0]
                        < quote[1]
                        <= requested
                        <= row["to"]
                        < t["end"]
                    )
                    self.assertTrue(
                        quote[1] // 1000
                        <= receipt["received"]
                        <= requested // 1000
                        < row["built"] // 1000 + 3
                    )
                    sent.add(key)
                    commits[key] += 1
            self.assertEqual(
                sent,
                {k for k, s in t["screens"].items() if s["requested_ms"] is not None},
            )
        self.assertEqual([commits[k] for k in ARMS], [0, 0, 1, 4, 4, 4, 5, 4])

    def test_regrade_every_desktop_without_discarding_uncertainty(self):
        outcomes = Counter()
        confirmed = Counter()
        for t in self.trials:
            base = t["origin"] * 1000
            start = t["writes"][1][1] - base
            end = t["end"] - base
            eligible = any(r["oracle"][2] <= 100000 for r in t["rows"])
            self.assertEqual(eligible, t["case"] != "near_miss")
            self.assertEqual(set(t["screens"]), set(ARMS))
            for key, slot in t["screens"].items():
                samples = slot["samples"]
                self.assertLess(samples["ticks"][0], 0)
                self.assertGreater(samples["ticks"][-1], t["rows"][-1]["to"] - base)
                score = screen.inspect(samples, start=start, end=end, eligible=eligible)
                self.assertEqual(score, slot["score"])
                outcomes[score["outcome"], tuple(score["flags"])] += 1
                confirmed[key] += int(score["confirmed"])
                if slot["requested_ms"] is None:
                    self.assertFalse(score["brackets"])
                    self.assertIn(
                        score["outcome"], ("miss" if eligible else "quiet", "unknown")
                    )
                    continue
                (episode,) = score["brackets"]
                self.assertTrue(start <= slot["requested_ms"] <= episode["by"] < end)
                self.assertEqual(episode["state"], "exact")
                self.assertEqual(score["outcome"], "hit")
                self.assertEqual(
                    score["confirmed"], score["coverage"] and not score["flags"]
                )
                linger = t["case"] == "first_stale" and key in "defh"
                self.assertEqual(episode["last"] >= end, linger)
                self.assertEqual("visible_at_or_after_end" in score["flags"], linger)
        self.assertEqual(
            outcomes,
            {
                ("hit", ()): 15,
                ("hit", ("visible_at_or_after_end",)): 4,
                ("hit", ("unknown_pixels",)): 3,
                ("miss", ()): 16,
                ("quiet", ()): 7,
                ("unknown", ("unknown_pixels",)): 3,
            },
        )
        self.assertEqual([confirmed[k] for k in ARMS], [0, 0, 1, 2, 3, 3, 4, 2])
