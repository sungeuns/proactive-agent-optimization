"""Run with --live for the optional long-lived, isolated merchant handshake."""

import io
import json
import subprocess
import sys
import time
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from optional import catch_renew_cartbell_store as store


class ProtocolTest(unittest.TestCase):
    def test_wrapper_and_inputs(self):
        for reverse in (False, True):
            command = store.command(reverse)
            self.assertEqual(command[:2], ["/bin/sh", "-c"])
            self.assertEqual(command[-1], "--reverse" if reverse else "--first")
            for flag in (
                "--unshare-all",
                "--die-with-parent",
                "--clearenv",
                "--tmpfs /tmp",
                "--ro-bind artifacts/woo",
            ):
                self.assertIn(flag, command[2])
            self.assertNotIn("/home/", command[2])
        for value in (1, 0, None, "--probe"):
            with self.assertRaises(ValueError):
                store.command(value)

    def test_dependencies(self):
        paths = store.sources()
        for item in (
            "optional/catch_renew_quietbell_store.php",
            "optional/catch_renew_livecross_store.php",
            "optional/woo/runtime.py",
            store.APP,
            store.SELECT,
        ):
            self.assertIn(item, paths)
        self.assertTrue(
            all(not p.startswith("/") and len(v) == 64 for p, v in paths.items())
        )

    def test_idle_does_not_save(self):
        ask = Mock()
        notice = store.write(ask, "idle")
        ask.assert_not_called()
        self.assertIs(notice["native"], False)
        self.assertLess(notice["before"], notice["after"])

    def test_write_clock_is_the_php_bracket(self):
        ask = Mock(
            return_value={
                "start": 5000200,
                "end": 7000300,
                "native": True,
                "events": ["a", "a"],
            }
        )
        self.assertEqual(
            store.write(ask, "rename"),
            {"op": "rename", "before": 5000, "after": 7000, "native": True, "hooks": 2},
        )

    def test_independent_read_order(self):
        def read(worker, op):
            self.assertEqual(op, "read")
            return {"value": [None, worker == "full"], "queries": 3}

        for reverse in (True, False):
            with (
                patch.object(store, "exchange", side_effect=read) as exchange,
                patch.object(store, "now", side_effect=[21, 31, 39, 99]),
            ):
                result = store.observe({"full": "full", "select": "select"}, reverse)
            self.assertEqual(
                [c.args[0] for c in exchange.call_args_list],
                ["select", "full"] if reverse else ["full", "select"],
            )
            self.assertEqual(result["selectUs"], 10 if reverse else 60)
            self.assertFalse(result["refresh"])
            self.assertIsNone(result["full"])

    def test_rejects_foreign_cart_or_unexpected_denial(self):
        for data in [
            {"id": 4, "sku": "OW-S", "status": 201},
            {"status": 400, "error": "other"},
        ]:
            with self.assertRaises(ValueError):
                store.guest(Mock(return_value=data), 4)

    def test_rejects_boolean_amount(self):
        with (
            patch.object(
                store, "exchange", return_value={"value": [True, True], "queries": 1}
            ),
            self.assertRaisesRegex(ValueError, "Bad total"),
        ):
            store.observe({"full": "full", "select": "select"}, False)

    def test_price_flushed_before_guest_cart(self):
        lines = SimpleNamespace(buffer=io.BytesIO(b"idle\nclose\n"))
        order = []

        def ask(role, **params):
            if role == "versions":
                return {}
            if params["op"] == "setup":
                return {"OW-Q": 12}
            if params["op"] == "publish":
                return {"counts": [1, 1, 0]}
            if params["op"] == "close":
                return [0, 0, 0]
            raise AssertionError("Unexpected call")

        def guest(*_):
            order.append("cart started")
            return {"cart": 101000}

        with (
            patch.object(sys, "stdin", lines),
            patch.object(store, "reader", side_effect=lambda *x: nullcontext(x)),
            patch.object(
                store,
                "observe",
                return_value={"full": 101000, "select": 101000, "refresh": True},
            ),
            patch.object(store, "emit", side_effect=order.append),
            patch.object(store, "guest", side_effect=guest),
        ):
            store.serve(ask, {}, False)
        self.assertTrue(order[0]["ready"])
        self.assertEqual(order[1]["op"], "idle")
        self.assertEqual(order[2:4], ["cart started", {"cart": 101000}])
        self.assertEqual(order[4], {"closed": True, "ticks": 1, "counts": [0, 0, 0]})


def verify_live():
    # No local records or caller settings are sent to the child process.
    rows = [
        ("idle", 101000, False, False),
        ("queenLow", 100000, True, True),
        ("feeOn", 100001, True, True),
        ("feeOff", 100000, True, True),
        ("silentHold", None, False, True),
        ("queenHigh", None, True, True),
        ("idle", None, False, False),
        ("silentRelease", 101000, False, True),
        ("rename", 101000, True, False),
        ("freightOn", 101001, True, True),
        ("freightOff", 101000, True, True),
        ("silentHold", None, False, True),
    ]
    with subprocess.Popen(
        store.command(True),
        env={"PATH": "/usr/bin:/bin"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as process:

        def receive():
            msg = json.loads(process.stdout.readline())
            store.need(isinstance(msg, dict), "Malformed response")
            return msg

        def send(line):
            process.stdin.write(line + "\n")
            process.stdin.flush()

        try:
            ready = receive()
            store.need(
                ready["ready"]
                and ready["reverse"]
                and ready["initial"]["full"] == ready["initial"]["select"] == 101000,
                "bad initialization",
            )
            start = store.now()
            for i, (command, expected, hook, refresh) in enumerate(rows):
                if command == "queenHigh":
                    time.sleep(60.1)
                before = store.now()
                send(command)
                quote = receive()
                end = store.now()
                bill = receive()
                first, second = ("select", "full") if i % 2 == 0 else ("full", "select")
                store.need(
                    quote["op"] == command
                    and quote["native"] is hook
                    and quote["refresh"] is refresh,
                    "unexpected change",
                )
                store.need(
                    quote["full"] == quote["select"] == bill["cart"] == expected,
                    "stale quote",
                )
                store.need(
                    before
                    <= quote["before"]
                    <= quote["after"]
                    <= quote[first + "Start"]
                    < quote[first + "End"]
                    <= quote[second + "Start"]
                    < quote[second + "End"]
                    <= end,
                    "non-monotone quote",
                )
                store.need(
                    quote[second + "End"]
                    <= bill["cartStart"]
                    < bill["cartEnd"]
                    <= store.now(),
                    "cart order",
                )
                for mode in ("full", "select"):
                    store.need(
                        quote[mode + "Us"]
                        == quote[mode + "End"] - quote[mode + "Start"],
                        "read timing",
                    )
            send("close")
            store.need(
                receive() == {"closed": True, "counts": [0, 0, 0], "ticks": len(rows)},
                "store cleanup",
            )
            store.need(process.wait(timeout=15) == 0, "nonzero exit")
            print(
                len(rows),
                "guest carts and cleanup passed in",
                round((store.now() - start) / 1e6, 2),
                "s",
            )
        finally:
            if process.poll() is None:
                process.terminate()


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        verify_live()
    else:
        unittest.main()
