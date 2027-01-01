"""Treat deadline metadata as a restriction at receipt, never as permission."""

import unittest

from optional import catch_renew_firstwake_deadline as analysis
from tools import offerwatch_renew_firstwake_guard as guard


class Deadline(unittest.TestCase):
    def test_exclusive(self):
        a, b, c = guard.demo()
        self.assertEqual(
            [v["output"]["action"] for v in (a, b, c)], ["candidate", "hold", "hold"]
        )
        for ms in range(402):
            actual = guard.review(**a["input"], now=a["now"] + ms)
            self.assertEqual(actual["action"], "candidate" if ms < 300 else "hold")

    def test_scope(self):
        demo = guard.demo()[0]
        v = demo["input"]
        for d in [
            None,
            *[
                v["deadline"] | {k: x}
                for k, x in (
                    ("price", 94999),
                    ("store", "different"),
                    ("sku", "other"),
                    ("currency", "USD"),
                )
            ],
        ]:
            self.assertEqual(
                guard.review(**(v | {"deadline": d}), now=demo["now"]),
                {"action": "hold"},
            )
        with self.assertRaises(ValueError):
            guard.review(**(v | {"reserve_ms": True}), now=demo["now"])
        self.assertEqual(
            guard.review(
                **(v | {"watch": v["watch"] | {"enabled": False}}), now=demo["now"]
            ),
            {"action": "hold"},
        )

    def test_hypothetical_deadline(self):
        r = analysis.check()
        self.assertEqual(len(r["estimates"]), 18)
        for kind in ["html", "ld"]:
            self.assertEqual(r["estimates"][6]["total"]["5s"][kind]["heldLate"], 1)
            self.assertEqual(r["estimates"][12]["total"]["5s"][kind]["late"], 1)
