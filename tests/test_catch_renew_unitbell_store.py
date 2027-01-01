"""Offline checks by default. --live verifies both quantities in an isolated shop."""

import io
import json
import os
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

from optional import catch_renew_unitbell_store as store


class QuantityTest(unittest.TestCase):
    def test_startup_and_guest_input(self):
        sources = store.sources()
        self.assertTrue(store.prior.sources().items() <= sources.items())
        for reverse in (True, False):
            cmd = store.command(reverse)
            self.assertIn("--unshare-all", cmd[2])
            self.assertIn("optional.catch_renew_unitbell_store", cmd[2])
            self.assertEqual(cmd[-1], "--reverse" if reverse else "--first")
        with self.assertRaises(ValueError):
            store.command(None)
        with tempfile.TemporaryDirectory() as tmp:
            store.prepare(Path(tmp))
            shop = (Path(tmp) / "livecross.php").read_text()
            self.assertIn("'quantity'=>$in['quantity']", shop)
            self.assertIn("$item['quantity']===$in['quantity']", shop)
        self.assertEqual(store.sources(), sources)

    def test_witness_precedes_write_reply_and_quote(self):
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        self.addCleanup(os.close, write)
        witnessed = threading.Event()
        lines = []
        pulse = {"at": 22, "state": "held", "units": 2}

        def ask(role, **values):
            if role == "versions":
                return {}
            if values["op"] == "ub_write":
                self.assertEqual(values["units"], 2)
                os.write(write, json.dumps(pulse).encode() + b"\n")
                self.assertTrue(
                    witnessed.wait(2), "SQL witness must not wait for finish"
                )
                return {"pulse": pulse, "before": 1, "after": 22}
            return {
                "setup": {"OW-Q": 12},
                "publish": {"counts": [1, 1, 0]},
                "close": [0, 0, 0],
            }[values["op"]]

        def emit(obj):
            lines.append(obj)
            if len(lines) == 3:
                self.assertEqual(lines[1], {"op": "hold2", **pulse})
                self.assertEqual(obj["held"], 2)
                witnessed.set()

        def exchange(mode, _):
            n = 2 if lines else 0
            return {
                "queries": 1,
                "value": {
                    "stock": 3,
                    "held": n,
                    "free": 3 - n,
                    "totals": [101000, None if n else 198000],
                },
            }

        with (
            patch.object(
                sys, "stdin", SimpleNamespace(buffer=io.BytesIO(b"hold2\nclose\n"))
            ),
            patch.object(store.base, "reader", side_effect=lambda _, x: nullcontext(x)),
            patch.object(store.base, "exchange", side_effect=exchange),
            patch.object(store, "emit", side_effect=emit),
            patch.object(store, "basket", side_effect=lambda _a, _b, n: n),
        ):
            store.serve(ask, {}, False, read)
        self.assertEqual(lines[3]["totals"], [101000, None])
        self.assertEqual(lines[4], [1, 2])
        self.assertEqual(lines[5], {"closed": True, "counts": [0, 0, 0], "ticks": 1})

    def test_invalid_witness(self):
        for held, free, queries in [(4, -1, 1), (1, 1, 1), (True, 2, 1), (1, 2, 2)]:
            result = {
                "queries": queries,
                "value": {"stock": 3, "held": held, "free": free},
            }
            with (
                patch.object(store.base, "exchange", return_value=result),
                self.assertRaises(ValueError),
            ):
                store.read(None, witness=True)


def verify_live():
    ops = [
        "idle",
        "queenLow",
        "hold1",
        "hold2",
        "hold1",
        "hold3",
        "hold2",
        "hold3",
        "hold1",
        "hold1",
        "release",
        "hold2",
        "queenHigh",
        "queenLow",
        "release",
        "hold3",
        "release",
        "queenHigh",
        "idle",
    ]
    need = store.need
    unit = 97000
    held = 0
    times = []
    signals = []
    with subprocess.Popen(
        store.command(True),
        env={"PATH": "/usr/bin:/bin"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        bufsize=0,
    ) as shop:

        def receive():
            need(select.select([shop.stdout], [], [], 35)[0], "Timeout")
            return json.loads(shop.stdout.readline(4096))

        try:
            ready = receive()
            need(
                ready["ready"]
                and ready["reverse"]
                and ready["initial"]["totals"] == [101000, 198000],
                "Unexpected setup",
            )
            for op in ops:
                new = {"hold1": 1, "hold2": 2, "hold3": 3, "release": 0}.get(op, held)
                state = "free" if op == "release" else "held" if new != held else "none"
                held = new
                unit = {"queenHigh": 97000, "queenLow": 96000}.get(op, unit)
                requested = store.now()
                shop.stdin.write((op + "\n").encode())
                pulse = receive()
                got = store.now()
                sql = receive()
                proof = store.now()
                quote = receive()
                priced = store.now()
                carts = receive()
                done = store.now()
                need(
                    pulse
                    == {
                        "op": op,
                        "state": state,
                        "at": quote["after"],
                        "units": None if state == "none" else held,
                    },
                    "Pulse",
                )
                need(
                    quote["op"] == op
                    and quote["unit"] == unit
                    and quote["shipping"] == 4000,
                    "Offer terms",
                )
                need(
                    requested
                    <= quote["before"]
                    <= pulse["at"]
                    <= got
                    <= proof
                    <= priced
                    <= done,
                    "Receipt clocks",
                )
                need(
                    pulse["at"]
                    <= sql["before"]
                    < sql["after"]
                    <= quote["quoteStart"]
                    < quote["quoteEnd"]
                    <= priced
                    and sql["after"] <= proof,
                    "Read clocks",
                )
                need(sql["queries"] == 1, "Witness query count")
                for item in (sql, quote):
                    need(
                        (item["stock"], item["held"], item["free"])
                        == (3, held, 3 - held),
                        "Inventory mismatch",
                    )
                expected = [n * unit + 4000 if n <= 3 - held else None for n in (1, 2)]
                need(
                    quote["totals"] == expected == [c["cart"] for c in carts],
                    "Basket mismatch",
                )
                for quantity, c in enumerate(carts, 1):
                    need(
                        c["quantity"] == quantity
                        and quote["quoteEnd"] <= c["cartStart"] < c["cartEnd"] <= done,
                        "Basket order",
                    )
                    if c["cart"] is None:
                        need(
                            c["status"] == 400
                            and c["error"]
                            == "woocommerce_rest_product_partially_out_of_stock",
                            "Wrong rejection",
                        )
                    else:
                        need(
                            c["status"] == 201
                            and c["unit"] == unit
                            and c["shipping"] == 4000
                            and c["fee"] == 0
                            and c["error"] is None,
                            "Wrong success",
                        )
                times.append(done - requested)
                if state != "none":
                    signals.append([got - pulse["at"], proof - got, priced - proof])
            shop.stdin.write(b"close\n")
            need(
                receive() == {"closed": True, "ticks": len(ops), "counts": [0, 0, 0]},
                "Cleanup",
            )
            need(shop.wait(timeout=15) == 0, "Exit status")
            print(
                json.dumps(
                    {
                        "ticks": len(ops),
                        "baskets": len(ops) * 2,
                        "cycleUs": times,
                        "pulseSqlQuoteUs": signals,
                    }
                )
            )
        finally:
            if shop.poll() is None:
                shop.terminate()


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        verify_live()
    else:
        unittest.main()
