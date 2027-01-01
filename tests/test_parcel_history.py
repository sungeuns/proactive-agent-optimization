import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zipfile import ZipFile

from optional import parcel_history as p

STAMP = "2018-03-01 10:00:00"


def order(key, status="delivered"):
    return {
        "order_id": key,
        "order_status": status,
        "order_purchase_timestamp": STAMP,
        "order_delivered_customer_date": "2018-03-03",
    }


def item(key, seq=1):
    return {
        "order_id": key,
        "order_item_id": str(seq),
        "product_id": "sample",
        "seller_id": "shop",
        "price": "79.99",
        "freight_value": "20.01",
    }


def payment(key, value, seq=1):
    return {"order_id": key, "payment_sequential": str(seq), "payment_value": value}


def sale(price=8000, fee=2000, day=0, seller="shop", product="sample"):
    return p.Sale(
        (seller, product),
        datetime.fromisoformat(STAMP) + timedelta(days=day),
        price,
        fee,
        price + fee,
    )


class FreightTests(unittest.TestCase):
    def test_split_payment_is_one_order_and_two_items_are_excluded(self):
        data, counts = p.join(
            [order("a"), order("b"), order("c", "canceled")],
            [item("a"), item("b"), item("b", 2), item("c")],
            [payment("a", "51.11"), payment("a", "48.89", 2)],
        )
        self.assertEqual(len(data), 1)
        self.assertEqual(
            (data[0].price, data[0].freight, data[0].payment), (7999, 2001, 10000)
        )
        self.assertEqual(counts["payment_equal"], 1)
        self.assertEqual(counts["multiple_or_no_items"], 1)
        self.assertEqual(counts["other_status"], 1)

    def test_missing_duplicate_and_unlinked_rows_are_rejected(self):
        for lines, paid in (
            ([item("a")], []),
            ([item("a")], [payment("a", "5"), payment("a", "15")]),
            ([item("a"), item("a")], []),
            ([item("b")], []),
        ):
            with self.assertRaises(ValueError):
                p.join([order("a")], lines, paid)
        for raw in ("", "3.003", "-1", "Infinity", "3e1"):
            with self.assertRaises(ValueError):
                p.money(raw)

    def test_exact_budget_and_payment_mismatch_are_distinct(self):
        rows, counts = p.join([order("a")], [item("a")], [payment("a", "100.01")])
        self.assertEqual(counts["payment_higher"], 1)
        result = p.budgets([*rows, sale(fee=2001), sale(price=10001)])["100"]
        self.assertEqual(
            result,
            {
                "price_only": 2,
                "including_freight": 1,
                "above_cap": 1,
                "payment_above_cap": 2,
            },
        )

    def test_same_day_ambiguity_requires_all_keys_and_counts_the_minority(self):
        result = p.same_day(
            [
                sale(),
                sale(),
                sale(fee=2100),
                sale(fee=2200),
                sale(fee=2300),
                sale(seller="second"),
                sale(product="other"),
                sale(day=1),
                sale(price=8001),
            ]
        )
        self.assertEqual(result["orders"], 5)
        self.assertEqual(result["repeated_groups"], 1)
        self.assertEqual(result["varied_freight"], 1)
        self.assertEqual(result["budgets_brl"]["100"]["minimum_errors"], 2)
        self.assertEqual(result["budgets_brl"]["150"]["mixed"], 0)

    def test_adjacent_comparisons_skip_both_sides_of_ties_and_keep_day_30(self):
        rows = [sale(day=d) for d in (0, 1, 1, 2, 32, 63)]
        result = p.compare(rows[::-1])
        self.assertEqual(result["sample"]["adjacent"], 5)
        self.assertEqual(result["sample"]["tied"], 3)
        self.assertEqual(result["sample"]["over_30d"], 1)
        self.assertEqual(result["sample"]["pairs"], 1)

    def test_prior_fee_can_be_both_optimistic_and_pessimistic(self):
        rows = [
            sale(price=10000, fee=0),
            sale(price=8900, fee=1500, day=1),
            sale(price=9000, fee=200, day=2),
        ]
        result = p.compare(rows)["cuts_pct"]["10"]
        self.assertEqual(result["price_over"], 1)
        self.assertEqual(result["prior_freight_over"], 1)
        self.assertEqual(result["prior_freight_miss"], 1)
        self.assertEqual(result["higher_price_within"], 1)
        self.assertEqual(result["sticker_drop"], 1)
        self.assertEqual(result["sticker_drop_over"], 1)

    def test_local_archive_requires_pinned_csv_hash(self):
        name = next(iter(p.SHA))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.zip"
            with ZipFile(path, "w") as archive:
                archive.writestr(name, "not a price file")
            with self.assertRaises(ValueError):
                list(p.rows(path, name))

    def test_aggregate_and_no_order_identifiers(self):
        raw = p.OUT.read_text()
        data = json.loads(raw)
        p.validate(data)
        self.assertNotRegex(raw, r'"(?:order_id|customer_id|seller_id|product_id)"')
        self.assertNotRegex(raw, r'"[a-f0-9]{32}"')
        self.assertEqual(data["selection"]["single"], 86843)
        self.assertEqual(data["budgets_brl"]["100"]["above_cap"], 9156)
        data["same_day"]["budgets_brl"]["100"]["minimum_errors"] = 1
        with self.assertRaises(ValueError):
            p.validate(data)
