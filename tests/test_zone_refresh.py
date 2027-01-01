"""Cross-check both seller CLI observations against the final domestic guest carts."""

import json
import unittest
from collections import Counter
from hashlib import sha256
from itertools import product
from statistics import median

from tests.test_zone import DURATION, NORMAL, ORDER, PRICES, ROOT, row, valid, view

PIN = "95f6b90c29c3134e7c6f21325ebcc361190981c33a2c67c7b1ff877dac8e7911"
# Common rate; exceptional rate on the first read, second read, then in the cart.
CASES = {
    "down": (3000, 6000, 3000, 3000),
    "up": (6000, 3000, 6000, 6000),
    "same": (3000, 6000, 6000, 6000),
    "laterDown": (3000, 6000, 6000, 3000),
    "laterUp": (6000, 3000, 3000, 6000),
}
WHEN = ("first", "checked")
FORMATS = ("html", "json")
PATHS = list(product(WHEN, FORMATS))


def rule(n):
    return {"fee": n, "threshold": 100000}


def policy(name, stage):
    values = CASES[name]
    return {"default": rule(values[0]), "63122": rule(values[stage])}


def public(name, stage, stamp, deadline):
    fees = CASES[name]
    rates = [["63122", fees[stage], 100000], ["default", fees[0], 100000]]
    items = [[s, str(n)] for s, n in PRICES.items()]
    doc = ["zone-1", ["shop", "KR", "KRW", "winter"], 1, stamp, deadline, items, rates]
    lines = [
        f"zone-1 shop KR KRW winter step 1 at {stamp} before {deadline}",
        "SKU Unit",
    ]
    lines.extend(" ".join(r) for r in items)
    lines.append("Postcode Fee FreeFrom")
    lines.extend(" ".join(map(str, r)) for r in rates)
    return {
        "html": "<pre>" + "<br>".join(lines) + "</pre>",
        "json": json.dumps(doc, separators=(",", ":")),
    }


def preferred(name, stage):
    zone = policy(name, stage)["63122"]
    return next(s for s in ORDER if valid(row(s, zone)))


def span(samples):
    return len(samples), min(samples), median(samples), max(samples)


class ZoneRefresh(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = (ROOT / "results/measured/zone-refresh.json").read_bytes()
        cls.digest = sha256(raw).hexdigest()
        cls.data = json.loads(raw)

    def cases(self):
        for i, store in enumerate(self.data["stores"]):
            for name, c in store["cases"].items():
                yield i, name, c

    def trials(self):
        for i, name, c in self.cases():
            for r in c["screens"]:
                yield i, name, c, r

    def test_pinned_plan_and_paired_order(self):
        self.assertEqual(self.digest, PIN)
        plan = (ROOT / "research/zone-refresh-plan.ko.md").read_bytes()
        self.assertEqual(self.data["plan"], sha256(plan).hexdigest())
        first, second = self.data["stores"]
        self.assertEqual(first["versions"], second["versions"])
        self.assertEqual(first["browser"], second["browser"])
        self.assertEqual(first["versions"]["wordpress"], "7.2")
        self.assertEqual(first["versions"]["woocommerce"], "11.4.1")
        self.assertEqual(first["versions"]["timezone"], "Asia/Seoul")
        for i, shop in enumerate((first, second)):
            self.assertEqual(shop["orders"], 0)
            self.assertIs(shop["reverse"], bool(i))
            self.assertEqual(
                list(shop["cases"]), list(CASES)[::-1] if i else list(CASES)
            )
        last = 0
        for i, _, c in self.cases():
            self.assertLess(last, c["registered"])
            last = c["end"]
            self.assertEqual(c["end"], (c["registered"] // 1000 + 10) * 1000)
            self.assertEqual(c["at"], c["end"] - DURATION)
            order = [(r["when"], r["id"]) for r in c["screens"]]
            self.assertEqual(order, PATHS[::-1] if i else PATHS)
            self.assertCountEqual(c["carts"], [when + "-" + fmt for when, fmt in PATHS])

    def test_both_cli_outputs_before_release_share_the_deadline(self):
        for i, name, c in self.cases():
            self.assertEqual(list(c["publications"]), list(WHEN))
            prev = c["registered"]
            for stage, when in enumerate(WHEN, 1):
                with self.subTest(store=i, case=name, when=when):
                    p = c["publications"][when]
                    stamp = json.loads(p["docs"]["json"])[3]
                    self.assertTrue(
                        prev
                        < p["start"]
                        <= stamp
                        < p["finish"]
                        < c["ready"]
                        < c["at"] - 400
                    )
                    self.assertEqual(p["docs"], public(name, stage, stamp, c["end"]))
                    self.assertLess(c["end"] - stamp, 10000)
                    prev = p["finish"]
            self.assertEqual(
                c["initial"], {"products": view(False), "zones": policy(name, 1)}
            )
            self.assertEqual(c["changed"], policy(name, 2))
            self.assertEqual(c["current"], policy(name, 3))
            self.assertEqual(c["original"], NORMAL)
            self.assertEqual(c["after"], NORMAL)
            self.assertEqual(
                c["truth"], [row(s, policy(name, 3)["63122"]) for s in PRICES]
            )

    def test_one_authorized_check_after_save_and_exact_basket(self):
        for i, name, c, r in self.trials():
            when, fmt = r["when"], r["id"]
            with self.subTest(store=i, case=name, when=when, fmt=fmt):
                self.assertEqual(r["postcode"], "63122")
                self.assertIs(r["replayed"], True)
                now = r["state"][2]
                self.assertEqual(r["state"], [1, c["end"], now, 1, True])
                self.assertIs(r["state"][-1], True)
                self.assertTrue(
                    c["at"] <= r["started"] <= r["received"] <= now <= r["savedAt"]
                )
                check = r["check"]
                requested, returned, rows = c["carts"][when + "-" + fmt]
                self.assertTrue(
                    r["savedAt"]
                    <= check["at"]
                    <= requested
                    < returned
                    <= check["finished"]
                    < c["end"] - 60
                )
                sku = preferred(name, WHEN.index(when) + 1)
                self.assertEqual(check["items"], [sku])
                self.assertEqual(rows, [row(sku, policy(name, 3)["63122"])])
                self.assertEqual(
                    rows, [entry for entry in c["truth"] if entry[0] == sku]
                )

    def test_late_edit_can_change_the_price_or_prevent_display(self):
        for i, name, c, r in self.trials():
            when, fmt = r["when"], r["id"]
            with self.subTest(store=i, case=name, when=when, fmt=fmt):
                s = r["screen"]
                end = c["end"]
                gap = s["maxGap"]
                self.assertTrue(0 <= s["first"] <= gap)
                self.assertTrue(DURATION + 120 <= s["last"] <= s["frames"] * gap)
                self.assertTrue(DURATION - 60 <= s["cleared"] < DURATION)
                self.assertEqual((s["late"], s["remaining"]), (0, 0))
                sku = preferred(name, WHEN.index(when) + 1)
                actual = row(sku, policy(name, 3)["63122"])
                n = r["display"]
                if not valid(actual):
                    self.assertEqual((n, s["writes"], s["runs"]), (None, [], []))
                    continue
                _, price, total, fee = actual
                self.assertEqual(
                    n,
                    {
                        "item": sku,
                        "price": price,
                        "total": total,
                        "shipping": fee,
                        "step": 1,
                        "localId": "my-one",
                        "before": end,
                        "at": n["at"],
                    },
                )
                [(item, value, stamp)] = s["writes"]
                [(seen, amount, a, b, frames)] = s["runs"]
                self.assertEqual((item, value), (sku, f"{int(total):,}원"))
                self.assertEqual((seen, amount), (item, value))
                self.assertTrue(
                    r["check"]["finished"] <= n["at"] <= c["at"] + stamp < end - 60
                )
                self.assertTrue(stamp <= a <= b <= s["cleared"])
                self.assertTrue(1 <= frames <= s["frames"])
                self.assertLessEqual(a - stamp, gap + 1)
                self.assertLessEqual(s["cleared"] - b, gap + 1)
                self.assertLessEqual(b - a, (frames - 1) * gap)

    def test_fixed_preference_hits_and_misses_for_each_format(self):
        for cut in (0, 200, 500):
            counts = {path: Counter() for path in PATHS}
            for _, _, c, r in self.trials():
                by_id = {item[0]: item for item in c["truth"]}
                choice = next(key for key in ORDER if valid(by_id[key]))
                timed = [
                    item
                    for item, _, first, last, n in r["screen"]["runs"]
                    if n >= 1 and 0 <= first <= last < DURATION and last - first >= cut
                ]
                self.assertLessEqual(len(timed), 1)
                result = (
                    "missing" if not timed else "top" if timed[0] == choice else "lower"
                )
                counts[r["when"], r["id"]][result] += 1
            for fmt in FORMATS:
                self.assertEqual(
                    counts["first", fmt], {"top": 2, "lower": 4, "missing": 4}
                )
                self.assertEqual(
                    counts["checked", fmt], {"top": 6, "lower": 2, "missing": 2}
                )

    def test_first_and_second_cli_costs_are_outside_the_display_window(self):
        expected = {
            "first": ((10, 700, 713.5, 781), (10, 5168, 5216, 5849), 4453),
            "checked": ((10, 691, 717.5, 750), (10, 4273, 4354, 5000), 3566),
        }
        for when, (latency, age, headroom) in expected.items():
            cases = [c for _, _, c in self.cases()]
            commands = [c["publications"][when] for c in cases]
            durations = [p["finish"] - p["start"] for p in commands]
            # The seller timestamps the document before spawning WP-CLI.
            ages = [
                c["at"] - json.loads(p["docs"]["json"])[3]
                for c, p in zip(cases, commands)
            ]
            ahead = [c["at"] - p["finish"] for c, p in zip(cases, commands)]
            self.assertEqual(span(durations), latency)
            self.assertEqual(span(ages), age)
            self.assertEqual(min(ahead), headroom)
            sizes = {
                f: sum(len(p["docs"][f].encode("ascii")) for p in commands)
                for f in FORMATS
            }
            self.assertEqual(sizes, {"html": 2220, "json": 1940})

    def test_cart_completion_and_continuous_visibility(self):
        latencies = {k: [] for k in WHEN}
        widths = []
        for _, _, c, r in self.trials():
            latencies[r["when"]].append(r["check"]["finished"] - c["at"])
            widths.extend(b - a for _, _, a, b, _ in r["screen"]["runs"])
        self.assertEqual(span(latencies["first"]), (20, 226, 264.5, 332))
        self.assertEqual(span(latencies["checked"]), (20, 240, 276, 331))
        self.assertEqual((len(widths), min(widths), max(widths)), (28, 3127, 3184))
