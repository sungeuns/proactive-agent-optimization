"""Audit projections from the offline Google for WooCommerce ProductInput run."""

import json
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from optional.woo import feed_export as lab
from tools.sale_times import Invalid, approved, select


def wall(stamp, zone):
    return lab.utc(stamp).astimezone(ZoneInfo(zone)).isoformat()


def rerun(row, *, substitute=None):
    raw = row["projection"]
    return select(
        json.dumps(raw).encode(),
        "merchant",
        substitute or raw["offerId"],
        raw["feedLabel"],
        raw["contentLanguage"],
        at=row["at"],
    )


class Export(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(lab.REPORT.read_bytes())
        cls.stores = cls.report["stores"]

    def test_complete_plan_and_retained_fields(self):
        self.assertEqual(self.report["scope"], "offline_product_input_only")
        self.assertEqual(self.report["plugin"], "3.14.0")
        self.assertEqual(self.report["sha256"], lab.SHA256)
        self.assertEqual(set(self.stores), set(lab.ZONES))
        for zone, store in self.stores.items():
            cases = store["cases"]
            self.assertEqual(len(cases), 19)
            self.assertEqual(set(cases), set(lab.scenarios(zone)))
            for name, (sku, first, last, _sale) in lab.scenarios(zone).items():
                row = cases[name]
                self.assertEqual(
                    (row["sku"], row["start"], row["end"]), (sku, first, last)
                )
                self.assertEqual(row["created"], lab.CREATED)
                self.assertEqual(row["variation"], sku.startswith("OW-V-"))
                self.assertNotIn("raw", row)
                entry = row["projection"]
                self.assertEqual(
                    set(entry),
                    {"offerId", "feedLabel", "contentLanguage", "productAttributes"},
                )
                self.assertEqual(
                    (entry["feedLabel"], entry["contentLanguage"]), ("KR", "en")
                )
                self.assertRegex(entry["offerId"], r"^gla_[1-9]\d*$")
                self.assertTrue(
                    set(entry["productAttributes"])
                    <= {"itemGroupId", "link", "salePrice", "salePriceEffectiveDate"}
                )

    def test_future_timing_and_negative_controls(self):
        supported = {
            "announced",
            "rescheduled",
            "east_spring",
            "east_fall",
            "paris_spring",
            "paris_fall",
            "open_spring",
            "closed_spring",
            "open_fall",
            "closed_fall",
            "cross_store",
        }
        hits = skipped = variants = 0
        for zone, store in self.stores.items():
            for name, row in store["cases"].items():
                item = row["projection"]
                attrs = item["productAttributes"]
                span = attrs.get("salePriceEffectiveDate")
                if name in supported:
                    hits += 1
                    variants += int(row["variation"])
                    self.assertFalse(row["active"])
                    self.assertEqual(span["startTime"], wall(row["start"], zone))
                    if row["end"]:
                        self.assertEqual(span["endTime"], wall(row["end"], zone))
                    self.assertEqual(
                        attrs["salePrice"],
                        {"amountMicros": "700000000000", "currencyCode": "KRW"},
                    )
                    self.assertEqual(
                        row["hint"], {"sku": item["offerId"], "validFrom": row["start"]}
                    )
                    self.assertEqual(rerun(row), row["hint"])
                else:
                    skipped += 1
                    self.assertIsNone(row["hint"])
                    with self.assertRaises(Invalid):
                        rerun(row)
                if name in {"before", "removed", "expired"}:
                    self.assertEqual(set(attrs), {"link"})
                if name in {"no_dates", "already_started"}:
                    self.assertIsNone(span)
                    self.assertTrue(row["active"])
                    self.assertIn("salePrice", attrs)
                if name == "same_second":
                    self.assertEqual(span["startTime"], span["endTime"])
        self.assertEqual((hits, skipped, variants), (55, 40, 20))

    def test_identical_output_can_have_different_sources(self):
        durations = []
        for store in self.stores.values():
            cases = store["cases"]
            for a, b in (
                ("open_fall", "closed_fall"),
                ("open_spring", "closed_spring"),
                ("end_only", "from_creation"),
            ):
                left, right = cases[a], cases[b]
                self.assertEqual(left["sku"], right["sku"])
                self.assertNotEqual(
                    (left["start"], left["end"]), (right["start"], right["end"])
                )
                self.assertEqual(left["projection"], right["projection"])
                self.assertTrue(right["same_payload_as_previous_for_this_sku"])
                if a.startswith("open_"):
                    span = left["projection"]["productAttributes"][
                        "salePriceEffectiveDate"
                    ]
                    delta = datetime.fromisoformat(
                        span["endTime"]
                    ) - datetime.fromisoformat(span["startTime"])
                    durations.append(delta.total_seconds() / 3600)
        self.assertEqual(sorted(durations), [23] + [24] * 8 + [25])

    def test_identity_is_local_to_a_merchant(self):
        offers = set()
        for store in self.stores.values():
            rows = store["cases"]
            ids = {r["projection"]["offerId"] for r in rows.values()}
            self.assertEqual(len(ids), store["unique_offers"])
            self.assertEqual(len(ids), 13)
            variants = [r["projection"] for r in rows.values() if r["variation"]]
            self.assertEqual(len({v["offerId"] for v in variants}), 4)
            self.assertEqual(len({v["productAttributes"]["link"] for v in variants}), 1)
            self.assertEqual(
                len({v["productAttributes"]["itemGroupId"] for v in variants}), 1
            )
            first = rows["announced"]
            key = first["projection"]["offerId"]
            self.assertEqual(key, rows["rescheduled"]["projection"]["offerId"])
            self.assertEqual(key, rows["removed"]["projection"]["offerId"])
            self.assertNotEqual(first["hint"], rows["rescheduled"]["hint"])
            offers.add(key)
            with self.assertRaises(Invalid):
                rerun(first, substitute=first["sku"])
        self.assertEqual(offers, {"gla_11"})

    def test_same_feed_identity_different_merchants(self):
        rows = [store["cases"]["cross_store"] for store in self.stores.values()]
        self.assertEqual(len({row["sku"] for row in rows}), 5)
        self.assertEqual(len({row["start"] for row in rows}), 5)
        ids = set()
        hosts = set()
        for row in rows:
            raw = row["projection"]
            ids.add((raw["offerId"], raw["feedLabel"], raw["contentLanguage"]))
            link = raw["productAttributes"]["link"]
            self.assertRegex(link, r"^https://store-[1-5]\.example\.invalid/")
            hosts.add(link.split("/")[2])
        self.assertEqual(len(ids), 1)
        self.assertEqual(len(hosts), 5)

    def test_independent_binding_across_five_stores(self):
        for i in range(1, 6):
            expected = {
                "publishStart": True,
                "sku": f"OW-M{i}",
                "offerId": "gla_23",
                "feedLabel": "KR",
                "contentLanguage": "en",
                "savedStart": f"2032-01-02T01:02:2{i}Z",
                "link": f"https://store-{i}.example.invalid/?product=ow-m{i}",
            }
            for j, zone in enumerate(lab.ZONES, 1):
                row = self.stores[zone]["cases"]["cross_store"]
                raw = json.dumps(row["projection"]).encode()

                def check(binding, raw=raw):
                    return approved(
                        raw,
                        "merchant",
                        json.dumps(binding).encode(),
                        "2032-01-01T00:00:00Z",
                    )

                if i == j:
                    self.assertEqual(
                        check(expected),
                        {"sku": f"OW-M{i}", "validFrom": expected["savedStart"]},
                    )
                else:
                    # Also challenge each mismatch on its own, keeping the other field correct.
                    for change in (
                        {},
                        {"savedStart": row["start"]},
                        {"link": row["projection"]["productAttributes"]["link"]},
                    ):
                        with self.assertRaises(Invalid):
                            check(expected | change)
