"""Recompute the two-store shipping experiment from the archived observations."""

import json
import unittest
from collections import Counter
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATHS = ["base", "device", "seller", "both"]
# In plan order: fees at preparation, recheck and checkout, eligible count,
# selected counts without/with seller recheck, and visible counts in PATHS order.
CASES = {
    "same": ((3000, 3000, 3000), 25, (25, 25), [25, 25, 25, 25]),
    "rise": ((3000, 6000, 6000), 5, (25, 5), [0, 5, 5, 5]),
    "riseHTML": ((3000, 6000, 6000), 5, (25, 5), [0, 5, 5, 5]),
    "fall": ((6000, 3000, 3000), 25, (5, 25), [0, 5, 25, 25]),
    "fallHTML": ((6000, 3000, 3000), 25, (5, 25), [0, 5, 25, 25]),
    "edge": ((6001, 6000, 6000), 5, (0, 5), [0, 0, 5, 5]),
    "free": ((6000, 6000, 6000), 20, (5, 20), [5, 5, 20, 20]),
    "twice": ((3000, 6000, 4000), 20, (25, 5), [0, 20, 0, 5]),
    "over": ((3000, 6001, 6001), 0, (25, 0), [0, 0, 0, 0]),
}
SKUS = [p + str(i) for p, n in [("A", 5), ("B", 5), ("C", 15)] for i in range(n)]
PRICES = dict(zip(SKUS, [97000, 96000, 95000, 97000, 98000] * 5, strict=True))
NORMAL = [[s, "110000", "110000", "0"] for s in SKUS]
# Recompressed independently using Node 24.19.0 gzipSync. Python zlib gave
# up to two bytes of difference. Each pair is in original/revised order.
GZIP = {
    "same": ((181, 181), (181, 181)),
    "rise": ((181, 179), (181, 178)),
    "riseHTML": ((209, 208), (207, 208)),
    "fall": ((178, 181), (179, 181)),
    "fallHTML": ((208, 208), (207, 207)),
    "edge": ((179, 178), (179, 178)),
    "free": ((179, 181), (178, 179)),
    "twice": ((180, 177), (181, 178)),
    "over": ((181, 179), (181, 179)),
}


def compact(data):
    return json.dumps(data, separators=(",", ":"))


def rules(name):
    return [
        {"fee": fee, "threshold": 97000 if name == "free" and i else 100000}
        for i, fee in enumerate(CASES[name][0])
    ]


def quote(rule):
    rows = []
    for sku, unit in PRICES.items():
        shipping = 0 if unit >= rule["threshold"] else rule["fee"]
        rows.append([sku, str(unit), str(unit + shipping), str(shipping)])
    return rows


def packet(name, start, end, rule):
    rows = [row[:3] for row in quote(rule)]
    if name.endswith("HTML"):
        header = (
            f"meter-1 shop KR KRW winter from 0 step 1 at {start} before {end} depth 2"
        )
        body = "<br>".join(" ".join(row) for row in rows)
        return f"<pre>{header}<br>SKU Unit Delivered<br>{body}</pre>"
    scope = ["shop", "KR", "KRW", "winter"]
    return compact(["meter-1", scope, 0, 1, start, end, 2, rows])


def affordable(rows):
    return {
        sku: total
        for sku, unit, total, _ in rows
        if int(unit) <= 98000 and int(total) <= 101000
    }


def wire(items, rows, start):
    # Same-width nonce and timestamp. The HTTP/1.1 headers have fixed lengths
    # except for Content-Length (as reconstructed in test_fold.traffic).
    key = "x" * 22
    sent = len(compact(["cart-fee-1", key, items]))
    received = len(compact(["cart-fee-1", key, start, rows]))
    return {
        "count": len(items),
        "reuse": False,
        "sent": sent,
        "received": received,
        "request": 122 + len(str(sent)) + sent,
        "response": 187 + len(str(received)) + received,
    }


class Fare(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = (ROOT / "results/measured/fare.json").read_bytes()
        cls.digest = sha256(raw).hexdigest()
        cls.data = json.loads(raw)

    def trials(self):
        for i, store in enumerate(self.data["stores"]):
            for name, c in store["cases"].items():
                for r in c["results"]:
                    yield i, name, c, r

    def test_capture_plan_order_and_schedule(self):
        self.assertEqual(
            self.digest,
            "fe4639608fd3c60ad8c6ef8e1ce4bea5fcb1e6b3cc03333ed37430ce59c7155f",
        )
        plan = (ROOT / "research/fare-plan.ko.md").read_bytes()
        self.assertEqual(self.data["plan"], sha256(plan).hexdigest())
        first, second = self.data["stores"]
        self.assertEqual(first["versions"], second["versions"])
        self.assertEqual(first["chromium"], second["chromium"])
        self.assertEqual(first["versions"]["wordpress"], "7.2")
        self.assertEqual(first["versions"]["woocommerce"], "11.4.1")
        self.assertEqual(first["versions"]["timezone"], "Asia/Seoul")
        previous = 0
        for i, store in enumerate((first, second)):
            self.assertIs(store["reverse"], bool(i))
            self.assertEqual(store["orders"], 0)
            self.assertEqual(
                list(store["cases"]), list(CASES)[::-1] if i else list(CASES)
            )
            order = PATHS[::-1] if i else PATHS
            for name, c in store["cases"].items():
                self.assertEqual([r["id"] for r in c["results"]], order)
                self.assertEqual(
                    list(c["carts"]), [r["id"] for r in c["results"] if r["checks"]]
                )
                start, end = c["start"], c["end"]
                self.assertEqual(end, (c["registered"] // 1000 + 9) * 1000)
                self.assertEqual(end - start, 2000)
                self.assertTrue(
                    previous
                    < c["registered"]
                    < c["prepared"]
                    < c["confirmed"]
                    < c["ready"]
                    < start - 350
                )
                self.assertEqual(c["opened"], {"until": end, "count": 25})
                self.assertEqual(c["closed"], c["opened"])
                self.assertGreaterEqual(c["late"], end + 120)
                previous = c["late"]
                self.assertEqual(c["original"], NORMAL)
                self.assertEqual(c["after"], NORMAL)
                self.assertEqual(c["rules"], rules(name))
                self.assertEqual(c["truth"], quote(rules(name)[2]))

    def test_prepublication_reads_and_complete_public_packets(self):
        for i, store in enumerate(self.data["stores"]):
            for ix, (name, c) in enumerate(store["cases"].items()):
                before, checked, _ = rules(name)
                times = c["times"]
                self.assertEqual(
                    list(times), ["full", "rule"] if (ix + i) % 2 else ["rule", "full"]
                )
                full, full_bytes = times["full"]
                rule, rule_bytes = times["rule"]
                self.assertGreater(min(rule, full), 0)
                self.assertLessEqual(full + rule, c["confirmed"] - c["prepared"] + 1)
                self.assertEqual(rule_bytes, len(compact(checked)) + 1)
                # The capture retains sizes, not WP-CLI's full product array.
                self.assertEqual(full_bytes - rule_bytes, 10293)
                self.assertEqual(
                    c["packets"],
                    [packet(name, c["start"], c["end"], p) for p in (before, checked)],
                )
                for r in c["results"]:
                    self.assertIs(r["fold"], True)
                    self.assertEqual(
                        r["publication"], "plain" if name.endswith("HTML") else "json"
                    )
                    seller = r["id"] in ("seller", "both")
                    self.assertEqual(
                        r["bytes"], len(c["packets"][seller].encode("ascii"))
                    )
                    self.assertEqual(r["gzip"], GZIP[name][i][seller])
                    self.assertEqual(r["lag"], 0)
                    self.assertTrue(0 <= r["sent"] < 2000)

    def test_one_reserved_cart_per_selected_item_and_four_column_receipt(self):
        for i, name, c, r in self.trials():
            path = r["id"]
            with self.subTest(store=i, case=name, path=path):
                seller = path in ("seller", "both")
                items = list(affordable(quote(rules(name)[seller])))
                self.assertEqual(len(items), CASES[name][2][seller])
                saved, closed = r["saves"][0]
                self.assertEqual(closed, 0)
                self.assertTrue(r["sent"] <= saved < 2000)
                # The feed sends its final chunk only when unselected watches remain.
                self.assertEqual(
                    r["publicHttp"], r["bytes"] + 745 + (38 if len(items) < 25 else 0)
                )
                self.assertEqual(
                    len(r["saves"]), 1 + len(r["calls"]) + (len(items) < 25)
                )
                if len(items) < 25:
                    stopped, count = r["saves"][-1]
                    self.assertTrue(2000 <= stopped <= c["late"] - c["start"])
                    self.assertEqual(count, 25)
                if not items:
                    self.assertNotIn(path, c["carts"])
                    self.assertEqual((r["checks"], r["wire"], r["calls"]), ([], [], []))
                    continue
                (check,) = r["checks"]
                self.assertEqual(check["items"], items)
                requested, finished, rows = c["carts"][path]
                self.assertTrue(saved <= check["at"] < 1950)
                self.assertTrue(
                    c["start"] + check["at"] <= requested < finished < c["end"]
                )
                self.assertEqual(rows, [row for row in c["truth"] if row[0] in items])
                self.assertEqual(r["wire"], [wire(items, rows, c["start"])])

    def test_approved_shipping_bound_and_commit_before_display(self):
        for i, name, c, r in self.trials():
            path = r["id"]
            with self.subTest(store=i, case=name, path=path):
                device = path in ("device", "both")
                published = affordable(quote(rules(name)[path in ("seller", "both")]))
                eligible = affordable(c["truth"])
                expected = []
                for sku, price, total, fee in c["truth"]:
                    if sku not in published or sku not in eligible:
                        continue
                    if device and int(fee) <= 6000:
                        expected.append([sku, price, total, published[sku], fee])
                    elif not device and published[sku] == total:
                        expected.append([sku, price, total, None, None])
                self.assertEqual(r["display"], expected)
                if not expected:
                    self.assertEqual(r["calls"], [])
                    continue
                (call,) = r["calls"]
                self.assertEqual(call["items"], [row[0] for row in expected])
                saved, closed = r["saves"][1]
                self.assertEqual(closed, len(expected))
                finished = c["carts"][path][1] - c["start"]
                self.assertTrue(finished <= saved <= call["at"] <= call["ready"] < 2000)

    def test_visible_totals_expiry_and_missed_items_at_each_duration(self):
        for i, name, c, r in self.trials():
            path = r["id"]
            with self.subTest(store=i, case=name, path=path):
                eligible = affordable(c["truth"])
                self.assertEqual(len(eligible), CASES[name][1])
                screen = r["screen"]
                gap = screen["maxGap"]
                self.assertTrue(0 <= screen["first"] <= gap <= 30)
                self.assertTrue(2120 <= screen["last"] <= c["late"] - c["start"])
                self.assertLessEqual(screen["last"], screen["frames"] * gap)
                self.assertTrue(1940 <= screen["cleared"] < 2000)
                self.assertEqual((screen["late"], screen["remaining"]), (0, 0))
                shown = [row[0] for row in r["display"]]
                self.assertEqual([w[0] for w in screen["writes"]], shown)
                self.assertEqual([run[0] for run in screen["runs"]], shown)
                for write, run in zip(screen["writes"], screen["runs"], strict=True):
                    sku, value, first, last, frames = run
                    self.assertEqual(value, f"{int(eligible[sku]):,}원")
                    self.assertEqual(write[:2], [sku, value])
                    self.assertTrue(
                        r["calls"][0]["ready"]
                        <= write[2]
                        <= first
                        <= last
                        <= screen["cleared"]
                    )
                    self.assertTrue(1 <= frames <= screen["frames"])
                    self.assertLessEqual(last - first, (frames - 1) * gap)
                    self.assertLessEqual(first - write[2], gap + 1)
                    self.assertLessEqual(screen["cleared"] - last, gap + 1)
                target = CASES[name][3][PATHS.index(path)]
                for duration in (0, 200, 500):
                    hits = {
                        sku
                        for sku, _, a, b, n in screen["runs"]
                        if n >= 1 and b - a >= duration
                    }
                    self.assertEqual(len(hits), target)
                    self.assertEqual(len(set(eligible) - hits), len(eligible) - target)

    def test_where_affordable_offers_were_lost(self):
        # Compare like subscriptions across stores. Do not pool devices into
        # one denominator or assign a success rate to the all-over-limit case.
        totals = {path: Counter() for path in PATHS}
        for _, _, c, r in self.trials():
            eligible = set(affordable(c["truth"]))
            checked = {sku for check in r["checks"] for sku in check["items"]}
            notified = {sku for call in r["calls"] for sku in call["items"]}
            visible = {
                sku
                for sku, _, a, b, n in r["screen"]["runs"]
                if 0 <= a <= b < 2000 and n > 1 and b - a >= 200
            }
            self.assertTrue(visible <= notified <= (checked & eligible))
            totals[r["id"]].update(
                carts=len(checked),
                eligible=len(eligible),
                filtered=len(eligible - checked),
                withheld=len((checked & eligible) - notified),
                unseen=len(notified - visible),
                visible=len(visible),
            )
        expected = {
            "base": (280, 120, 80, 60),
            "device": (280, 120, 0, 140),
            "seller": (230, 30, 10, 220),
            "both": (230, 30, 0, 230),
        }
        for path, (carts, filtered, withheld, visible) in expected.items():
            self.assertEqual(
                totals[path],
                {
                    "carts": carts,
                    "eligible": 260,
                    "filtered": filtered,
                    "withheld": withheld,
                    "unseen": 0,
                    "visible": visible,
                },
            )
