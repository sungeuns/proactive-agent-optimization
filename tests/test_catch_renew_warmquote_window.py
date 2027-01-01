"""Recalculate guest totals, permitted reads and initial visibility from the frozen trial."""

import hashlib
import json
import re
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIN = "7f0a32889e28b3fe9fc806d2757e47170f40d97b73fbd6697014ac4630ffae1f"
SOURCE = ROOT / "results/measured/catch-renew-warmquote-window.json"
# Independently transcribed from the predeclared ten ten-second blocks.
OFFSETS = [1, 4, 3, 5, 2, 3, 2, 5, 1, 4]
PCT = [5, 8, 15, 7, 12, 10, 6, 14, 9, 11]
SALES = {10 * i + offset: PCT[i] for i, offset in enumerate(OFFSETS)}
ARMS = ("html", "json", "table")
PHASES = tuple(f"poll{i}" for i in range(5))
TERMS = "guest-KRW-no-coupon-no-tax-no-shipping-v1"


def amount(tick):
    return (96000 - 960 * SALES.get(tick, 0)) * 2 + 97000


def timely(row, name, total, deadline):
    view = row["view"]
    return (
        view["foreground"] == "visible"
        and view["seen"].get(name) == total
        and row["received"] <= view["stamp"] <= row["ack"] < deadline
    )


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = SOURCE.read_bytes()
        cls.data = json.loads(cls.raw)
        cls.records = cls.data["records"]
        cls.origin = cls.data["site"]["base"] * 1000

    def test_declared_trial(self):
        self.assertEqual(hashlib.sha256(self.raw).hexdigest(), PIN)
        fixture = ROOT / "optional/catch_renew_warmquote_window.php"
        self.assertEqual(
            hashlib.sha256(fixture.read_bytes()).hexdigest(), self.data["script"]
        )
        self.assertEqual(self.data["site"]["count"], 10)
        self.assertEqual(self.data["version"], "153.0.8010.12")
        self.assertEqual([r["tick"] for r in self.records], list(range(-1, 100)))
        self.assertEqual(
            [t for t in range(100) if amount(t) <= 280000 < amount(t - 1)], list(SALES)
        )

    def test_2_plus_1_and_dates_in_both_encodings(self):
        for row in self.records:
            t = row["tick"]
            gross = amount(t)
            first = gross - 97000
            raw = row["quote"]
            time = self.origin + 1000 * t
            day = datetime.fromtimestamp(time // 1000, timezone.utc).date().isoformat()
            self.assertEqual(day, "2026-12-30")
            if t % 2:
                at, until = map(int, re.findall(r"From (\d+) until (\d+)", raw)[0])
                self.assertEqual(
                    raw,
                    f"<article><h1>Lab</h1><p>Lab1 / {TERMS}</p>"
                    f"<p>{day} / revision 1</p><p>From {at} until {until}</p>"
                    "<table><tr><th>SKU</th><th>Count</th><th>Unit</th><th>Amount</th></tr>"
                    f"<tr><td>A</td><td>2</td><td>96000</td><td>{first}</td></tr>"
                    "<tr><td>B</td><td>1</td><td>97000</td><td>97000</td></tr>"
                    f"</table><p>Total {gross} KRW</p></article>",
                )
            else:
                frame = json.loads(raw)
                at, until = frame["at"], frame["until"]
                self.assertEqual(
                    frame,
                    {
                        "series": "Lab1",
                        "terms": TERMS,
                        "rev": 1,
                        "at": at,
                        "until": until,
                        "quote": {
                            "day": day,
                            "shop": "Lab",
                            "skus": ["A", "B"],
                            "price_minor": [96000, 97000],
                            "lines": [["A", 2, first], ["B", 1, 97000]],
                            "basket_minor": gross,
                        },
                    },
                )
            self.assertEqual(until, at + 60000)
            self.assertTrue(
                time <= row["sampled"] <= at <= row["received"] < time + 1000
            )
            # A 60-second quote by itself would outlast this one-second promotion.
            self.assertGreater(until, time + 1000)

    def test_public_product_and_quantity_table(self):
        for row in self.records:
            t = row["tick"]
            page = row["page"]
            self.assertEqual(
                re.findall(r"&#8361;</span>([0-9,]+)</bdi>", page), ["96,000", "97,000"]
            )
            table = re.findall(r"<p>(.*?)</p>", page)
            if t not in SALES:
                self.assertEqual(table, [""])
                continue
            self.assertEqual(
                table,
                [
                    f"Title Range Discount QuotePulse local 2 {SALES[t]}% &#8361;{(amount(t) - 97000) // 2:,}"
                ],
            )

    def test_per_reader_schedule(self):
        initial = self.records[0]
        self.assertEqual(initial["status"], dict.fromkeys(ARMS + PHASES, "baseline"))
        self.assertEqual(initial["show"], {})
        planned = sorted([*SALES, *(t + 1 for t in SALES)])
        for name in ARMS + PHASES:
            due = planned if name in ARMS else list(range(int(name[-1]), 100, 5))
            reads = [r["tick"] for r in self.records[1:] if name in r["status"]]
            self.assertEqual(reads, due)
            self.assertEqual(len(reads), 20)
        for t, row in enumerate(self.records[1:]):
            statuses = {PHASES[t % 5]: "confirmed"}
            if t in planned:
                statuses.update(
                    dict.fromkeys(ARMS, "scheduled" if t in SALES else "baseline")
                )
            self.assertEqual(row["status"], statuses)

    def test_first_visibility_and_deadlines(self):
        counts = dict.fromkeys(ARMS + PHASES, 0)
        elapsed = []
        for row in self.records:
            t = row["tick"]
            start = self.origin + t * 1000
            end = start + 1000
            view = row["view"]
            self.assertTrue(
                start
                <= row["sampled"]
                <= row["received"]
                <= view["stamp"]
                <= row["ack"]
                < end
            )
            self.assertEqual(view["foreground"], "visible")
            offered = (
                dict.fromkeys((*ARMS, PHASES[t % 5]), amount(t)) if t in SALES else {}
            )
            self.assertEqual(row["show"], offered)
            self.assertEqual(view["seen"], offered)
            if t in SALES:
                elapsed.append(row["ack"] - start)
                # Absence in a fresh render is not evidence of precise timer removal.
                self.assertEqual(self.records[t + 2]["view"]["seen"], {})
                for name in counts:
                    counts[name] += timely(row, name, amount(t), end)
                self.assertLess(row["ack"], end - 30)
                self.assertFalse(timely({**row, "ack": end}, "json", amount(t), end))
        self.assertEqual(elapsed, [275, 224, 207, 240, 223, 239, 222, 221, 222, 187])
        self.assertEqual(
            counts, {**dict.fromkeys(ARMS, 10), **dict.fromkeys(PHASES, 2)}
        )
