"""Local arithmetic and parsing checks. The raw archive is optional."""

import json
import unittest
from decimal import Decimal
from unittest.mock import patch

from optional import catch_renew_external as study


def row(**changes):
    return {
        "store": 1,
        "productId": "001",
        "price": 350,
        "timestamp": 1000,
        "isAvailable": True,
        "inStoreAvailabilityInfo": {"status": "IN_STOCK"},
        "memberPriceInfo": None,
        "multiBuyPriceInfo": None,
        "promotionInfo": None,
        "wasPrice": None,
        **changes,
    }


class Australia(unittest.TestCase):
    def test_coles_single_unit_and_exact_cents(self):
        plain = {
            "store": 0,
            "id": 123,
            "size": "500g",
            "availability": True,
            "availabilityType": "InStoreAndOnline",
            "pricing": {
                "now": Decimal("5.99"),
                "was": 0,
                "unit": {"quantity": 1, "isWeighted": False},
                "onlineSpecial": False,
            },
            "restrictions": {
                "restrictedByOrganisation": False,
                "liquorAgeRestrictionFlag": False,
                "tobaccoAgeRestrictionFlag": False,
            },
        }
        self.assertEqual(study.classify_coles(plain), ("normal", -599))

        def price(**fields):
            return study.classify_coles(plain | {"pricing": plain["pricing"] | fields})

        self.assertEqual(price(promotionType="EVERYDAY"), ("low", -599))
        self.assertEqual(price(promotionType="SPECIAL", was=6), ("discount", 599))
        self.assertEqual(price(promotionType="SPECIAL", was=5), ("other", 0))
        for invalid in (Decimal("1.234"), True, None, 0):
            self.assertEqual(price(now=invalid), ("invalid", 0))
        for rule in (
            {"multiBuyPromotion": {}},
            {"onlineSpecial": True},
            {"memberPrice": 10},
            {"unit": {"quantity": 2, "isWeighted": False}},
            {"unit": {"quantity": 1, "isWeighted": True}},
        ):
            self.assertEqual(price(**rule), ("conditional", 0))
        fixture = json.loads(json.dumps(plain, default=float))
        prices, _, entry = study.parse_coles(
            map(
                json.dumps, [fixture, fixture | {"size": "1kg"}, fixture | {"store": 3}]
            ),
            "2024-05-15",
        )
        self.assertEqual(prices, {(123, "500g"): -599, (123, "1kg"): -599})
        self.assertEqual(entry["tail"], "other")

    def test_empty_snapshot_kept_and_no_cross_gap_reenrollment(self):
        meta, doc = study.read()
        holdout = meta["files"][28:]
        self.assertEqual(len(holdout), 22)
        self.assertEqual([r["day"] for r in holdout if r["rows"] == 0], ["2024-05-21"])
        self.assertEqual(holdout[3]["length"], 13)
        self.assertIn("T05%3A00%3A00", holdout[3]["url"])
        self.assertEqual(holdout[3]["tail"], "empty")
        sample = doc["groups"]["holdout"]["strict"]
        self.assertEqual(sample["periodic"]["stats"]["eligible"], 2577)
        base = sample["periodic"]["cases"]["14"]["methods"]
        self.assertEqual(
            [base[x]["hit"] for x in ("local", "union", "seller")], [0, 3550, 8770]
        )
        delayed = sample["signal"]["cases"]["14"]["delays"]
        self.assertEqual(
            [delayed[t]["hit"] for t in ("p0", "p4", "p7")], [30752, 1246, 0]
        )

    def test_initial_and_exploratory_samples_remain_frozen(self):
        _, doc = study.read()
        cohorts = doc["groups"]
        initial = cohorts["initial"]["strict"]["periodic"]
        self.assertEqual(initial["stats"]["eligible"], 0)
        other = cohorts["extension"]["strict"]
        result = other["periodic"]["cases"]["14"]["methods"]
        self.assertEqual(
            [result[m]["hit"] for m in ("local", "union", "seller")],
            [2502, 13841, 28274],
        )
        self.assertEqual(
            other["signal"]["cases"]["14"]["delays"]["p0"]["budget"], 11738
        )
        self.assertEqual(
            study.sha(study.encode({k: cohorts[k] for k in ("initial", "extension")})),
            study.FROZEN,
        )

    def test_discount_requires_explicit_special_and_higher_prior_price(self):
        base = row(promotionInfo={"type": "SPECIAL"}, wasPrice="Was $4.00")
        self.assertEqual(study.classify(base), "discount")
        self.assertEqual(study.classify(row()), "normal")
        self.assertEqual(
            study.classify(row(promotionInfo={"type": "LOW_PRICE"})), "low"
        )
        for value in (None, "Was $3.50", "Was $3.49", "Was $4.000", "4.00"):
            self.assertEqual(study.classify(dict(base, wasPrice=value)), "other")
        for patch_row, expected in (
            ({"isAvailable": False}, "unavailable"),
            ({"inStoreAvailabilityInfo": {"status": "OUT_OF_STOCK"}}, "unavailable"),
            ({"price": True}, "invalid"),
            ({"price": 0}, "invalid"),
            ({"multiBuyPriceInfo": {}}, "conditional"),
            ({"memberPriceInfo": {}}, "conditional"),
        ):
            self.assertEqual(study.classify(base | patch_row), expected)

    def test_interleaved_store_and_duplicate_keys(self):
        other = row(store=2)
        sample = [
            row(),
            other,
            row(productId="002", timestamp=1500),
            row(price=500),
            other,
        ]
        normal, low, audit = study.parse(map(json.dumps, sample), 1)
        self.assertEqual(normal, {"002": -350})
        self.assertEqual(low, {})
        self.assertEqual(audit["classes"]["duplicates"], 1)
        self.assertEqual((audit["start"], audit["end"], audit["rows"]), (1000, 1500, 3))
        for bad in ([], [row()], [other, row(), other], [row(), other, row()]):
            with self.assertRaises(ValueError):
                study.parse(map(json.dumps, bad), 1)

    def test_same_price_episode_budget_and_missing_observation(self):
        panels = [{"a": 350}, {"a": -400}, {"a": 350}, {"a": -400}]
        stamps = [1, 2, 3, 4]
        study_row = study.replay_series(panels, stamps)
        self.assertEqual(study_row["periodic"]["stats"]["same"], 1)
        signal = study_row["signal"]["cases"]["7"]
        self.assertEqual(signal["base"]["eligible"], 7)
        self.assertEqual(signal["delays"]["p0"]["hit"], 3)
        self.assertEqual(signal["delays"]["p0"]["budget"], 4)
        self.assertEqual(signal["delays"]["p1"]["hit"], 0)
        missing = study.replay_series([panels[0], {}, *panels[2:]], stamps)
        self.assertEqual(missing["periodic"]["stats"]["eligible"], 0)

    def test_verify_without_archives_or_network(self):
        with patch.object(study, "plate", side_effect=AssertionError):
            manifest, result = study.read()
        self.assertEqual(len(manifest["files"]), 50)
        self.assertEqual(len({f["sha256"] for f in manifest["files"]}), 50)
        self.assertNotIn("productId", json.dumps(result))
        self.assertNotIn("productId", json.dumps(manifest))
        for group in result["groups"].values():
            for variant in group.values():
                for step in (7, 14):
                    scenario = variant["signal"]["cases"][str(step)]
                    for v in scenario["delays"].values():
                        self.assertEqual(
                            v["hit"] - scenario["base"]["periodic_hit"],
                            v["gained"] - v["lost"],
                        )

    def test_mutations(self):
        meta, doc = study.read()
        meta["files"][0]["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            study.verify(meta, doc)
        meta, doc = study.read()
        score = doc["groups"]["extension"]["strict"]["signal"]["cases"]["14"]
        score["delays"]["p0"]["gained"] += 1
        with self.assertRaises(ValueError):
            study.verify(meta, doc)
