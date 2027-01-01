"""Check edit hooks, retained prices and live cart timing in the second Switch study."""

import json
import unittest
from collections import Counter
from hashlib import sha256
from itertools import product

from optional.switch_inline import PIN
from tests.test_switch import (
    CUTS,
    ROOT,
    ScreenChecks,
    documents,
    eligible,
    expected_cart,
    snapshot,
    unique,
)

PLAN = ROOT / "research/switch-update-plan.ko.md"
DATA = ROOT / "results/measured/switch-inline.json"
CASES = {
    "move": (37, 0, 38, 1100),
    "rate": (38, 301, 38, 1100),
    "urgentMove": (37, 0, 38, 800),
    "urgentRate": (38, 301, 38, 800),
    "other": (37, 0, 39, 1100),
    "valid": (38, 0, 38, 1100),
}
METHODS = {"last": "price", "signal": "price", "html": "html", "json": "json"}
MODES = ("full", "terms")


def expected(c):
    old, fee, new, left = CASES[c["name"]]
    return snapshot(old, fee), snapshot(new, 0), c["end"] - left


def witnessed(c):
    if eligible(c["before"][2]):
        return "initial"
    # A successful merchant save and a separately timed guest cart are
    # evidence of an active change even if publication fails or is too late.
    begin, finish, cart = c["final"]
    if not cart or c["fresh"]["savedAt"] >= c["end"] or finish >= c["end"]:
        return "unknown"
    if begin < c["fresh"]["savedAt"] and cart == c["before"][2]:
        return "unknown"
    return "new" if eligible(cart) else "blocked"


class Inline(ScreenChecks, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = DATA.read_bytes()
        if sha256(raw).hexdigest() != PIN:
            raise ValueError("unexpected inline trace")
        cls.data = json.loads(raw, object_pairs_hook=unique)
        cls.cases = [c for shop in cls.data["stores"] for c in shop["cases"]]

    def test_paired_order_sales_and_setup(self):
        self.assertEqual(self.data["plan"], sha256(PLAN.read_bytes()).hexdigest())
        a, b = self.data["stores"]
        self.assertEqual(a["versions"], b["versions"])
        self.assertEqual(a["browser"], b["browser"])
        previous = 0
        for rev, shop in enumerate((a, b)):
            self.assertIs(shop["reverse"], bool(rev))
            self.assertEqual(shop["orders"], 0)
            direction = -1 if rev else 1
            self.assertEqual(
                [(c["name"], c["mode"]) for c in shop["cases"]],
                list(product(CASES, MODES))[::direction],
            )
            for c in shop["cases"]:
                self.assertEqual(
                    [r["key"] for r in c["screens"]], list(METHODS)[::direction]
                )
                old, _, target = expected(c)
                self.assertEqual(c["end"], (c["registered"] // 1000 + 8) * 1000)
                self.assertEqual(c["end"] - c["at"], 4000)
                start, stop, before = c["before"]
                self.assertTrue(
                    previous
                    < c["registered"]
                    < c["start"]
                    < c["ready"]
                    <= start
                    < stop
                    < c["at"] - 400
                )
                self.assertEqual(c["initial"], old)
                self.assertEqual(before, expected_cart(old))
                self.assertEqual(c["after"], 11000)
                self.assertGreaterEqual(c["final"][0], target + 350)
                self.assertGreaterEqual(c["fresh"]["start"], target)
                self.verify_cart(c, c["final"])
                previous = c["end"]

    def verify_cart(self, c, quote):
        old, new, _ = expected(c)
        begin, finish, cart = quote
        self.assertTrue(c["at"] <= begin < finish)
        if cart is None:
            self.assertGreaterEqual(finish, c["end"])
        elif finish < c["fresh"]["start"]:
            self.assertEqual(cart, expected_cart(old))
        elif begin > c["fresh"]["savedAt"]:
            self.assertEqual(cart, expected_cart(new))
        else:
            self.assertIn(cart, (expected_cart(old), expected_cart(new)))

    def test_one_post_save_collection_no_renewal_of_cached_prices(self):
        for c in self.cases:
            first, second = c["publications"]
            f, end = c["fresh"], c["end"]
            old, new, _ = expected(c)
            self.assertTrue(c["at"] <= first["entered"] <= first["sent"] < f["start"])
            self.assertTrue(
                f["start"]
                <= f["savedAt"]
                <= f["returned"]
                <= second["entered"]
                <= second["sent"]
            )
            self.assertLessEqual(f["savedAt"] + f["readMs"], f["returned"] + 1)
            self.assertEqual(first["step"], 1)
            self.assertEqual(first["docs"], documents(old, 1, c["start"], end))
            events = []
            if old["items"] != new["items"]:
                events = ["woocommerce_update_product"] * 2
            elif old["zones"] != new["zones"]:
                events = ["updated_option"]
            self.assertEqual(f["events"], events)
            self.assertEqual(f["readMs"] > 0, bool(events))
            if not events:
                self.assertEqual(f["readMs"], 0)
                self.assertIsNone(f["data"])
            self.assertIs(
                f.get("readFailed", False), bool(events) and f["data"] is None
            )
            if f["data"] is not None:
                if c["mode"] == "terms":
                    self.assertEqual(
                        f["data"],
                        {
                            "zones": new["zones"],
                            "items": [[sku, flag] for sku, _, _, flag in new["items"]],
                        },
                    )
                else:
                    if f["data"]["items"][38][1] is None:
                        self.assertGreaterEqual(f["returned"], end)
                        new["items"][38][1:3] = [None, None]
                    self.assertEqual(f["data"], new)
            if f["data"] is None or second["entered"] >= end:
                self.assertEqual((second["step"], second["docs"]), (None, None))
            else:
                self.assertEqual(second["step"], 2)
                stamp = c["start"] if c["mode"] == "terms" else f["start"]
                self.assertEqual(second["docs"], documents(new, 2, stamp, end))

    def test_signal_and_scheduled_checks_use_distinct_receipts(self):
        for c in self.cases:
            self.assertCountEqual(
                c["carts"], [r["key"] for r in c["screens"] if r["check"]]
            )
            for r in c["screens"]:
                with self.subTest(name=c["name"], mode=c["mode"], path=r["key"]):
                    self.verify_receiver(c, r)
                    self.verify_frames(c, r)

    def verify_receiver(self, c, r):
        key, end = r["key"], c["end"]
        self.assertEqual(r["format"], METHODS[key])
        (connected,) = r["connections"]
        self.assertTrue(c["ready"] <= connected <= c["publications"][0]["entered"])
        first_ok = eligible(c["before"][2])
        observe_again = key == "signal" or (key in ("html", "json") and not first_ok)
        steps = [1, 2] if observe_again and c["publications"][1]["step"] else [1]
        self.assertEqual([i for i, t in r["received"]], steps)
        times = dict(r["received"])
        self.assertEqual(list(times.values()), sorted(times.values()))
        for i, receipt in times.items():
            self.assertGreaterEqual(receipt, c["publications"][i - 1]["entered"])
        saved_steps = steps[1:] if key == "signal" else steps
        self.assertIs(r["replayed"], bool(saved_steps))
        self.assertEqual([i for i, _, t in r["writes"]], saved_steps)
        for i, spent, saved in r["writes"]:
            self.assertGreaterEqual(saved, times[i])
            if key == "last":
                self.assertGreaterEqual(saved, end - 700)
            allowed = key in ("signal", "last") or eligible(
                expected_cart(expected(c)[i - 1])
            )
            self.assertFalse(spent and not allowed)
            if saved < end - 50:
                self.assertIs(allowed, spent)
                if spent:
                    self.assertIsNotNone(r["check"])
        q, n = r["check"], r["notice"]
        if q is None:
            self.assertIsNone(n)
            return
        step, spent, saved = r["writes"][-1]
        self.assertIs(spent, True)
        self.assertEqual((q["step"], q["postcode"], q["item"]), (step, "63122", "X38"))
        start, stop, row = c["carts"][key]
        self.verify_cart(c, c["carts"][key])
        self.assertTrue(saved <= q["asked"] <= start < stop <= q["returned"])
        self.assertLess(q["asked"], end)
        if row is None or not eligible(row) or q["returned"] >= end:
            self.assertIsNone(n)
        elif q["returned"] < end - 60:
            self.assertIsNotNone(n)
        if n is not None:
            self.assertNotEqual(witnessed(c), "blocked")
            self.assertTrue(q["returned"] <= n["reported"] < end)
            sku, p, total, fee = row
            self.assertEqual(
                n,
                {
                    "item": sku,
                    "price": p,
                    "total": total,
                    "shipping": fee,
                    "step": step,
                    "localId": "local-one",
                    "before": end,
                    "reported": n["reported"],
                },
            )

    def test_measured_opportunities_include_expired_publications(self):
        observed = {}
        for mode in MODES:
            cases = [c for c in self.cases if c["mode"] == mode]
            status = Counter(map(witnessed, cases))
            self.assertEqual(status, {"initial": 2, "new": 8, "blocked": 2})
            for key in METHODS:
                outcomes = Counter()
                for c in cases:
                    group = witnessed(c)
                    screen = next(r for r in c["screens"] if r["key"] == key)
                    outcomes["checks"] += screen["check"] is not None
                    outcomes["reports"] += screen["notice"] is not None
                    if group == "unknown":
                        continue
                    for _, _, first, last, _ in screen["screen"]["runs"]:
                        self.assertIn(group, ("initial", "new"))
                        for cut in CUTS:
                            outcomes[cut] += last - first >= cut
                self.assertTrue(
                    status["initial"] + status["new"]
                    >= outcomes[1]
                    >= outcomes[200]
                    >= outcomes[500]
                    >= outcomes[1000]
                )
                self.assertTrue(
                    outcomes["checks"] >= outcomes["reports"] >= outcomes[1]
                )
                observed[mode, key] = (
                    outcomes["checks"],
                    outcomes["reports"],
                    *(outcomes[n] for n in CUTS),
                )
                if key == "last":
                    self.assertEqual(outcomes["checks"], len(cases))
                    self.assertEqual(outcomes[1000], 0)
        # A report in the last 60 ms is too late to enter the browser frame log.
        # Each tuple counts carts, reports and runs of at least 1, 200, 500, 1000 ms.
        self.assertEqual(
            observed,
            {
                ("full", "last"): (12, 8, 8, 8, 0, 0),
                ("full", "signal"): (10, 6, 4, 2, 0, 0),
                ("full", "html"): (10, 9, 6, 5, 2, 2),
                ("full", "json"): (10, 9, 6, 4, 2, 2),
                ("terms", "last"): (12, 8, 8, 8, 0, 0),
                ("terms", "signal"): (10, 8, 8, 6, 2, 0),
                ("terms", "html"): (10, 10, 10, 9, 4, 2),
                ("terms", "json"): (10, 10, 10, 7, 5, 2),
            },
        )

    def test_fixed_wait_during_an_edit_can_see_both_old_and_new_prices(self):
        # Same timing arm, two races. A quote during an edit does not imply
        # it must already include the saved shipping terms.
        overlapping = Counter()
        for c in self.cases:
            start, finish, row = c["carts"]["last"]
            f = c["fresh"]
            if f["start"] <= start < f["savedAt"] < finish:
                overlapping[c["name"], eligible(row)] += 1
                self.assertTrue(eligible(c["final"][2]))
                self.assertLess(c["final"][1], c["end"])
        self.assertEqual(
            overlapping, {("urgentMove", True): 4, ("urgentRate", False): 4}
        )
