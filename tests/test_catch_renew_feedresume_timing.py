"""Independent re-score of 30 local FeedResume recordings, without invoking the lab."""

import hashlib
import json
import random
import re
import unittest
from pathlib import Path

DATA = (
    Path(__file__).resolve().parents[1] / "results/measured/catch-renew-feedresume.json"
)
CUTS = ["read", "staged", "saved", "painted", "settled"]
ROUTES = {
    "same": [5],
    "lower": [9],
    "inside": [6, 5],
    "end": [0],
    "return": [0, 5],
    "other": [0, 9],
}
ARMS = ["scan", "latest", "price", "commit", "retry", "screen"]


class FeedResumeTiming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = DATA.read_bytes()
        if (
            hashlib.sha256(raw).hexdigest()
            != "6969d9ee73d32df7622f3713d5d51d3bf9c4619835bc5289d27eeb7a1338204a"
        ):
            raise ValueError("different experiment")
        data = json.loads(raw)
        cls.rows = data["trials"]
        cls.finish = data["finish"]

    def test_design(self):
        cases = [(point, path) for point in CUTS for path in ROUTES]
        random.Random(34319).shuffle(cases)
        self.assertEqual([(r["cut"], r["route"]) for r in self.rows], cases)
        for row in self.rows:
            self.assertEqual(
                [v["pct"] for v in (row["base"], row["first"], *row["middle"])],
                [0, 5, *ROUTES[row["route"]]],
            )
        self.assertEqual(self.finish["pct"], 0)

    def check_quote(self, q, pct):
        self.assertEqual(q["terms"], "guest-KRW-no-coupon-no-tax-no-shipping-v1")
        self.assertEqual(q["until"] - q["at"], 60000)
        a = 1920 * (100 - pct)
        basket = q["quote"]
        self.assertEqual(basket["price_minor"], [96000, 97000])
        self.assertEqual(basket["skus"], ["A", "B"])
        self.assertEqual(basket["lines"], [["A", 2, a], ["B", 1, 97000]])
        self.assertEqual(basket["basket_minor"], a + 97000)
        return a + 97000

    def test_shop_and_announcements(self):
        amounts = []
        last = None
        observed = 0

        def post(item):
            nonlocal last, observed
            pct = item["pct"]
            total = self.check_quote(item["q"], pct)
            self.assertLessEqual(item["start"], item["q"]["at"])
            self.assertLessEqual(item["q"]["at"], item["ready"])
            price = "₩" + format(960 * (100 - pct), ",")
            expected = (
                f"Title Range Discount QuotePulse local 2 {pct}% {price}" if pct else ""
            )
            self.assertIn(f"<p>{expected}</p>", item["page"].replace("&#8361;", "₩"))
            if amounts and amounts[-1] == total:
                self.assertIsNone(item["published"])
                return
            peaks = []
            top = total
            for rev in range(len(amounts), 0, -1):
                if amounts[rev - 1] > top:
                    top = amounts[rev - 1]
                    peaks.append([rev, top])
            amounts.append(total)
            observed += int(total <= 280000 and amounts[-2] > 280000)
            last = {
                "channel": "Demo",
                "at": item["q"]["at"],
                "amount": total,
                "peaks": peaks,
                "rev": len(amounts),
            }
            self.assertEqual(item["published"], last)

        def probe(item, pct, new):
            q = item["event"]["quote"]
            total = self.check_quote(q, pct)
            self.assertLessEqual(item["start"], q["at"])
            self.assertLessEqual(q["at"], item["ready"])
            self.assertEqual(item["scan"]["row"], last if new else None)
            self.assertEqual(
                item["scan"]["links"],
                [f"both/offer-{len(amounts)}.html"] if new else [],
            )
            article = item["event"]["article"]
            self.assertIn(f"Revision {len(amounts)} / {last['at']}", article)
            self.assertIn(f"Basket total {total} KRW", article)
            self.assertEqual(
                re.findall(r"<li>([0-9]+ / [0-9]+)</li>", article),
                [f"{r} / {v}" for r, v in last["peaks"]],
            )

        for i, row in enumerate(self.rows):
            post(row["base"])
            probe(row["setup"], 0, i > 0 and row["base"]["published"] is not None)
            post(row["first"])
            probe(row["lost"]["probe"], 5, True)
            for item in row["middle"]:
                post(item)
            probe(row["back"]["probe"], item["pct"], row["route"] != "same")
        post(self.finish)
        self.assertEqual((len(amounts), observed), (96, 40))

    def test_crash_and_boundaries(self):
        stages = ["read", "staged", "saved", "offer", "settled"]
        times = {"lost": [], "back": []}
        for i, row in enumerate(self.rows):
            first = row["first"]["published"]["rev"]
            cut = CUTS.index(row["cut"])
            start = row["base"]["start"]
            middle = row["middle"]
            next_post = (
                self.rows[i + 1]["base"] if i + 1 < len(self.rows) else self.finish
            )["start"]
            sequence = [
                start,
                row["base"]["ready"],
                row["setup"]["start"],
                row["setup"]["ready"],
                row["lost"]["start"],
                row["first"]["start"],
                row["first"]["ready"],
                row["lost"]["probe"]["start"],
                row["lost"]["done"],
            ]
            for m in middle:
                sequence.extend([m["start"], m["ready"]])
            sequence.extend([row["back"]["start"], row["back"]["done"], next_post])
            self.assertEqual(sequence, sorted(sequence))
            for key, boundary in [("lost", middle[0]["start"]), ("back", next_post)]:
                phase = row[key]
                state = phase["state"]
                self.assertEqual(state["baseline"], first - 1)
                self.assertEqual(phase["code"], -9 if key == "lost" else 0)
                view = phase["view"]
                steps = phase["timeline"]
                size = (
                    cut + 1
                    if key == "lost"
                    else (5 if "screen" in phase["cards"] else 4)
                )
                self.assertEqual([e["point"] for e in steps], stages[:size])
                clocks = [
                    phase["start"],
                    phase["probe"]["start"],
                    phase["probe"]["ready"],
                ]
                for point in steps:
                    clocks.append(point["at"])
                    if point["point"] == "offer":
                        clocks.extend([view["stamp"], view["ack"]])
                        self.assertEqual(view["foreground"], "visible")
                        self.assertLess(
                            view["stamp"],
                            min(
                                boundary,
                                phase["start"] + 1500,
                                phase["probe"]["event"]["quote"]["until"],
                            ),
                        )
                        if view["visible"]:
                            times[key].append(view["stamp"] - phase["start"])
                clocks.extend([phase["done"], boundary])
                self.assertEqual(clocks, sorted(clocks))
            lost = row["lost"]["state"]
            self.assertEqual(lost["row"]["rev"], first - int(cut < 2))
            self.assertEqual(lost["done"], first if cut == 4 else 0)
            self.assertEqual(lost["pending"] is not None, cut in (2, 3))
            self.assertIsNone(row["back"]["state"]["pending"])
        self.assertEqual(
            [(len(t), min(t), max(t)) for t in times.values()],
            [(12, 387, 504), (25, 232, 305)],
        )

    def test_exposure_by_opportunity(self):
        attempts = {a: [] for a in ARMS}
        painted = {a: [] for a in ARMS}
        opportunities = set()
        reachable = set()
        for row in self.rows:
            current = None
            for post in [row["first"], *row["middle"]]:
                if post["q"]["quote"]["basket_minor"] > 280000:
                    current = None
                elif current is None:
                    current = post["published"]["rev"]
                    opportunities.add(current)
                if post is row["first"]:
                    first = current
            for key, entry in [("lost", first), ("back", current)]:
                phase = row[key]
                cards = phase["cards"]
                view = phase["view"]
                price = phase["probe"]["event"]["quote"]["quote"]["basket_minor"]
                if entry is not None and (
                    key == "back" or row["cut"] in ("painted", "settled")
                ):
                    reachable.add(entry)
                if entry is None:
                    self.assertFalse(cards)
                for name, card in cards.items():
                    self.assertEqual(card, {"entry": entry, "amount": price})
                    attempts[name].append(entry)
                visible = dict.fromkeys(cards, price)
                repeated = "screen" in cards and entry in painted["screen"]
                if repeated:
                    del visible["screen"]
                self.assertEqual(view["visible"], visible)
                self.assertEqual(view.get("repeats", []), [entry] if repeated else [])
                self.assertEqual(
                    view.get("committed", []), [entry] if "screen" in visible else []
                )
                for name in visible:
                    painted[name].append(entry)
        self.assertEqual((len(opportunities), len(reachable)), (40, 31))
        self.assertEqual(set(painted["screen"]), reachable)
        totals = [
            (len(attempts[k]), len(painted[k]), len(set(painted[k]))) for k in ARMS
        ]
        self.assertEqual(
            totals,
            [
                (32, 32, 28),
                (37, 37, 31),
                (27, 27, 27),
                (28, 28, 28),
                (34, 34, 31),
                (34, 31, 31),
            ],
        )

    def test_decisions_and_price_comparator(self):
        """Separate the measured price flag from a hypothetical exact-price filter."""
        counterfactual = []
        for row in self.rows:
            old = row["lost"]
            back = row["back"]
            first = row["first"]["published"]["rev"]
            shown = row["cut"] in ("painted", "settled")
            self.assertEqual(set(old["cards"]), set(ARMS) if shown else set())
            if shown:
                counterfactual.append(first)
            pct = ROUTES[row["route"]][-1]
            reentry = row["route"] in ("return", "other")
            if not pct:
                self.assertEqual(back["cards"], {})
                continue
            new = first + 2 if reentry else first
            expected = {"latest"}
            if row["route"] != "same":
                expected.add("scan")
            if not shown:
                expected.add("price")
            if reentry or row["cut"] in ("read", "staged"):
                expected.add("commit")
            if reentry or row["cut"] != "settled":
                expected.update(("retry", "screen"))
            self.assertEqual(set(back["cards"]), expected)
            self.assertEqual(back["state"]["done"], new)
            if not shown or pct != 5:
                counterfactual.append(new)
        self.assertEqual((len(counterfactual), len(set(counterfactual))), (31, 29))
