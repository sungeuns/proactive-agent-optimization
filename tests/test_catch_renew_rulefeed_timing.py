"""Independent audit of the native CSV-to-screen observations. Never opens a shop."""

import csv
import io
import json
import re
import unittest
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from html import unescape
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_rulefeed as trial

ROOT = Path(__file__).resolve().parents[1]
PIN = "cef98a5138095fd9a6497cb067025855b7896207a1ba12e17f4cc7856df0082b"
PLAN = "698ab4710679ca23126633838e6cac055977d5803b8d2858183cbff9fc8e02f3"
PLUGIN = "629eed69ed6f9cc470eefcda4cf01adb86f3a60c122d02bce1fabb79c5b942e8"
# (first second within the eight-second block, duration, discount %, exact count)
RULES = [
    (2, 1, 5, 2),
    (1, 2, 10, 2),
    (3, 2, 7, 2),
    (4, 1, 12, 2),
    (2, 3, 8, 2),
    (1, 4, 6, 2),
    (4, 1, 9, 2),
    (3, 2, 15, 2),
    (2, 3, 11, 2),
    (4, 1, 14, 2),
    (1, 2, 3, 2),
    (3, 3, 10, 3),
]
WINDOWS = [(8 * i + a, 8 * i + a + n, p, q) for i, (a, n, p, q) in enumerate(RULES)]
SCHEDULE = {t for a, b, _, q in WINDOWS if q == 2 for t in (a, b)}
POLLS = [f"poll{i}" for i in range(4)]
ARMS = [*POLLS, "json", "html"]
CAP = 280000


def clock(second):
    return datetime.fromtimestamp(second, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def chosen(t):
    if t < 0:
        return ARMS
    return [POLLS[t % 4]] + (["json", "html"] if t in SCHEDULE else [])


def current(t):
    for a, b, p, q in WINDOWS:
        if a <= t < b:
            unit = 96000 * (100 - p) // 100
            bill = 97000 + 2 * (unit if q == 2 else 96000)
            text = f"Title Range Discount Local {t // 8} {q} {p}% ₩{unit:,}"
            return bill, text, (a, b) if bill <= CAP else None
    return 289000, "", None


def evaluate(records, base):
    """Each method sees the same cart only when it spends a check."""
    prior = {}
    alerts = {}
    for row in records:
        t = row["tick"]
        total, _, event = current(t)
        for arm in chosen(t):
            if prior.get(arm, 0) > CAP >= total:
                start, end = event
                alerts[t, arm] = (total, start, base + 1000 * end)
            prior[arm] = total
    return alerts


def grade(arm, at, price, receipt, expected, seen):
    if (at, arm) not in expected:
        return "wrong"
    amount, entry, expiry = expected[at, arm]
    if amount != price:
        return "wrong"
    if receipt >= expiry:
        return "late"
    if (arm, entry) in seen:
        return "duplicate"
    seen.add((arm, entry))
    return "hit"


class RuleFeedTiming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = (ROOT / "results/measured/catch-renew-rulefeed.json").read_bytes()
        if sha256(raw).hexdigest() != PIN:
            raise AssertionError("Unexpected RuleFeed trial")
        cls.data = json.loads(raw)
        cls.cfg = cls.data["config"]
        cls.base = cls.cfg["base"] * 1000
        cls.records = cls.data["records"]
        cls.packet = cls.data["packet"]
        cls.csv = list(csv.DictReader(io.StringIO(cls.cfg["csv"]), strict=True))
        cls.alerts = evaluate(cls.records, cls.base)

    def test_source_and_preparation_precede_registration(self):
        self.assertEqual(
            sha256(
                (ROOT / "research/catch-renew-rulefeed-plan.ko.md").read_bytes()
            ).hexdigest(),
            PLAN,
        )
        self.assertEqual(self.data["plugin"], PLUGIN)
        sources = [
            "catch_renew_rulefeed.php",
            "catch_renew_warmquote.php",
            "catch_renew_quotepulse_screen.cjs",
        ]
        self.assertEqual(
            self.data["source"],
            [sha256((ROOT / "optional" / f).read_bytes()).hexdigest() for f in sources],
        )
        self.assertGreater(self.cfg["us"], 0)
        self.assertLessEqual(self.packet["now"], self.data["parsed"])
        self.assertLess(self.data["parsed"], self.base - 1500)
        self.assertEqual([r["tick"] for r in self.records], list(range(-1, 96)))

    def test_native_minute_offset_inclusive_final_second_and_scope(self):
        self.assertEqual(len(self.csv), 15)
        self.assertTrue(
            all(
                len(r) == 30 and None not in r and None not in r.values()
                for r in self.csv
            )
        )
        self.assertEqual([r["enabled"] for r in self.csv], ["0"] * 3 + ["1"] * 12)
        self.assertEqual(len({r["id"] for r in self.csv}), 15)
        expected = []
        for i, (row, window) in enumerate(zip(self.csv[3:], WINDOWS, strict=True)):
            a, b, p, q = window
            self.assertEqual(row["title"], f"Local {i}")
            self.assertEqual(row["discount_type"], "wdr_bulk_discount")
            self.assertEqual(
                (row["deleted"], row["exclusive"], row["usage_limits"]), ("0", "0", "0")
            )
            for col in (
                "conditions",
                "rule_language",
                "used_coupons",
                "cart_adjustments",
                "product_adjustments",
                "set_adjustments",
            ):
                self.assertEqual(json.loads(row[col]), [])
            self.assertEqual(
                json.loads(row["filters"]),
                [
                    {
                        "type": "products",
                        "method": "in_list",
                        "value": [self.cfg["product"]],
                        "product_variants": [],
                        "product_variants_for_sale_badge": [],
                    }
                ],
            )
            self.assertEqual(
                json.loads(row["bulk_adjustments"]),
                {
                    "operator": "product",
                    "ranges": [
                        {
                            "from": q,
                            "to": q,
                            "type": "percentage",
                            "value": p,
                            "label": "",
                        }
                    ],
                },
            )
            start = int(row["date_from"]) - 9 * 3600
            stop = int(row["date_to"]) - 9 * 3600 + 1
            self.assertEqual(
                (start, stop), (self.cfg["base"] + a, self.cfg["base"] + b)
            )
            if q == 2:
                expected.append(
                    {
                        "promotionId": f"R{i + 1}",
                        "versionNumber": "1",
                        "attributes": {
                            "itemIdInclusion": ["Item"],
                            "promotionEffectiveTimePeriod": {
                                "startTime": clock(start),
                                "endTime": clock(stop),
                            },
                        },
                    }
                )
        self.assertEqual(self.packet, {"now": self.packet["now"], "updates": expected})
        self.assertEqual(len(expected), 11)
        self.assertEqual(sum(r["date_from"] == r["date_to"] for r in self.csv[3:]), 4)

    def test_visible_table_and_fresh_guest_cart_every_second(self):
        for r in self.records:
            t = r["tick"]
            total, surface, _ = current(t)
            text = unescape(re.sub(r"<[^>]+>", "", r["page"]))
            self.assertEqual(text, "₩96,000₩97,000" + surface, t)
            q = json.loads(r["quote"])
            at = q["at"]
            self.assertEqual(
                q,
                {
                    "terms": "guest-KRW-no-coupon-no-tax-no-shipping-v1",
                    "series": "Lab1",
                    "rev": 1,
                    "at": at,
                    "until": at + 60000,
                    "quote": {
                        "shop": "Lab",
                        "skus": ["A", "B"],
                        "day": clock(self.cfg["base"] + t)[:10],
                        "price_minor": [96000, 97000],
                        "lines": [["A", 2, total - 97000], ["B", 1, 97000]],
                        "basket_minor": total,
                    },
                },
                t,
            )
            begin = self.base + 1000 * t
            timeline = [
                begin,
                r["sample"],
                at,
                r["received"],
                r["view"]["stamp"],
                r["ack"],
            ]
            self.assertEqual(timeline, sorted(timeline))
            self.assertLess(r["ack"], begin + 980)
            self.assertLess(r["ack"], q["until"])
            self.assertEqual(r["view"]["foreground"], "visible")

    def test_budget_displays_and_nonqualifying_controls(self):
        spent = Counter()
        seen = set()
        for r in self.records:
            t = r["tick"]
            self.assertEqual(r["chosen"], chosen(t))
            if t >= 0:
                spent.update(r["chosen"])
            output = {a: self.alerts[t, a][0] for a in ARMS if (t, a) in self.alerts}
            self.assertEqual(r["show"], output)
            self.assertEqual(r["view"]["seen"], output)
            for name, value in r["view"]["seen"].items():
                self.assertEqual(
                    grade(name, t, value, r["ack"], self.alerts, seen), "hit"
                )
        self.assertEqual([spent[a] for a in ARMS], [24, 24, 24, 24, 22, 22])
        self.assertEqual(
            [sum(a == k for a, _ in seen) for k in ARMS], [8, 2, 5, 5, 10, 10]
        )
        self.assertEqual(len(seen), 40)
        for t in (81, 82, 91, 92, 93):
            self.assertEqual(current(t)[0], 283240 if t < 90 else 289000)
            self.assertFalse(self.records[t + 1]["show"])
        self.assertIn("json", self.records[82]["chosen"])
        self.assertNotIn("json", self.records[92]["chosen"])

    def test_only_schedule_published_and_only_permitted_quotes_delivered(self):
        # Changing all economic terms while preserving quantity and times must
        # not change a single-snapshot public schedule.
        output = io.StringIO()
        writer = csv.DictWriter(output, list(self.csv[0]))
        writer.writeheader()
        for source in reversed(self.csv):
            row = source.copy()
            if row["enabled"] == "1":
                terms = json.loads(row["bulk_adjustments"])
                terms["ranges"][0]["value"] = 1
                row["bulk_adjustments"] = json.dumps(terms, separators=(",", ":"))
            writer.writerow(row)
        self.assertEqual(
            trial.convert(self.cfg | {"csv": output.getvalue()}, self.packet["now"]),
            self.packet,
        )
        # Independently enumerate every raw frame the price monitor may see.
        with patch.object(trial.qp, "step", wraps=trial.qp.step) as delivered:
            result = trial.score(self.data)
        identities = [id(call.args[0]) for call in delivered.call_args_list]
        owners = dict(zip(ARMS, identities[: len(ARMS)], strict=True))
        self.assertEqual(len(set(owners.values())), len(ARMS))
        self.assertEqual(
            identities,
            [owners[name] for r in self.records for name in chosen(r["tick"])],
        )
        counts = Counter()
        expected = []
        for r in self.records:
            for a in chosen(r["tick"]):
                counts[a] += 1
                expected.append(
                    {
                        "now": r["received"],
                        "frame": json.loads(r["quote"]) | {"rev": counts[a]},
                    }
                )
        self.assertEqual(
            [json.loads(call.args[1]) for call in delivered.call_args_list], expected
        )
        self.assertEqual(len(expected), 146)
        events = [a for a, _, _, _ in WINDOWS if current(a)[2]]
        for arm in ARMS:
            attempts = [
                (t, entry)
                for (t, name), (_, entry, _) in self.alerts.items()
                if name == arm
            ]
            hits = [entry for _, entry in attempts]
            ages = [
                self.records[t + 1]["ack"] - self.base - 1000 * entry
                for t, entry in attempts
            ]
            self.assertEqual(
                result[arm],
                {
                    "age": ages,
                    "hits": hits,
                    "checks": counts[arm] - 1,
                    "missed": [t for t in events if t not in hits],
                    "late": [],
                    "wrong": [],
                    "duplicate": [],
                },
            )

    def test_unannounced_discount_is_invisible_to_scheduled_methods(self):
        # Withhold the actual one-second event at t=28. Feed consumers must
        # schedule neither edge. Polls still use their own clocks.
        updates = self.packet["updates"]
        subset = self.packet | {"updates": updates[:3] + updates[4:]}
        agents = trial.Accounts(subset)
        self.assertLessEqual(current(28)[0], CAP)
        for row in self.records:
            t = row["tick"]
            names = agents.choose(t, row["sample"])
            self.assertEqual(names, [POLLS[t % 4]] if t in (28, 29) else chosen(t))

    def test_strict_economic_expiry_and_last_second(self):
        seen = set()
        stop = self.base + 3000

        def check(t, value, ack):
            return grade("html", t, value, ack, self.alerts, seen)

        self.assertEqual(check(2, 279401, stop - 1), "wrong")
        self.assertEqual(check(2, 279400, stop), "late")
        self.assertEqual(check(2, 279400, stop - 1), "hit")
        self.assertEqual(check(2, 279400, stop - 1), "duplicate")
        self.assertEqual(check(3, 279400, stop + 1), "wrong")
