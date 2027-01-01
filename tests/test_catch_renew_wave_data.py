"""Synthetic ground truth for the purchase-density upper bounds."""

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from itertools import combinations_with_replacement
from unittest.mock import patch

from optional import catch_renew_wave_data as wave


def event(second=0, buyer="A", *, block=14, **changes):
    day = wave.ANCHOR + block * 28
    row = wave.source.Order(
        "shop", "product", 5000, "AZ", "12345", buyer, day - 2, day, 1000
    )
    return wave.Event(second, row._replace(**changes))


def minimum(times, delta):
    """Try every possible endpoint for the earliest group."""
    if not times:
        return 0
    return 1 + min(
        minimum(times[i + 1 :], delta)
        for i, t in enumerate(times)
        if t - times[0] <= delta
    )


class PublicWaves(unittest.TestCase):
    def test_second_precision_including_midnight(self):
        customers = [("C", "U", "2", "", "AZ")]
        items = [(str(i), "1", "product", "shop", "", "11.99", "0") for i in range(5)]
        times = [
            "2018-08-22 00:00:00",
            "2018-08-21 23:59:59",
            "2018-08-22 00:00:02",
            "invalid",
            "",
        ]
        orders = [
            (str(i), "C", "delivered", t, "", "", "2018-08-25 00:00:00", "")
            for i, t in enumerate(times)
        ]
        timeline, stats = wave.events(orders, customers, items)
        self.assertEqual(stats["invalid"], 2)
        self.assertEqual([e.second - timeline[0].second for e in timeline], [0, 1, 3])
        self.assertEqual(timeline[0].row.prefix, "00002")
        self.assertEqual([len(g) for g in wave.batches(timeline, 1)], [2, 1])
        self.assertEqual(wave.peak(timeline, None), 1)

    def test_filter(self):
        t = "2018-08-21 00:00:00"
        orders = [
            (str(i), "C", "canceled" if i == 0 else "delivered", t, "", "", t, "")
            for i in range(5)
        ]
        items = [
            (str(i), "1", "product", "shop", "", "1.50", "0") for i in (0, 1, 1, 2, 4)
        ]
        items[-1] = ("4", "2", "product", "shop", "", "1.50", "0")
        timeline, stats = wave.events(orders, [("C", "U", "2", "", "AZ")], items)
        self.assertEqual(
            stats, {"notDelivered": 1, "notSingle": 3, "invalid": 0, "used": 1}
        )
        self.assertEqual(len(timeline), 1)

    def test_all_partitions_and_rolling_peaks(self):
        for times in combinations_with_replacement(range(5), 5):
            bucket = [event(t, str(i % 3)) for i, t in enumerate(times)]
            for delta in range(5):
                self.assertEqual(
                    len(list(wave.batches(bucket, delta))), minimum(times, delta)
                )
                best = max(
                    len({e.row.buyer for e in bucket if low <= e.second <= low + delta})
                    for low in times
                )
                self.assertEqual(wave.peak(bucket, delta), best)

    def test_peak_need_not_coincide_with_anchored_group(self):
        bucket = [event(0), event(2, "B"), event(3, "C"), event(4, "D")]
        self.assertEqual([len(g) for g in wave.batches(bucket, 2)], [2, 2])
        self.assertEqual(wave.peak(bucket, 2), 3)

    def test_price_and_fee_can_cancel(self):
        bucket = [event(), event(1, "B", price=5200, cost=800)]
        result = wave.coarse([bucket], 1)
        self.assertEqual(result["totalConflict"], 0)
        self.assertEqual(result["priceConflict"], 1)
        self.assertEqual(result["feeConflict"], 1)
        self.assertEqual(result["feeOnly"], 0)
        self.assertEqual(len(wave.groups(bucket, "state", 2)), 2)

    def test_same_person_does_not_create_a_second_subscriber(self):
        bucket = [event(), event(1, cost=1234)]
        self.assertEqual(wave.coarse([bucket], 1)["multiBuyer"], 0)
        self.assertEqual(wave.synchronized([bucket], 28)["watches"], 1)
        bucket.append(event(1, "B", prefix="88888"))
        self.assertEqual(wave.coarse([bucket], 1)["feeOnly"], 1)
        self.assertEqual(len(wave.groups(bucket, "state", 1)), 1)
        self.assertEqual(len(wave.groups(bucket, "prefix", 1)), 2)

    def test_seller_and_product_isolation(self):
        rows = [event(), event(seller="x"), event(product="alt"), event(state="XY")]
        self.assertEqual(len(wave.groups(rows, "national", 0)), 3)
        self.assertEqual(len(wave.groups(rows, "state", 0)), 4)

    def test_previous_block_including_empty_selected_products(self):
        old = [event(buyer=str(i), block=13) for i in range(10)]
        now = [event(buyer=str(i), block=14) for i in range(11)]
        future = [event(buyer=str(i), block=26) for i in range(100)]
        stats = wave.targeting([old + now + future, old, now])
        row = stats["early"]["byPrevious"]["10"]
        self.assertEqual(
            row,
            {
                "selected": 4,
                "active": 1,
                "watches": 11,
                "denseSignals": 1,
                "denseWatches": 11,
            },
        )
        self.assertEqual(stats["late"]["watches"], 100)
        self.assertEqual(stats["late"]["byPrevious"]["50"]["active"], 0)

    def test_offline_and_pinned_replay(self):
        with (
            patch.object(sys, "argv", ["check"]),
            patch.object(wave, "replay", side_effect=AssertionError),
            redirect_stdout(io.StringIO()),
        ):
            wave.main()
        doc = json.loads(wave.OUT.read_bytes())
        a = doc["panels"]["state"]["arrival"]["60"]
        self.assertEqual(
            [a[k] for k in ("multiBuyer", "feeOnly", "byBoth", "byBothAndBuyer")],
            [9, 4, 86788, 86793],
        )
        a["byBoth"] = 90000
        with self.assertRaises(ValueError):
            wave.audit(doc)
