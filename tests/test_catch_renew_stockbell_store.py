"""Offline protocol tests. Pass --live for a synthetic, isolated WooCommerce replay."""

import json
import os
import select
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_stockbell_store as store


class SignalTest(unittest.TestCase):
    def test_wrapper_and_fixture(self):
        for reverse in (True, False):
            command = store.command(reverse)
            self.assertIn("optional.catch_renew_stockbell_store", command[2])
            self.assertIn("--unshare-all", command[2])
            self.assertEqual(command[-1], "--reverse" if reverse else "--first")
        with self.assertRaises(ValueError):
            store.command(1)
        self.assertIn(store.APP, store.sources())
        self.assertEqual(store.sources() | store.base.sources(), store.sources())
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            store.prepare(folder)
            for path, before, signal in (
                ("quiet.php", "wc_reserve_stock_for_order($draft);", "held"),
                ("livecross.php", "wc_release_stock_for_order($o);", "free"),
            ):
                self.assertIn(
                    before + "\nsb_returned(hrtime(true),'" + signal + "');",
                    (folder / path).read_text(),
                )

    def test_pulse_beats_worker_completion(self):
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        self.addCleanup(os.close, write)
        returned = threading.Event()
        notices = []

        def ask(role, **args):
            self.assertEqual(
                (role, args), ("livecross", {"op": "cb_write", "command": "silentHold"})
            )
            os.write(write, b'{"state":"held","at":35}\n')
            self.assertTrue(returned.wait(2), "Pulse blocked on worker completion")
            return {"start": 34000, "end": 37000, "native": False, "events": []}

        def pulse(item):
            notices.append(item)
            returned.set()

        with (
            ThreadPoolExecutor(max_workers=1) as pool,
            patch.object(store, "emit", side_effect=pulse),
        ):
            result = store.write(ask, "silentHold", pool, read)
        self.assertEqual(notices, [{"op": "silentHold", "state": "held", "at": 35}])
        self.assertEqual((result["before"], result["after"]), (34, 37))

    def test_missing_signal_is_not_inferred(self):
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        self.addCleanup(os.close, write)
        with (
            ThreadPoolExecutor(max_workers=1) as pool,
            patch.object(store, "emit") as emit,
            patch.object(store.base, "write", return_value={}),
        ):
            with self.assertRaisesRegex(ValueError, "Missing"):
                store.write(None, "silentRelease", pool, read)
            emit.assert_not_called()

    def test_single_independent_sql(self):
        workers = {"held": object()}
        with patch.object(
            store.base, "observe", return_value={"full": None, "select": None}
        ):
            for value, queries in [(False, 2), (0, 1), (None, 1)]:
                with (
                    patch.object(
                        store.base,
                        "exchange",
                        return_value={"value": value, "queries": queries},
                    ),
                    self.assertRaises(ValueError),
                ):
                    store.observe(workers, False)


def replay():
    rows = [
        ("idle", 101000),
        ("queenLow", 100000),
        ("silentHold", None),
        ("idle", None),
        ("silentRelease", 100000),
        ("feeOn", 100001),
        ("feeOff", 100000),
        ("freightOn", 100001),
        ("freightOff", 100000),
        ("rename", 100000),
        ("queenHigh", 101000),
        ("silentHold", None),
    ]
    checks = []
    with subprocess.Popen(
        store.command(True),
        env={"PATH": "/usr/bin:/bin"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        bufsize=0,
    ) as child:

        def receive():
            store.need(select.select([child.stdout], [], [], 40)[0], "Timeout")
            return json.loads(child.stdout.readline(4096))

        try:
            ready = receive()
            store.need(
                ready["ready"] and ready["reverse"] and not ready["initial"]["held"],
                "Startup",
            )
            for i, (op, total) in enumerate(rows):
                start = store.now()
                child.stdin.write((op + "\n").encode())
                pulse = receive()
                got = store.now()
                quote = receive()
                finished = store.now()
                cart = receive()
                first, second = ("select", "full") if i % 2 == 0 else ("full", "select")
                state = {"silentHold": "held", "silentRelease": "free"}.get(op, "none")
                store.need(
                    pulse["op"] == quote["op"] == op and pulse["state"] == state,
                    "Wrong pulse",
                )
                store.need(
                    start
                    <= quote["before"]
                    <= pulse["at"]
                    <= quote["after"]
                    <= quote["heldStart"]
                    < quote["heldEnd"]
                    <= quote[first + "Start"]
                    < quote[first + "End"]
                    <= quote[second + "Start"]
                    < quote[second + "End"]
                    <= finished,
                    "Clock order",
                )
                store.need(
                    pulse["at"] <= got <= finished
                    and quote[second + "End"] <= cart["cartStart"] < cart["cartEnd"],
                    "Receipt order",
                )
                store.need(
                    quote["heldQueries"] == 1
                    and quote["held"] is (total is None)
                    and quote["heldUs"] == quote["heldEnd"] - quote["heldStart"],
                    "Reservation witness",
                )
                store.need(
                    quote["full"] == quote["select"] == cart["cart"] == total,
                    "Basket mismatch",
                )
                if state != "none":
                    store.need(
                        not quote["native"] and not quote["hooks"],
                        "Unexpected native action",
                    )
                    checks.append(
                        {
                            "op": op,
                            "arrivalUs": got - pulse["at"],
                            "advanceUs": finished - got,
                            "heldUs": quote["heldUs"],
                        }
                    )
            child.stdin.write(b"close\n")
            store.need(
                receive() == {"closed": True, "counts": [0, 0, 0], "ticks": len(rows)},
                "Incomplete cleanup",
            )
            store.need(child.wait(timeout=15) == 0, "Child exit")
            print(json.dumps({"ticks": len(rows), "pulses": checks}))
        finally:
            if child.poll() is None:
                child.terminate()


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        replay()
    else:
        unittest.main()
