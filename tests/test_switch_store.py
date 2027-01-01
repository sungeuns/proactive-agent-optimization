"""Offline tests plus an explicit disposable WP-CLI smoke test."""

import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import Mock, patch

from optional import switch_store as shop
from tools.sale_times import Invalid, require


def expected(indices, normal=301, special=0):
    return {
        "items": [
            [f"X{i:02d}", str(9700 + i), "11000", i in indices] for i in range(100)
        ],
        "zones": {"default": [301, 301, 20000], "63122": [normal, special, 20000]},
    }


class SwitchStore(unittest.TestCase):
    def test_whole_second_sale_and_scheduler_reply(self):
        for fn, role, price in (
            (shop.schedule, "switch_schedule", 9738),
            (shop.finish, "switch_finish", 11000),
        ):
            ask = Mock(return_value={"until": 5000, "price": price})
            for value in (-1000, 0, True, 1.5, "5000", 5001):
                with self.assertRaises(Invalid):
                    fn(ask, value)
            ask.assert_not_called()
            self.assertEqual(fn(ask, 5000), price)
            ask.assert_called_once_with(role, until=5000)
            with self.assertRaises(Invalid):
                fn(ask, 6000)

    def test_rule_readback_requires_exact_costs(self):
        for normal, special in ((301, 0), (0, 301), (0, 0), (301, 301)):
            ask = Mock(return_value=[normal, special])
            self.assertEqual(shop.fees(ask, normal, special), [normal, special])
            ask.assert_called_once_with("switch_fees", normal=normal, special=special)
        for saved in ([0, 301], [301, False], [301], {"saved": 2}):
            with self.assertRaises(Invalid):
                shop.fees(Mock(return_value=saved), 301, 0)

    def test_invalid_changes_do_not_reach_the_shop(self):
        ask = Mock()
        for n in (-1, 1, 300, 302, "301", 0.0, False, None):
            with self.assertRaises(Invalid):
                shop.fees(ask, n, 0)
            with self.assertRaises(Invalid):
                shop.fees(ask, 301, n)
        for indices in (None, "X00", (1,), [True], ["0"], [-1], [100], [37, 37]):
            with self.assertRaises(Invalid):
                shop.set_classes(ask, indices)
        ask.assert_not_called()

    def test_class_edits_do_not_do_a_second_read(self):
        for indices in ([], [37], [99, 0], list(range(100))):
            result = {"saved": len(indices)}
            ask = Mock(return_value=result)
            self.assertEqual(shop.set_classes(ask, indices), result)
            ask.assert_called_once_with("switch_set", indices=indices)
        with self.assertRaises(Invalid):
            shop.set_classes(Mock(return_value={"saved": 0}), [1])

    def test_carts_are_bound_to_the_profile_and_destination(self):
        rows = [["X37", "9737", "10038", "301"], ["X00", "9700", "9700", "0"]]
        ask = Mock(return_value=rows)
        self.assertEqual(shop.quote(ask, ["X37", "X00"], "63122"), rows)
        ask.assert_called_once_with(
            "switch_quote", skus=["X37", "X00"], postcode="63122"
        )
        with self.assertRaises(Invalid):
            shop.quote(ask, ["X37", "X00"], "04524")
        with self.assertRaises(Invalid):
            shop.quote(ask, ["X00", "X37"], "63122")
        with self.assertRaises(Invalid):
            shop.quote(ask, ["X00"], "61234")

    def test_local_wp_cli_arguments_and_failure(self):
        root = Path("/tmp/example")
        runtime = {"root": root, "site": root / "wordpress", "env": {"LANG": "C.UTF-8"}}
        ok = CompletedProcess([], 0, b'{"items":[],"zones":{}}\n', b"")
        with patch.object(shop.subprocess, "run", return_value=ok) as run:
            self.assertEqual(
                shop._export(runtime, [10, 11], False), {"items": [], "zones": {}}
            )
            args, kwargs = run.call_args
            self.assertEqual(
                args[0],
                [root / "wp", "--skip-packages", "eval-file", shop.SCRIPT, "10,11"],
            )
            self.assertEqual(kwargs["env"], runtime["env"])
            self.assertEqual(kwargs["cwd"], runtime["site"])
        rejected = CompletedProcess([], 1, b"", b"Review the approved IDs")
        with patch.object(shop.subprocess, "run", return_value=rejected):
            self.assertIsNone(shop._export(runtime, [10, 10], True))
            with self.assertRaises(Invalid):
                shop._export(runtime, [10, 10], False)
        partial = CompletedProcess([], 1, b'{"items":[]}\n', b"Review the approved IDs")
        with (
            patch.object(shop.subprocess, "run", return_value=partial),
            self.assertRaises(Invalid),
        ):
            shop._export(runtime, [10, 10], True)


def timed():
    with shop.store() as (ask, export, _, _):
        for selected in ([38], [37]):
            shop.set_classes(ask, selected)
            end = (int(time.time()) + 5) * 1000
            require(shop.schedule(ask, end) == 9738)
            current = expected(selected)
            require(export() == current)
            fee = 0 if 38 in selected else 301
            require(
                shop.quote(ask, ["X38"], "63122")
                == [["X38", "9738", str(9738 + fee), str(fee)]]
            )
            print("Scheduled", selected, end, flush=True)
            time.sleep(max(0, (end + 20) / 1000 - time.time()))
            require(shop.finish(ask, end) == 11000)
            current["items"][38][1:3] = [None, None]
            require(export() == current)
            print("Recovered X38, 99 other items unchanged.", flush=True)
        require(ask("orders") == {"count": 0})


def exercise():
    with shop.store() as (ask, export, ids, _), ThreadPoolExecutor(3) as pool:
        print(ask("versions"), flush=True)
        t = time.monotonic()
        original = export()
        print("First WP-CLI", time.monotonic() - t, flush=True)
        require(original == expected([37]))
        observed = ask("switch_check")
        print("writes", observed["writes"], flush=True)
        require(observed == {"view": original, "writes": []})
        for indices, normal, special in (
            ([37], 0, 301),
            ([0, 99], 0, 301),
            ([], 301, 301),
            ([37], 301, 0),
        ):
            shop.fees(ask, normal, special)
            shop.set_classes(ask, indices)
            t = time.monotonic()
            skus = ["X99", "X37", "X00"]
            jobs = [pool.submit(shop.quote, ask, skus, pc) for pc in ("63122", "04524")]
            require(export() == expected(indices, normal, special))
            print("Concurrent WP-CLI", time.monotonic() - t, flush=True)
            for j, job in enumerate(jobs):
                rows = []
                for i in (99, 37, 0):
                    fee = 301 if j else (special if i in indices else normal)
                    rows.append(
                        [f"X{i:02d}", str(9700 + i), str(9700 + i + fee), str(fee)]
                    )
                require(job.result() == rows)
        require(export(ids[:2])["items"] == original["items"][:2])
        require(export([10])["items"] == [["A0", None, None, False]])
        require(ask("tray_sale", unavailable=["A4"]) == {"saved": 25})
        require(
            export([10, 14])["items"]
            == [["A0", "97000", "110000", False], ["A4", None, None, False]]
        )
        print("Regular and unavailable products have no active prices.", flush=True)
        for bad in (
            [ids[0], ids[0]],
            ids[::-1],
            [0],
            [20],
            [ids[-1] + 9999],
            [*ids, ids[-1] + 1],
        ):
            export(bad, reject=True)
        # A simple surcharge on the fallback is also applied on top of its
        # base. The existing one-zone lab can inject malformed alternatives.
        ask("meter_probe", op="classCost")
        require(export(ids[:1])["zones"]["default"] == [2301, 301, 20000])
        for op in (
            "formula",
            "fraction",
            "rateTax",
            "coupon",
            "badLimit",
            "freeVisible",
        ):
            ask("terms", cost=301, threshold=20000)
            ask("meter_probe", op=op)
            export(ids[:1], reject=True)
        ask("meter_probe", op="freeHidden")
        require(export(ids[:1])["zones"] == original["zones"])
        ask("meter_probe", op="products")
        for product in range(15, 20):
            export([product], reject=True)
        ask("meter_probe", op="regional")
        export(ids[:1], reject=True)
        require(ask("orders") == {"count": 0})
        print("Validated profile, cart agreement, rejections and zero orders.")


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["--live"]:
        exercise()
    elif sys.argv[1:] == ["--timed"]:
        timed()
    else:
        unittest.main()
