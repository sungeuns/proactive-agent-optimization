"""Exercise the seller's worksheet inputs and agent shortlist independently."""

import json
import unittest
from pathlib import Path

from tools import zone_brief, zone_offer, zone_quote
from tools.woo_watch import Invalid

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    return json.loads((ROOT / f"results/{name}.json").read_bytes())


class ZoneTools(unittest.TestCase):
    def test_every_observed_cart_with_and_without_coupon(self):
        counts = {"required": 0, "optional": 0, "none": 0}
        for view in load("woo-zone-coupon")["observations"]:
            data = view["public"]
            for country, carts in view["carts"].items():
                for policy in counts:
                    a = zone_quote.plan(
                        data, country, policy, 0 if policy == "none" else 10000, 100000
                    )
                    self.assertFalse(a["may_notify"])
                    actual = {}
                    if policy != "required":
                        actual["none"] = carts["none"]["total"]
                    if policy != "none":
                        actual["coupon"] = carts["save10"]["total"]
                    self.assertEqual(a["estimated_krw"], actual)
                    total = min(actual.values())
                    first = min(actual, key=actual.get) if total <= 100000 else None
                    self.assertEqual(a["confirm_first"], first)
                    self.assertEqual(
                        a["fallback_if_unconfirmed"],
                        [k for k in actual if first and k != first],
                    )
                    counts[policy] += int(first is not None)
                if "one" in carts:
                    self.assertEqual(
                        zone_quote.plan(data, country, "optional", 1, 100000)[
                            "estimated_krw"
                        ]["coupon"],
                        carts["one"]["total"],
                    )
        self.assertEqual(counts, {"required": 22, "optional": 28, "none": 10})

    def test_stale_or_missing_description_is_rejected(self):
        observations = load("woo-zones")["observations"]
        samples = load("fetch-zones")["samples"]
        checked = 0
        for i, sample in enumerate(samples):
            for result in sample["results"].values():
                text = result["text"]
                if i < 480 and i % 4 == 2:
                    self.assertEqual(
                        zone_brief.checked(text), observations[i // 16]["public"]
                    )
                    checked += 1
                else:
                    with self.assertRaises(Invalid):
                        zone_brief.checked(text)
        self.assertEqual(checked, 240)
        self.assertNotEqual(
            zone_brief.extract(samples[483]["results"]["text"]["text"]),
            observations[6]["public"]["zones"],
        )

    def test_boundaries_and_invalid_data(self):
        data = load("woo-zones")["observations"][6]["public"]
        for field, value in [
            ("sku", "</script>"),
            ("price", True),
            ("stock", 0),
            ("zones", None),
            ("customer", "example"),
        ]:
            with self.assertRaises(Invalid):
                zone_offer.render(data | {field: value})
        plain = zone_offer.render(data, typed=False)
        full = zone_offer.render(data)
        for text in (
            plain,
            full + full,
            full.replace('"stock":true', '"stock":true,"stock":false'),
            full.replace("100000", "NaN"),
            full[:-25],
        ):
            with self.assertRaises(Invalid):
                zone_offer.read(text)
        with self.assertRaises(Invalid):
            zone_brief.add(plain, data | {"price": 99999})
        for args in (
            ("kr", "optional", 1, 2),
            ("KR", "optional", True, 100000),
            ("KR", "none", 1, 2),
            ("JP", "unrecognized", 20, 1),
            ("JP", "optional", 100000, 2),
        ):
            with self.assertRaises(Invalid):
                zone_quote.plan(data, *args)
        self.assertIsNone(
            zone_quote.plan(data | {"stock": False}, "KR", "optional", 1, 100000)[
                "confirm_first"
            ]
        )
        self.assertEqual(
            zone_quote.plan(data, "KR", "optional", 15000, 100000)["confirm_first"],
            "none",
        )

    def test_worked_examples(self):
        folder = ROOT / "examples/zones"
        rows = load("woo-zones")["observations"]
        for name, index in (("before", 7), ("after", 6)):
            self.assertEqual(
                json.loads((folder / f"{name}.json").read_bytes()),
                rows[index]["public"],
            )
        self.assertEqual(
            zone_brief.checked((folder / "matched.txt").read_text(encoding="utf8")),
            rows[6]["public"],
        )
        with self.assertRaises(Invalid):
            zone_brief.checked((folder / "conflict.txt").read_text(encoding="utf8"))
