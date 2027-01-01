"""Offline checks and an explicit isolated WooCommerce smoke test."""

import time
import unittest
from unittest.mock import Mock, call

from optional import zone_sparse_store as store
from tools.sale_times import Invalid, require


def expected(indices):
    items = [[f"X{i:02d}", str(9700 + i), i in indices] for i in range(100)]
    return {"items": items, "default": 301, "normal": 301, "special": 0}


class SparseStore(unittest.TestCase):
    def test_read_after_change_matches_saved_class_and_price(self):
        for indices in ([], [37], [99, 0], list(range(100))):
            saved = expected(indices)
            ask = Mock(side_effect=[{"saved": len(indices)}, saved])
            self.assertEqual(store.configure(ask, indices), saved)
            self.assertEqual(
                ask.call_args_list,
                [call("sparse_set", indices=indices), call("sparse_view")],
            )
            rows = [r[:2] for r in saved["items"]]
            ask = Mock(return_value=rows)
            self.assertEqual(store.public(ask), rows)
            ask.assert_called_once_with("sparse_public")
        ask = Mock(side_effect=[{"saved": 1}, expected([36])])
        with self.assertRaises(Invalid):
            store.configure(ask, [37])

    def test_invalid_class_edits_never_reach_the_fixture(self):
        ask = Mock()
        for indices in (
            None,
            (0,),
            "37",
            [True],
            ["37"],
            [0, 0],
            [-1],
            [100],
            list(range(101)),
        ):
            with self.subTest(indices=indices), self.assertRaises(Invalid):
                store.configure(ask, indices)
        ask.assert_not_called()

    def test_no_partial_catalog_or_ambiguous_fees(self):
        saved = expected([37])
        rows = saved["items"]
        for changes in (
            {"items": rows[:-1]},
            {"items": rows[::-1]},
            {"items": [["X00", "9700", 0], *rows[1:]]},
            {"items": [["X00", "9701", False], *rows[1:]]},
            {"special": False},
            {"default": 0},
            {"normal": 300},
            {"other": 99},
        ):
            with self.assertRaises(Invalid):
                store.snapshot(Mock(return_value=saved | changes))
        with self.assertRaises(Invalid):
            store.public(Mock(return_value=rows))

    def test_quote_keeps_input_order_and_scope(self):
        for postcode, fee in (("63122", 0), ("04524", 301)):
            rows = [
                ["X99", "9799", "10100", "301"],
                ["X37", "9737", str(9737 + fee), str(fee)],
                ["X00", "9700", "10001", "301"],
            ]
            ask = Mock(return_value=rows)
            self.assertEqual(store.quote(ask, ("X99", "X37", "X00"), postcode), rows)
            ask.assert_called_once_with(
                "sparse_quote", skus=["X99", "X37", "X00"], postcode=postcode
            )
        ask = Mock()
        for items in ([], ["X00", "X00"], ["X0"], ["X100"], ["A0"], [37], "X37"):
            with self.assertRaises(Invalid):
                store.quote(ask, items, "63122")
        for pc in ("4524", 63122, "631-22", "63120"):
            with self.assertRaises(Invalid):
                store.quote(ask, ["X37"], pc)
        ask.assert_not_called()

    def test_wrong_cart_identity_totals_or_local_fee_rejected(self):
        for row in (
            ["X36", "9737", "10038", "301"],
            ["X37", "9738", "10039", "301"],
            ["X37", "9737", "10039", "301"],
            ["X37", "9737", "10037", "300"],
            ["X37", "9737", "9737", "0"],
        ):
            with self.subTest(row=row), self.assertRaises(Invalid):
                store.quote(Mock(return_value=[row]), ["X37"], "04524")


def exercise():
    with store.store() as ask:
        print(ask("versions"), flush=True)
        before = store.public(ask)
        require(store.snapshot(ask) == expected([37]))
        for free in ([37], [], [99, 0], list(range(100)), [37]):
            start = time.monotonic()
            require(store.configure(ask, free) == expected(free))
            require(store.public(ask) == before)
            print("Configured", len(free), time.monotonic() - start, flush=True)
            for postcode in ("63122", "04524"):
                start = time.monotonic()
                indices = list(range(99, -1, -1)) if free == [37] else [99, 37, 0]
                skus = [f"X{i:02d}" for i in indices]
                actual = store.quote(ask, skus, postcode)
                rows = []
                for i, sku in zip(indices, skus, strict=True):
                    fee = 0 if postcode == "63122" and i in free else 301
                    rows.append([sku, str(9700 + i), str(9700 + i + fee), str(fee)])
                require(actual == rows)
                print(
                    "Quoted", postcode, len(rows), time.monotonic() - start, flush=True
                )
        require(ask("orders") == {"count": 0})
    print("Verified both rates for 100 SKUs, public prices unchanged, zero orders.")


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["--live"]:
        exercise()
    else:
        unittest.main()
