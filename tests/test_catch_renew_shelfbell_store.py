"""No store on import. --live replays a private shop with its default templates."""

import html
import io
import json
import re
import select
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from optional import catch_renew_shelfbell_store as store


class Observations(unittest.TestCase):
    def test_unsigned_lab_sources(self):
        for reverse in (False, True):
            cmd = store.command(reverse)
            self.assertIn("--unshare-all", cmd[2])
            self.assertIn("optional.catch_renew_shelfbell_store", cmd[2])
            self.assertEqual(cmd[-1], "--reverse" if reverse else "--first")
        sources = store.sources()
        self.assertTrue(store.unit.sources().items() <= sources.items())
        self.assertIn(store.EXTRACT, sources)
        with tempfile.TemporaryDirectory() as folder:
            store.prepare(Path(folder))
            php = (Path(folder) / "quiet.php").read_text()
            self.assertIn("woocommerce_variable_add_to_cart();", php)
            self.assertIn("'/wc/store/v1/products/'", php)
            self.assertIn("if ($mode==='seller') require_once", php)
        self.assertEqual(store.sources(), sources)

    def test_unmodified_responses_and_limits(self):
        def read(raw, mode="html"):
            data = json.dumps({"value": raw}) + "\n"
            worker = SimpleNamespace(
                poll=lambda: None, stdin=io.StringIO(), stdout=io.StringIO(data)
            )
            with patch.object(select, "select", return_value=([1], [], [])):
                return store.public(worker, mode)

        raw = '\n<form data-product_variations="[]">합성</form>\n'
        result = read(raw)
        self.assertEqual(result["html"], raw)
        self.assertEqual(result["htmlBytes"], len(raw.encode()))
        api = '{"is_password_protected":false,"url":"http:\\/\\/offerwatch.invalid\\/"}'
        self.assertEqual(read(api, "api")["api"], api)
        for value in (
            "",
            "a" * 65537,
            "가" * 22000,
            "nonce",
            "u@private.invalid",
            "https://outside.invalid/",
            "http://offerwatch.invalid.example/",
            "token=123",
            'is_password_protected":true',
        ):
            with self.assertRaises(ValueError):
                read(value)
        with self.assertRaises(ValueError):
            read(
                {"sku": "OW-Q", "left": 2, "kind": "pair", "unit": 99, "extra": 1},
                "seller",
            )

    def test_parallel_readers_and_separate_sql(self):
        barrier = threading.Barrier(4, timeout=5)

        def public(worker, name):
            self.assertEqual(worker, name)
            barrier.wait()
            return {name: 1}

        def quote(_, *, witness):
            if witness:
                return {"witness": 1}
            barrier.wait()
            return {"quote": 1}

        def trial(*_):
            self.assertEqual(store.unit.read(None, witness=True), {"witness": 1})
            self.assertEqual(
                store.unit.read(None, witness=False),
                {"quote": 1, "api": 1, "html": 1, "seller": 1},
            )

        with (
            patch.object(
                store.base, "reader", side_effect=lambda _, name: nullcontext(name)
            ),
            patch.object(store, "serve_unit", side_effect=trial),
            patch.object(store, "read_unit", side_effect=quote),
            patch.object(store, "public", side_effect=public),
        ):
            store.serve(None, {}, False, None)


def inspect(quote):
    need = store.need
    for key in ("html", "api"):
        need(
            0 < quote[key + "Bytes"] == len(quote[key].encode()) <= 65536,
            "Truncated representation",
        )
    attributes = re.findall(r'data-product_variations="([^"]+)"', quote["html"])
    need(len(attributes) == 1, "Missing form")
    variants = json.loads(html.unescape(attributes[0]))
    (product,) = [r for r in variants if r["sku"] == "OW-Q"]
    api = json.loads(quote["api"])
    unit = quote["unit"]
    need(
        api["id"] == product["variation_id"]
        and api["sku"] == "OW-Q"
        and api["type"] == "variation"
        and product["attributes"] == {"attribute_size": "queen"},
        "Wrong variant",
    )
    need(
        str(unit) == api["prices"]["price"] and product["display_price"] == unit,
        "Stale price",
    )
    need(
        product["min_qty"] == api["add_to_cart"]["minimum"] == 1
        and api["add_to_cart"]["multiple_of"] == 1,
        "Order rules",
    )
    need(
        product["is_in_stock"] and api["is_in_stock"] and api["is_purchasable"],
        "Unexpected availability",
    )
    free = quote["free"]
    maximum = api["add_to_cart"]["maximum"]
    need(
        product["max_qty"] == 3 and maximum == (free or 3),
        "Unexpected default maximum in pinned shop",
    )
    left = min(free, 2)
    need(
        quote["seller"]
        == {
            "sku": "OW-Q",
            "unit": unit,
            "left": left,
            "kind": ["none", "one", "pair"][left],
        },
        "Seller mismatch",
    )
    return attributes[0], quote["api"], maximum


def verify_live():
    ops = (
        "idle",
        "queenLow",
        "hold1",
        "hold2",
        "hold3",
        "hold2",
        "hold1",
        "release",
        "queenHigh",
        "hold3",
        "release",
        "idle",
    )
    sources = store.sources()
    need = store.need
    rows = {}
    unit, held = 97000, 0
    with subprocess.Popen(
        store.command(False),
        env={"PATH": "/usr/bin:/bin"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        bufsize=0,
    ) as shop:

        def receive():
            need(select.select([shop.stdout], [], [], 35)[0], "Timeout")
            return json.loads(shop.stdout.readline(524288))

        try:
            ready = receive()
            need(
                ready["ready"] and ready["initial"]["totals"] == [101000, 198000],
                "Initial totals",
            )
            inspect(ready["initial"])
            for op in ops:
                unit = {"queenLow": 96000, "queenHigh": 97000}.get(op, unit)
                held = {"hold1": 1, "hold2": 2, "hold3": 3, "release": 0}.get(op, held)
                free = 3 - held
                shop.stdin.write((op + "\n").encode())
                pulse, sql, quote, carts = [receive() for _ in range(4)]
                need(
                    pulse["op"] == quote["op"] == op and quote["unit"] == unit,
                    "Operation",
                )
                need(
                    sql["free"] == quote["free"] == free
                    and sql["held"] == quote["held"] == held,
                    "Stock",
                )
                need(
                    quote["before"]
                    <= quote["after"]
                    == pulse["at"]
                    <= sql["before"]
                    < sql["after"],
                    "Signal order",
                )
                for reader in ("html", "api", "quote", "seller"):
                    need(
                        sql["after"]
                        <= quote[reader + "Start"]
                        < quote[reader + "End"]
                        <= min(c["cartStart"] for c in carts),
                        "Read order",
                    )
                expected = [unit * q + 4000 if q <= free else None for q in (1, 2)]
                need(
                    quote["totals"] == expected == [r["cart"] for r in carts],
                    "Incorrect checkout",
                )
                rows[unit, free] = inspect(quote)
            shop.stdin.write(b"close\n")
            need(
                receive() == {"closed": True, "counts": [0, 0, 0], "ticks": len(ops)},
                "Incomplete cleanup",
            )
            need(shop.wait(timeout=15) == 0, "Nonzero exit")
        finally:
            if shop.poll() is None:
                shop.terminate()
    need(store.sources() == sources, "Sources changed")
    for amount in (96000, 97000):
        need(
            rows[amount, 0] == rows[amount, 3],
            "Different public responses at zero and three",
        )
    need(len({rows[96000, n][0] for n in range(4)}) == 1, "Variation data differed")
    print(
        json.dumps(
            {
                "ticks": len(ops),
                "carts": len(ops) * 2,
                "maximaByFree": [rows[96000, n][2] for n in range(4)],
                "sameAtZeroAndThree": True,
            }
        )
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        verify_live()
    else:
        unittest.main()
