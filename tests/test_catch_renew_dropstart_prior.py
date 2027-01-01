"""Independent fixtures for preannouncements, restoration and censoring."""

import itertools
import json
import unittest
from hashlib import sha256

from optional import catch_renew_dropstart_prior as replay


def entry(end=5, price=60, terms=b"none"):
    return replay.Offer(end, price, terms)


def key(start=1, code="a"):
    return ("store", "unit", code, start)


def frame(active=None, previews=None, online=True):
    active = active or {}
    products = [k[:2] for k in active]
    return replay.Frame(
        {"store"} if online else set(),
        active,
        previews or {},
        set(products),
        {p for p in products if products.count(p) > 1},
    )


class DropStartPrior(unittest.TestCase):
    def test_original_price_and_terms_mutations(self):
        old = frame(previews={key(): entry()})
        for revised, category in (
            (entry(), "exact"),
            (entry(price=50), "price"),
            (entry(end=4), "end"),
            (entry(terms=b"other"), "terms"),
            (entry(price=0), "unclear"),
        ):
            rows = {0: old, 1: frame({key(): revised}), 2: frame({key(): entry()})}
            tr = replay.trial(rows, 0, 2)
            got = tr["counts"]
            replay.check(got)
            self.assertEqual(got[category], 1)
            self.assertEqual(got["exactBack"], int(category == "exact"))
            self.assertEqual(
                got["priceMatchBack"], int(category in ("exact", "end", "terms"))
            )
            self.assertEqual(got["n"], int(category != "unclear"))

    def test_start_before_return_but_advance_vs_extra(self):
        slots = {
            key(): entry(),
            key(2, "b"): entry(end=3),
            key(3, "c"): entry(),
            key(0, "d"): entry(),
        }
        rows = {
            0: frame(previews=slots),
            1: frame({key(): entry()}),
            2: frame({key(): entry(), key(2, "b"): entry(3)}),
            3: frame({key(): entry(price=70), key(3, "c"): entry()}),
        }
        z = replay.trial(rows, 0, 3)["counts"]
        replay.check(z)
        self.assertEqual(z["n"], 2)
        self.assertEqual(z["overlap"], 1)
        self.assertEqual(z["backNewPrice"], 1)
        self.assertEqual(z["exact"], 2)
        self.assertEqual(z["exactExpired"], 1)
        self.assertEqual(z["exactBack"], 1)
        self.assertEqual(z["exactAlone"], 1)

    def test_unknown_vs_unconfirmed_schedule_and_no_future_peeking(self):
        old = frame(previews={key(): entry()})
        rows = {0: old, 2: frame({key(): entry()}), 3: frame(online=False)}
        z = replay.trial(rows, 0, 3)["counts"]
        self.assertEqual((z["n"], z["noDay"], z["backMissingShop"]), (1, 1, 1))
        self.assertEqual(z["onTime"], 0)
        for mid, reason in ((frame(), "absent"), (frame(online=False), "noShop")):
            rows[1] = mid
            second = replay.trial(rows, 0, 3)["counts"]
            self.assertEqual(second["pre"], 1)
            self.assertEqual(second[reason], 1)
            self.assertEqual(second["price"], 0)
        # The operator can only use the two endpoint reads.
        rows[1] = frame({key(): entry()})
        rows[0] = frame()
        second = replay.trial(rows, 0, 3)["counts"]
        self.assertEqual(second["pre"], 0)
        self.assertEqual(second["n"], 1)
        self.assertEqual(second["onTime"], 1)

    def test_partial_forecast_ranges_by_exhaustive_allocations(self):
        x = {"onTime": 10, "onTimeBack": 6, "back": 8, "onTimeExpired": 3}
        for pct, rate in ((0, 0), (20, 0), (50, 20), (100, 20), (100, 0), (100, 100)):
            estimate = replay.sensitivity(x, pct, rate)
            size = round(10 * pct * (100 - rate) / 10000)
            possibilities = [
                len(set(s) & set(range(4)))
                for s in itertools.combinations(range(10), size)
            ]
            self.assertEqual(estimate["additionalLow"], min(possibilities) * 10000)
            self.assertEqual(estimate["additionalHigh"], max(possibilities) * 10000)
            self.assertEqual(
                estimate["additional"], sum(possibilities) * 10000 // len(possibilities)
            )
            self.assertEqual(estimate["first"] + estimate["wrong"], pct * 1000)
            self.assertEqual(
                estimate["first"], estimate["advanced"] + estimate["additional"]
            )
            self.assertEqual(estimate["ever"], 80000 + estimate["additional"])
        with self.assertRaises(ValueError):
            replay.sensitivity(x, False, 1)

    def test_frozen_aggregate_and_corruption(self):
        raw = replay.OUT.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), replay.PIN)
        result = json.loads(raw)
        replay.verify(result)
        combined = replay.summary(result)
        self.assertEqual(sum(z["withPreview"] for z in combined.values()), 7)
        self.assertEqual(sum(z["counts"]["exactExpired"] for z in combined.values()), 0)
        city2 = combined["city_oct/2/complete"]
        for name, expected in (
            ("contract", (74, 68, 40, 54)),
            ("unitOnly", (114, 108, 0, 14)),
        ):
            z = city2[name]
            self.assertEqual(
                (z["first"], z["earlier"], z["mismatchMin"], z["mismatchMax"]), expected
            )
            self.assertEqual(z["additional"], 6)
        city = combined["city_oct/3/complete"]
        self.assertEqual(city["counts"]["exact"] - city["counts"]["exactBack"], 79)
        observed = city["allBranchesAtReturn"]["counts"]
        self.assertEqual(
            (
                observed["n"],
                observed["back"],
                observed["exact"] - observed["exactBack"],
            ),
            (207, 196, 5),
        )
        net = combined["netiv_dec/3/complete"]
        self.assertEqual(
            (net["counts"]["onTimeExpired"], net["counts"]["pre"]), (85, 0)
        )
        self.assertEqual(net["sensitivity10000"]["50/5"]["additional"], 403750)
        self.assertEqual(net["sensitivity10000"]["50/5"]["wrong"], 67000)
        self.assertEqual(
            sum(r["windows"] for r in combined.values()),
            sum(len(g["trials"]) for g in result["groups"].values()),
        )
        result["groups"]["city_oct"]["trials"][0]["counts"]["pre"] += 1
        with self.assertRaises(ValueError):
            replay.verify(result)
        with self.assertRaises(ValueError):
            replay.main(["unexpected"])
