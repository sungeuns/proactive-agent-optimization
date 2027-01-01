"""Validate real WatchTray trials from raw records, independently of lab scoring."""

import hashlib
import json
import random
import unittest
from collections import Counter
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results/measured/catch-renew-watchtray.json"
CUTS = ("staged", "saved", "paint", "dismiss", "retire")
ROUTES = {
    "same": [5],
    "lower": [9],
    "inside": [6, 5],
    "end": [0],
    "return": [0, 5],
    "other": [0, 9],
}


def basket(percent):
    return 97000 + 1920 * (100 - percent)


class WatchTrayTiming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(DATA.read_bytes())
        cls.rows = cls.raw["trials"]
        cls.finish = cls.raw["finish"]

    def test_design_and_display_sources(self):
        expected = [(point, path) for point in CUTS for path in ROUTES]
        random.Random(34419).shuffle(expected)
        self.assertEqual([(r["cut"], r["route"]) for r in self.rows], expected)
        for file in (
            "docs/renew-watchtray.ko.html",
            "optional/catch_renew_watchtray_screen.cjs",
            "optional/catch_renew_watchtray_worker.py",
        ):
            self.assertEqual(
                self.raw["sources"][Path(file).name],
                hashlib.sha256((ROOT / file).read_bytes()).hexdigest(),
            )
        self.assertEqual(self.finish["pct"], 0)

    def check_cart(self, q, pct):
        self.assertEqual(q["terms"], "guest-KRW-no-coupon-no-tax-no-shipping-v1")
        self.assertEqual(q["until"] - q["at"], 60000)
        cart = q["quote"]
        self.assertEqual(cart["price_minor"], [96000, 97000])
        self.assertEqual(
            cart["lines"], [["A", 2, basket(pct) - 97000], ["B", 1, 97000]]
        )
        self.assertEqual(cart["basket_minor"], basket(pct))

    def test_shop_revision_and_probes(self):
        history = []

        def post(item, pct):
            self.assertEqual(item["pct"], pct)
            self.check_cart(item["q"], pct)
            self.assertLessEqual(item["start"], item["q"]["at"])
            self.assertLessEqual(item["q"]["at"], item["ready"])
            unit = 960 * (100 - pct)
            text = (
                f"Title Range Discount QuotePulse local 2 {pct}% &#8361;{unit:,}"
                if pct
                else ""
            )
            self.assertIn("<p>" + text + "</p>", item["page"])
            if history and history[-1]["amount"] == basket(pct):
                self.assertIsNone(item["published"])
                return
            top = basket(pct)
            peaks = []
            for prior in reversed(history):
                if prior["amount"] > top:
                    top = prior["amount"]
                    peaks.append([prior["rev"], top])
            history.append(
                {
                    "rev": len(history) + 1,
                    "at": item["q"]["at"],
                    "amount": basket(pct),
                    "peaks": peaks,
                    "channel": "Demo",
                }
            )
            self.assertEqual(item["published"], history[-1])

        def probe(event, pct):
            row = history[-1]
            quote = event["event"]["quote"]
            self.check_cart(quote, pct)
            self.assertLessEqual(event["start"], quote["at"])
            self.assertLessEqual(quote["at"], event["ready"])
            self.assertIn(
                f"Revision {row['rev']} / {row['at']}", event["event"]["article"]
            )
            self.assertIn(f"Basket total {basket(pct)} KRW", event["event"]["article"])
            higher = "".join(f"<li>{r} / {v}</li>" for r, v in row["peaks"])
            self.assertIn(f"<ol>{higher}</ol>", event["event"]["article"])
            self.assertIn(
                f"/both/offer-{row['rev']}.html", [e[0] for e in event["log"]]
            )

        for row in self.rows:
            post(row["base"], 0)
            probe(row["setup"], 0)
            reg = row["registered"]
            self.assertEqual((reg["announced"], reg["dismissed"]), (0, 0))
            self.assertEqual(reg["watch"]["row"], history[-1])
            self.assertEqual(reg["watch"]["cap"], 280000)
            self.assertEqual(reg["watch"]["baseline"], len(history))
            post(row["first"], 5)
            probe(row["lost"]["probe"], 5)
            self.assertEqual(row["lost"]["probe"]["scan"]["row"], history[-1])
            for item, pct in zip(row["middle"], ROUTES[row["route"]], strict=True):
                post(item, pct)
            back = row["back"]
            if row["cut"] == "retire":
                self.assertIsNone(back["probe"])
                self.assertIsNone(back["price"])
                self.assertEqual(back["state"], {})
            else:
                probe(back["probe"], ROUTES[row["route"]][-1])
                self.assertEqual(back["state"]["watch"]["row"], history[-1])
                self.assertEqual(
                    back["probe"]["scan"]["row"],
                    None if row["route"] == "same" else history[-1],
                )
        post(self.finish, 0)
        self.assertEqual(len(history), 96)

    def screen(self, frame, status, amount=None, banner=False, action=None):
        self.assertEqual(frame["foreground"], "visible")
        self.assertEqual(frame["status"], status)
        self.assertEqual(frame["action"], action)
        self.assertEqual(frame["shown"], amount)
        self.assertEqual(frame["priceText"], f"{amount:,}원" if amount else "")
        self.assertIs(frame["banner"], banner)
        self.assertEqual(frame["alertText"], "새 할인 알림" if banner else "")

    def test_browser_worker_lifecycle(self):
        def phases(records, n=3):
            self.assertEqual(
                [s["phase"] for s in records], ["staged", "saved", "ready"][:n]
            )
            return [s["at"] for s in records]

        for i, row in enumerate(self.rows):
            cut = row["cut"]
            middle = row["middle"]
            future = self.rows[i + 1]["base"] if i + 1 < len(self.rows) else self.finish
            clocks = [
                row["base"]["ready"],
                row["setup"]["start"],
                row["setup"]["ready"],
                row["lost"]["start"],
                row["first"]["start"],
                row["first"]["ready"],
            ]
            for phase in ("lost", "back"):
                v = row[phase]
                first = phase == "lost"
                if not first:
                    for m in middle:
                        clocks.extend([m["start"], m["ready"]])
                    clocks.append(v["start"])
                self.assertEqual(v["exit"], -9 if first else 0)
                self.assertEqual(v["stop"]["signal"], "SIGKILL" if first else None)
                self.assertEqual(v["stop"]["exit"], None if first else 0)
                self.screen(v["open"]["first"], "waiting")
                clocks.extend([v["open"]["first"]["stamp"], *phases(v["status"])])
                retired = cut == "retire" and not first
                self.assertEqual(
                    v["status"][-1]["view"],
                    {"status": "retired" if retired else "waiting"},
                )
                n = CUTS.index(cut) + 1 if first and cut in CUTS[:2] else 3
                if not retired:
                    clocks.extend(
                        [
                            v["probe"]["start"],
                            v["probe"]["ready"],
                            *phases(v["price"], n),
                        ]
                    )
                if n < 3:
                    self.assertNotIn("seen", v)
                    self.assertNotIn("ack", v)
                else:
                    clocks.extend([v["seen"]["stamp"], v["ack"]])
                    self.assertLess(
                        v["ack"],
                        min(
                            v["start"] + 2000, (middle[0] if first else future)["start"]
                        ),
                    )
                    if not retired:
                        self.assertLess(v["ack"], v["probe"]["event"]["quote"]["until"])
                if first and cut in ("dismiss", "retire"):
                    self.screen(v["click"], "waiting", action=cut)
                    status = "hidden" if cut == "dismiss" else "retired"
                    self.screen(v["after"], status, action=cut)
                    self.assertEqual(v["command"][-1]["view"], {"status": status})
                    clocks.extend(
                        [
                            v["click"]["stamp"],
                            *phases(v["command"]),
                            v["after"]["stamp"],
                        ]
                    )
                else:
                    self.assertNotIn("click", v)
                clocks.extend([v["stop"]["stamp"], v["done"]])
            clocks.append(future["start"])
            self.assertEqual(clocks, sorted(clocks))

    def test_distinct_entries_and_consent(self):
        all_entries = set()
        eligible = set()
        reachable = set()
        cards = Counter()
        banners = Counter()
        resumed = Counter()
        for row in self.rows:
            cut = row["cut"]
            current = None
            # Count a new episode on the cart trace before looking at either screen.
            for event in [row["first"], *row["middle"]]:
                if event["q"]["quote"]["basket_minor"] > 280000:
                    current = None
                elif current is None:
                    current = event["published"]["rev"]
                    all_entries.add(current)
                    if event is row["first"] or cut != "retire":
                        eligible.add(current)
                if event is row["first"]:
                    first = current
                    if cut not in CUTS[:2]:
                        reachable.add(first)
            if current and cut != "retire":
                reachable.add(current)
            lost = row["lost"]
            if cut == "retire":
                self.assertEqual(lost["state"], {})
            else:
                self.assertEqual(
                    lost["state"]["announced"], 0 if cut == "staged" else first
                )
                self.assertEqual(
                    lost["state"]["dismissed"], first if cut == "dismiss" else 0
                )
                self.assertEqual(
                    lost["state"]["watch"]["row"]["rev"], first - int(cut == "staged")
                )
            for name, entry in [("lost", first), ("back", current)]:
                v = row[name]
                back = name == "back"
                if not back and cut in CUTS[:2]:
                    continue
                status = "card"
                if back:
                    if cut == "retire":
                        status = "retired"
                    elif not current:
                        status = "high"
                    elif cut == "dismiss" and current == first:
                        status = "hidden"
                    resumed[status] += 1
                if status != "card":
                    self.screen(v["seen"], status)
                    if status != "retired":
                        self.assertEqual(v["price"][-1]["view"], {"status": status})
                    continue
                amount = v["probe"]["event"]["quote"]["quote"]["basket_minor"]
                expected_alert = not back or entry != first or cut == "staged"
                self.screen(v["seen"], "card", amount, expected_alert)
                head = row["first"]["published"]
                if back:
                    for item in row["middle"]:
                        head = item["published"] or head
                self.assertEqual(
                    v["price"][-1]["view"],
                    {
                        "status": "card",
                        "entry": entry,
                        "rev": head["rev"],
                        "amount": amount,
                        "alert": expected_alert,
                        "until": v["probe"]["event"]["quote"]["until"],
                    },
                )
                self.assertEqual(head["amount"], amount)
                if back:
                    self.assertEqual(v["state"]["announced"], entry)
                cards[entry] += 1
                if v["seen"]["banner"]:
                    banners[entry] += 1
        self.assertEqual(
            (
                len(all_entries),
                len(eligible),
                len(eligible - reachable),
                len(reachable),
            ),
            (40, 38, 6, 32),
        )
        self.assertEqual(resumed, {"card": 17, "high": 4, "hidden": 3, "retired": 6})
        self.assertEqual(set(cards), reachable)
        self.assertEqual((cards.total(), len(cards)), (35, 32))
        self.assertEqual((banners.total(), len(banners)), (29, 29))
        without_banner = {
            row["first"]["published"]["rev"]
            for row in self.rows
            if row["cut"] == "saved" and row["route"] in ("same", "lower", "inside")
        }
        self.assertEqual(set(banners), reachable - without_banner)

    def test_foreground_sample_times(self):
        def timing(delays):
            return len(delays), min(delays), median(delays), max(delays)

        for phase, expected in [
            ("lost", (18, 593, 690.5, 777)),
            ("back", (17, 448, 492, 561)),
        ]:
            samples = [
                r[phase] for r in self.rows if r[phase].get("seen", {}).get("shown")
            ]
            delays = [v["seen"]["stamp"] - v["start"] for v in samples]
            self.assertEqual(timing(delays), expected)
        # Two samples bracketing an automated click, not human reading time.
        actions = [r["lost"] for r in self.rows if r["cut"] in ("retire", "dismiss")]
        self.assertEqual(
            timing([v["click"]["stamp"] - v["seen"]["stamp"] for v in actions]),
            (12, 83, 83, 101),
        )
