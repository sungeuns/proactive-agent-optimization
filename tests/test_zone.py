"""Reconstruct the fixed-priority experiment without the publisher or the agent."""

import json
import unittest
from collections import Counter
from hashlib import sha256
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIN = "2b5115d05ed7bfcc563d82125617e3065e08fb5940b048f2cb365ce215999912"
CODES = ("04524", "63122")
METHODS = {
    "prefer": "price",
    "cheap": "price",
    "flat": "flat",
    "html": "html",
    "json": "json",
    "all": "price",
}
# Default fee, exceptional published fee, exceptional final fee, exceptional minimum.
CASES = {
    "same": (3000, 3000, 3000, 100000),
    "high": (3000, 6000, 6000, 100000),
    "low": (6000, 3000, 3000, 100000),
    "free": (6000, 6000, 6000, 97000),
    "excluded": (3000, 6001, 6001, 100000),
    "only": (6001, 6000, 6000, 100000),
    "down": (3000, 6000, 3000, 100000),
    "up": (6000, 3000, 6000, 100000),
}
PRICES = {"A0": 97000, "A1": 96000, "A2": 95000, "A3": 97000, "A4": 98000}
ORDER = ("A4", "A0", "A1", "A3", "A2")
NORMAL = [[sku, "110000", "110000", "0"] for sku in PRICES]
DURATION = 3500


def zones(name, *, final):
    base, old, new, limit = CASES[name]
    return {
        "default": {"fee": base, "threshold": 100000},
        "63122": {"fee": new if final else old, "threshold": limit},
    }


def row(sku, rule):
    p = PRICES[sku]
    charge = 0 if p >= rule["threshold"] else rule["fee"]
    return [sku, str(p), str(p + charge), str(charge)]


def valid(entry):
    _, price, total, fee = entry
    return int(price) <= 98000 and int(total) <= 101000 and int(fee) <= 6000


def candidates(name, code, method):
    if method == "all":
        return list(ORDER)
    if method == "prefer":
        return [ORDER[0]]
    if method == "cheap":
        return [min(ORDER, key=PRICES.get)]
    quote = zones(name, final=False)
    rule = quote.get(code, quote["default"]) if method != "flat" else quote["default"]
    return [sku for sku in ORDER if valid(row(sku, rule))][:1]


def truth(name, code):
    rules = zones(name, final=True)
    return {sku: row(sku, rules.get(code, rules["default"])) for sku in PRICES}


def expected_docs(name, at, end):
    base, extra, _, floor = CASES[name]
    lines = [f"zone-1 shop KR KRW winter step 1 at {at} before {end}", "SKU Unit"]
    lines += [f"{s} {price}" for s, price in PRICES.items()]
    fees = [["63122", extra, floor], ["default", base, 100000]]

    def html(n):
        rates = (
            []
            if n == 0
            else ["Postcode Fee FreeFrom", *[" ".join(map(str, f)) for f in fees[-n:]]]
        )
        return "<pre>" + "<br>".join(lines + rates) + "</pre>"

    doc = [
        "zone-1",
        ["shop", "KR", "KRW", "winter"],
        1,
        at,
        end,
        [[s, str(p)] for s, p in PRICES.items()],
        fees,
    ]
    return {
        "price": html(0),
        "flat": html(1),
        "html": html(2),
        "json": json.dumps(doc, separators=(",", ":")),
    }


def view(sale):
    return [
        {
            "id": i + 10,
            "type": "simple",
            "sku": sku,
            "on_sale": sale,
            "prices": {
                "price": str(p if sale else 110000),
                "regular_price": "110000",
                "sale_price": str(p if sale else 110000),
                "price_range": None,
                "currency_code": "KRW",
                "currency_symbol": "₩",
                "currency_minor_unit": 0,
                "currency_decimal_separator": ".",
                "currency_thousand_separator": ",",
                "currency_prefix": "",
                "currency_suffix": "₩",
            },
            "has_options": False,
            "is_purchasable": True,
            "is_in_stock": True,
            "is_on_backorder": False,
        }
        for i, (sku, p) in enumerate(PRICES.items())
    ]


class Zone(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = (ROOT / "results/measured/zone.json").read_bytes()
        cls.data = json.loads(raw)
        cls.digest = sha256(raw).hexdigest()

    def scenes(self):
        for i, shop in enumerate(self.data["stores"]):
            for name, c in shop["cases"].items():
                yield i, name, c

    def trials(self):
        for i, name, c in self.scenes():
            for t in c["screens"]:
                yield i, name, c, t

    def test_pinned_plan_and_seller_sequence(self):
        self.assertEqual(self.digest, PIN)
        plan = (ROOT / "research/zone-plan.ko.md").read_bytes()
        self.assertEqual(self.data["plan"], sha256(plan).hexdigest())
        first, second = self.data["stores"]
        self.assertEqual(first["browser"], second["browser"])
        self.assertEqual(first["versions"], second["versions"])
        self.assertEqual(first["versions"]["wordpress"], "7.2")
        self.assertEqual(first["versions"]["woocommerce"], "11.4.1")
        self.assertEqual(first["versions"]["timezone"], "Asia/Seoul")
        for i, store in enumerate((first, second)):
            self.assertEqual(store["orders"], 0)
            self.assertIs(store["reverse"], bool(i))
            self.assertEqual(
                list(store["cases"]), list(CASES)[::-1] if i else list(CASES)
            )
        previous = 0
        for i, name, c in self.scenes():
            self.assertEqual(c["end"], (c["registered"] // 1000 + 9) * 1000)
            self.assertEqual(c["end"] - c["at"], DURATION)
            self.assertTrue(
                previous
                < c["registered"]
                < c["exportAt"]
                < c["exported"]
                < c["ready"]
                < c["at"] - 400
            )
            self.assertEqual(c["opened"], {"until": c["end"], "count": 25})
            self.assertEqual(c["closed"], c["opened"])
            previous = c["end"]
            paths = list(product(CODES, METHODS))
            self.assertEqual(
                [(t["postcode"], t["id"]) for t in c["screens"]],
                paths[::-1] if i else paths,
            )

    def test_store_sources_restoration_and_independent_carts(self):
        for i, name, c in self.scenes():
            with self.subTest(shop=i, case=name):
                for field in ("initial", "live"):
                    self.assertEqual(
                        c[field],
                        {
                            "products": view(field == "live"),
                            "zones": zones(name, final=False),
                        },
                    )
                self.assertEqual(c["current"], zones(name, final=True))
                self.assertEqual(c["original"], dict.fromkeys(CODES, NORMAL))
                self.assertEqual(c["after"], c["original"])
                self.assertEqual(
                    c["truth"], {pc: list(truth(name, pc).values()) for pc in CODES}
                )

    def test_shared_public_files_sizes_and_read_paths(self):
        for i, name, c in self.scenes():
            with self.subTest(shop=i, case=name):
                expected = expected_docs(name, c["at"], c["end"])
                self.assertEqual(c["docs"], expected)
                paths = ["/" + v for v in METHODS.values()] * 2
                self.assertCountEqual(c["paths"], paths)
                self.assertEqual(set(c["sizes"]), set(expected))
                for form, body in expected.items():
                    size, gzip = c["sizes"][form]
                    self.assertEqual(size, len(body.encode("ascii")))
                    self.assertTrue(0 < gzip < size)

    def test_payload_bytes_before_and_after_compression(self):
        # Per public format, before any per-reader fan-out or HTTP overhead.
        expected = {"price": 2448, "flat": 3216, "html": 3550, "json": 3102}
        actual = Counter()
        compressed = Counter()
        for _, _, c in self.scenes():
            for fmt, (raw, gzip) in c["sizes"].items():
                actual[fmt] += raw
                compressed[fmt] += gzip
        self.assertEqual(actual, expected)
        # Each archived document independently recompressed with Node 24.19.0.
        self.assertEqual(
            compressed, {"price": 2078, "flat": 2553, "html": 2650, "json": 2228}
        )

    def test_observed_cart_calls_and_continuous_exposure(self):
        # No explicit cancellation signal was injected in this experiment.
        # Reconstruct successful calls separately from single-item quotes.
        latencies, spans = [], []
        quotes = 0
        for _, _, c, t in self.trials():
            if t["check"]:
                latencies.append(t["check"]["finished"] - c["at"])
                quotes += len(t["check"]["items"])
            for _, _, start, end, _ in t["screen"]["runs"]:
                spans.append(end - start)
        self.assertEqual(
            (len(latencies), quotes, min(latencies), max(latencies)),
            (180, 308, 265, 844),
        )
        self.assertEqual((len(spans), min(spans), max(spans)), (148, 2583, 3166))

    def test_private_cart_selection_identity_and_saved_budget(self):
        for i, name, c in self.scenes():
            self.assertCountEqual(
                c["carts"],
                [
                    f"{pc}-{m}"
                    for pc, m in product(CODES, METHODS)
                    if candidates(name, pc, m)
                ],
            )
        for i, name, c, t in self.trials():
            pc, m = t["postcode"], t["id"]
            with self.subTest(shop=i, case=name, postcode=pc, method=m):
                todo = candidates(name, pc, m)
                _, _, now, _, _ = t["state"]
                self.assertIs(t["replayed"], True)
                self.assertEqual(t["state"], [1, c["end"], now, len(todo), bool(todo)])
                self.assertIs(t["state"][-1], bool(todo))
                self.assertTrue(
                    c["at"]
                    <= t["started"]
                    <= t["received"]
                    <= now
                    <= t["savedAt"]
                    < c["end"] - 50
                )
                if not todo:
                    self.assertIsNone(t["check"])
                    self.assertIsNone(t["display"])
                    continue
                check = t["check"]
                self.assertEqual(check["items"], todo)
                start, finish, receipt = c["carts"][pc + "-" + m]
                self.assertTrue(
                    t["savedAt"]
                    <= check["at"]
                    <= start
                    < finish
                    <= check["finished"]
                    < c["end"]
                )
                self.assertLess(check["at"], c["end"] - 50)
                self.assertEqual(receipt, [truth(name, pc)[sku] for sku in todo])
                self.assertEqual(len(todo), 5 if m == "all" else 1)

    def test_confirmation_and_single_visible_amount_before_expiry(self):
        for i, name, c, t in self.trials():
            pc, m = t["postcode"], t["id"]
            with self.subTest(shop=i, case=name, postcode=pc, method=m):
                cart = truth(name, pc)
                good = [cart[s] for s in candidates(name, pc, m) if valid(cart[s])]
                n = t["display"]
                screen = t["screen"]
                gap = screen["maxGap"]
                self.assertTrue(0 <= screen["first"] <= gap)
                self.assertTrue(
                    DURATION + 120 <= screen["last"] <= screen["frames"] * gap
                )
                self.assertTrue(DURATION - 60 <= screen["cleared"] < DURATION)
                self.assertEqual((screen["late"], screen["remaining"]), (0, 0))
                if not good:
                    self.assertEqual(
                        (n, screen["writes"], screen["runs"]), (None, [], [])
                    )
                    continue
                item, price, total, shipping = good[0]
                self.assertEqual(
                    n,
                    {
                        "item": item,
                        "price": price,
                        "total": total,
                        "shipping": shipping,
                        "step": 1,
                        "before": c["end"],
                        "localId": "my-one",
                        "at": n["at"],
                    },
                )
                self.assertTrue(t["check"]["finished"] <= n["at"] < c["end"] - 60)
                [(sku, amount, stamp)] = screen["writes"]
                [(seen, value, a, b, frames)] = screen["runs"]
                self.assertEqual((sku, amount), (item, f"{int(total):,}원"))
                self.assertEqual((seen, value), (sku, amount))
                self.assertTrue(
                    n["at"] - c["at"] <= stamp <= a <= b <= screen["cleared"]
                )
                self.assertTrue(1 <= frames <= screen["frames"])
                self.assertLessEqual(b - a, (frames - 1) * gap)
                self.assertLessEqual(a - stamp, gap + 1)
                self.assertLessEqual(screen["cleared"] - b, gap + 1)

    def test_reach_across_three_visibility_thresholds_and_budget_cost(self):
        # Ordered as top choice, lower choice, missed choice, ineligible, guest carts.
        expected = {
            "04524": [
                (8, 0, 6, 2, 16),
                (6, 8, 0, 2, 16),
                (14, 0, 0, 2, 14),
                (14, 0, 0, 2, 14),
                (14, 0, 0, 2, 14),
                (14, 0, 0, 2, 80),
            ],
            "63122": [
                (8, 0, 6, 2, 16),
                (6, 8, 0, 2, 16),
                (6, 4, 4, 2, 14),
                (10, 2, 2, 2, 14),
                (10, 2, 2, 2, 14),
                (14, 0, 0, 2, 80),
            ],
        }
        for cut in (0, 200, 500):
            records = {k: Counter() for k in product(CODES, METHODS)}
            for _, _, c, t in self.trials():
                pc, m = t["postcode"], t["id"]
                record = records[(pc, m)]
                record["cost"] += len((t["check"] or {}).get("items", []))
                rows = {r[0]: r for r in c["truth"][pc]}
                eligible = [s for s in ORDER if valid(rows[s])]
                actual = [
                    sku
                    for sku, _, a, b, n in t["screen"]["runs"]
                    if n >= 1 and 0 <= a <= b < DURATION and b - a >= cut
                ]
                if not eligible:
                    self.assertEqual(actual, [])
                    record["no"] += 1
                elif not actual:
                    record["miss"] += 1
                else:
                    self.assertIn(actual[0], eligible)
                    record["top" if actual[0] == eligible[0] else "lower"] += 1
            for pc in CODES:
                self.assertEqual(
                    [
                        tuple(
                            records[(pc, m)][k]
                            for k in ("top", "lower", "miss", "no", "cost")
                        )
                        for m in METHODS
                    ],
                    expected[pc],
                )
