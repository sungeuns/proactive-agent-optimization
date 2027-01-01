"""Verify UTC folds, identity and public controls from the five recorded stores."""

import json
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from optional.woo.start_fields import (
    OUT,
    contains_start,
    csv_projection,
    seller,
    summarize,
)


class StartFields(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = json.loads(OUT.read_bytes())
        cls.panel = cls.source["panel"]

    def test_scope(self):
        self.assertEqual(self.source["woocommerce"], "11.4.1")
        self.assertEqual(self.source["wordpress"], "7.2")
        self.assertEqual(
            set(self.panel),
            {"UTC", "Asia/Seoul", "America/New_York", "Europe/Paris", "Asia/Kolkata"},
        )
        summary = summarize(self.panel)
        self.assertEqual(summary, self.source["summary"])
        self.assertEqual(
            summary,
            {
                "future_observations": 20,
                "guest_future_starts": {"html": 0, "ld": 0, "store": 0},
                "active_jsonld_start": 10,
                "moved_same_body": {"html": 10, "ld": 10, "store": 10},
                "removed_same_body": {"html": 10, "ld": 10, "store": 10},
                "csv_as_is_matches": 7,
                "csv_padded_matches": 16,
                "csv_collision_pairs": 2,
                "wc_v3_gmt_matches": 20,
                "guest_quotes": 40,
                "denied_private": 40,
            },
        )
        incomplete = deepcopy(self.panel)
        del incomplete["UTC"]["moved"]
        with self.assertRaises(ValueError):
            summarize(incomplete)

    def test_public_comparison(self):
        for steps in self.panel.values():
            for stage, batch in steps.items():
                active = stage == "active"
                self.assertEqual(batch["rss_products"], 2)
                self.assertEqual(
                    batch["rss_expected_starts"], None if stage == "removed" else 0
                )
                self.assertEqual(set(batch["items"]), {"UTC", "BED-QUEEN"})
                for sku, panel in batch["items"].items():
                    guest = panel["guest"]
                    price = (150000, 100000) if sku == "UTC" else (120000, 90000)
                    self.assertEqual(guest["current"], price[active])
                    self.assertEqual(guest["store_sale_price"], price[active])
                    self.assertEqual(
                        guest["guest_cart"],
                        price[active] + (15000 if sku == "BED-QUEEN" and active else 0),
                    )
                    self.assertIs(guest["store_on_sale"], active)
                    self.assertTrue(guest["jsonld_price_valid_until_day_only"])
                    self.assertEqual(guest["guest_wc_v3_status"], 401)
                    if not active:
                        self.assertEqual(guest["jsonld_offer_bounds"], [None, None])
                        self.assertEqual(
                            guest["expected_start_found"],
                            None if stage == "removed" else [],
                        )
                    else:
                        self.assertEqual(guest["expected_start_found"], ["ld"])
                        self.assertEqual(
                            [
                                datetime.fromisoformat(t)
                                .astimezone(timezone.utc)
                                .strftime("%Y-%m-%dT%H:%M:%SZ")
                                for t in guest["jsonld_offer_bounds"]
                            ],
                            panel["seller"]["saved_utc"],
                        )
                    if stage in {"moved", "removed"}:
                        self.assertEqual(
                            guest["unchanged_since_planned"], ["html", "ld", "store"]
                        )

    def test_seller_fields_independent(self):
        for location, steps in self.panel.items():
            zone = ZoneInfo(location)
            for sku in ("UTC", "BED-QUEEN"):
                for stage in ("planned", "moved", "removed", "active"):
                    row = steps[stage]["items"][sku]["seller"]
                    data = {
                        "stored": row["saved_utc"],
                        "gmt": row["rest_gmt"],
                        "local": row["rest_local"],
                    }
                    self.assertEqual(
                        seller(data, row["native_csv"], row["saved_utc"], zone), row
                    )
                    if stage == "removed":
                        self.assertEqual(row["native_csv"], ["", ""])
                        self.assertEqual(row["saved_utc"], [None, None])
                    if stage not in {"planned", "moved"}:
                        continue
                    when = (
                        "2032-11-07T05:07:13+00:00"
                        if sku == "UTC"
                        else "2032-10-31T00:07:13+00:00"
                    )
                    first = datetime.fromisoformat(when) + timedelta(
                        hours=stage == "moved"
                    )
                    end = first + timedelta(seconds=1234)
                    for pos, instant in enumerate((first, end)):
                        self.assertEqual(
                            instant.strftime("%Y-%m-%dT%H:%M:%SZ"),
                            row["saved_utc"][pos],
                        )
                        local = instant.astimezone(zone)
                        self.assertEqual(
                            local.strftime("%Y-%m-%dT%H:%M:%S"), row["rest_local"][pos]
                        )
                    collision = (location, sku) in (
                        ("America/New_York", "UTC"),
                        ("Europe/Paris", "BED-QUEEN"),
                    )
                    self.assertEqual(
                        row["padded"], None if collision else row["saved_utc"]
                    )
                    if stage == "moved":
                        old = steps["planned"]["items"][sku]["seller"]
                        self.assertEqual(
                            row["native_csv"] == old["native_csv"], collision
                        )
                        self.assertNotEqual(old["rest_gmt"], row["rest_gmt"])
                        if collision:
                            # Same local representation cannot substitute for GMT.
                            with self.assertRaises(ValueError):
                                seller(
                                    dict(data, gmt=old["rest_gmt"]),
                                    row["native_csv"],
                                    row["saved_utc"],
                                    zone,
                                )

    def test_csv_scope_and_date_detector(self):
        head = "SKU,Date sale price starts,Date sale price ends\n"
        rows = "UTC,,\nBED,,\nBED-QUEEN,,\nBED-KING,,\nBED-SINGLE,,\n"
        self.assertEqual(len(csv_projection("\ufeff" + head + rows)), 5)
        for invalid in (
            rows.replace("BED-QUEEN", "BED"),
            rows.replace("BED,,", "BED,wrong,"),
            rows + "UTC,,\n",
        ):
            with self.assertRaises(ValueError):
                csv_projection(head + invalid)
        zone = ZoneInfo("America/New_York")
        start = "2032-11-07T05:07:13Z"
        for token in (
            start,
            "2032-11-07 1:07:13",
            "2032-11-07T01:07:13-04:00",
            int(datetime.fromisoformat("2032-11-07T05:07:13+00:00").timestamp()),
        ):
            self.assertTrue(contains_start({"date": token}, start, zone))
        self.assertFalse(contains_start({"priceValidUntil": "2032-11-07"}, start, zone))
