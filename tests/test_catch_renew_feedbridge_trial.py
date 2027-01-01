"""Independent audit of the 150-second FeedBridge capture. No live store or agent."""

import json
import re
import unittest
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from html import unescape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "results/measured/catch-renew-feedbridge.json"
PLAN = ROOT / "research/catch-renew-feedbridge-plan.ko.md"
PLAN_PIN = "6f4cd84a2f6f9aaeb094cdc8b7ac77bdfac54818387ad135ff45195c9c1418a8"
PIN = "d9887f9640a6682d49c009a3cfe0bdd13740f49bc1070a51c2125f0208b6ac7e"
PLUGIN = "629eed69ed6f9cc470eefcda4cf01adb86f3a60c122d02bce1fabb79c5b942e8"
TERMS = "guest-KRW-no-coupon-no-tax-no-shipping-v1"
CAP = 280000

# Absolute seconds transcribed from the plan. The private oracle is separate
# from the two versions of the public schedule, which omit prices and counts.
ANNOUNCED = {
    0: (2, 3),
    1: (11, 17),
    2: (24, 27),
    3: (32, 34),
    4: (43, 46),
    7: (74, 77),
    8: (82, 85),
    9: (91, 94),
    10: (103, 108),
    12: (122, 126),
    13: (131, 133),
}
CHANGES = {
    21: (22, 24),
    31: (36, 38),
    41: None,
    52: (54, 55),
    63: (63, 65),
    72: (74, 77),
    81: (82, 85),
    92: (91, 97),
    104: (103, 105),
    111: (112, 114),
    124: (122, 126),
    132: None,
    144: (144, 149),
}
UNLISTED = {111, 144}
# Observed active terms include the quantity-three offer and the initial
# below-threshold discount. Neither authorizes an alert for the 2+1 basket.
TERMS_BY_TICK = {
    t: (pct, qty)
    for lo, hi, pct, qty in [
        (2, 3, 10, 2),
        (11, 17, 6, 2),
        (22, 24, 8, 2),
        (36, 38, 9, 2),
        (54, 55, 11, 2),
        (63, 65, 7, 2),
        (74, 77, 9, 2),
        (82, 85, 10, 3),
        (91, 97, 12, 2),
        (103, 105, 7, 2),
        (112, 114, 15, 2),
        (122, 124, 4, 2),
        (124, 126, 8, 2),
        (131, 132, 5, 2),
        (144, 149, 14, 2),
    ]
    for t in range(lo, hi)
}
# Each token denotes one ten-second block. s = scheduled, d = saved,
# b = spare poll. A scheduled visit consumes a simultaneous save signal.
READS = {
    "initial": "2s3s 1s7s 4s7s 2s4s 3s6s - - 4s7s 2s5s 1s4s 3s8s - 2s6s 1s3s -",
    "periodic": "2s3s 1s7s 4s5s 2s4s 3s5s - - 4s5s 2s5s 1s4s 3s5s - 2s5s 1s3s -",
    "push": "2s3s 1s7s 2s4s 6s8s - 4s5s 3s5s 4s7s 2s5s 1s2s 3s4s - 2s4s 1s2s -",
    "signal": "2s3s 1s7s 1d2s 1d6s 1d 2d4s 3s5s 2d4s 1d2s 1s2s 3s4s 1d 2s4s 1s2s 4d",
    "backup": "2s3s 1s7s 1d2s 1d6s 1d5b 0b2d 0b3s 2d4s 1d2s 1s2s 3s4s 0b1d 2s4s 1s2s 0b4d",
}
READS["text"] = READS["push"]
ARMS = (*READS, *(f"fixed{i}" for i in range(5)))
HITS = {
    "initial": [2, 11, 74, 91, 131],
    "periodic": [2, 11, 74, 91, 125],
    "push": [2, 11, 22, 36, 54, 63, 74, 91, 124],
    "signal": [2, 11, 22, 36, 54, 74, 91, 124, 144],
    "backup": [2, 11, 22, 36, 63, 74, 91, 124, 144],
    "fixed0": [15, 75, 95, 125, 145],
    "fixed1": [11, 36, 76, 91, 131, 146],
    "fixed2": [2, 12, 22, 37, 92, 112, 147],
    "fixed3": [13, 23, 63, 93, 103, 113, 148],
    "fixed4": [14, 54, 64, 74, 94, 104, 124, 144],
}
HITS["text"] = HITS["push"]


def price(t):
    pct, qty = TERMS_BY_TICK.get(t, (0, 2))
    return 289000 - (1920 * pct if qty == 2 else 0)


def utc(base, t):
    return datetime.fromtimestamp(base // 1000 + t, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def notice(base, block, span, version):
    item = {"promotionId": f"Sale{block}", "versionNumber": str(version)}
    if span is None:
        return item | {"withdraw": True}
    return item | {
        "attributes": {
            "itemIdInclusion": ["A"],
            "promotionEffectiveTimePeriod": {
                "startTime": utc(base, span[0]),
                "endTime": utc(base, span[1]),
            },
        }
    }


def text_length(row):
    attrs = row.get("attributes")
    body = "withdrawn"
    if attrs:
        when = attrs["promotionEffectiveTimePeriod"]
        body = f"A / {when['startTime']} / {when['endTime']}"
    return len(
        f"<p>{row['promotionId']} / {row['versionNumber']} / {body}</p>".encode()
    )


def reads(t):
    if t == -1:
        return dict.fromkeys(ARMS, "registration")
    b, s = divmod(t, 10)
    out = {f"fixed{t % 5}": "poll"}
    for arm, seq in READS.items():
        for digit, c in re.findall(r"(\d)([sdb])", seq.split()[b]):
            if s == int(digit):
                out[arm] = {"s": "schedule", "d": "save", "b": "backup"}[c]
    return out


def grade(t, amount, ack, seen):
    """Score at host acknowledgment, with an exclusive economic deadline."""
    if price(t) > CAP or amount != price(t):
        return "wrong"
    lo = t
    while price(lo - 1) <= CAP:
        lo -= 1
    hi = t + 1
    while price(hi) <= CAP:
        hi += 1
    if ack >= hi * 1000:
        return "late"
    if lo in seen:
        return "duplicate"
    seen.add(lo)
    return "hit"


class FeedBridgeTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = RAW.read_bytes()
        cls.data = json.loads(cls.raw)
        cls.rows = cls.data["records"]
        cls.base = cls.data["base"]

    def test_capture_identity(self):
        self.assertEqual(sha256(PLAN.read_bytes()).hexdigest(), PLAN_PIN)
        self.assertEqual(sha256(self.raw).hexdigest(), PIN)
        self.assertEqual(self.data["plugin"], PLUGIN)
        sources = [
            "catch_renew_feedbridge.php",
            "catch_renew_warmquote.php",
            "catch_renew_quotepulse_screen.cjs",
        ]
        self.assertEqual(
            self.data["source"],
            [sha256((ROOT / "optional" / n).read_bytes()).hexdigest() for n in sources],
        )
        self.assertEqual(self.base % 1000, 0)
        self.assertEqual([row["tick"] for row in self.rows], list(range(-1, 150)))

    def test_saved_edits_and_feed_costs(self):
        initial = [notice(self.base, i, w, 1) for i, w in ANNOUNCED.items()]
        edits = {
            t: [notice(self.base, t // 10, w, 2 if t // 10 in ANNOUNCED else 1)]
            for t, w in CHANGES.items()
        }
        catalog = {}
        costs = {a: [0, 0, 0] for a in READS}
        for r in self.rows:
            t = r["tick"]
            events = initial if t == -1 else edits.get(t, [])
            self.assertEqual(r["rows"], events)
            public = [] if t in UNLISTED else events
            catalog.update({v["promotionId"]: v for v in public})
            for arm, c in costs.items():
                if arm == "periodic":
                    payload = list(catalog.values()) if t == -1 or t % 5 == 0 else []
                elif arm == "initial":
                    payload = initial if t == -1 else []
                else:
                    payload = public
                c[0] += int(bool(payload))
                c[1] += sum(
                    text_length(v)
                    if arm == "text"
                    else len(json.dumps(v, separators=(",", ":")).encode())
                    for v in payload
                )
                c[2] += int(t in CHANGES and arm in ("signal", "backup"))
        self.assertEqual(self.data["cost"], costs)
        self.assertEqual(len(catalog), 13)
        self.assertEqual(
            [costs[a][0] for a in ("initial", "periodic", "push")], [1, 31, 12]
        )
        self.assertEqual(costs["signal"][2], 13)

    def test_every_cart_and_visible_quantity_table(self):
        for r in self.rows:
            t = r["tick"]
            expected = price(t)
            line = expected - 97000
            pct, qty = TERMS_BY_TICK.get(t, (0, 2))
            table = (
                f"Title Range Discount Local {t // 10} {qty} {pct}% ₩{96000 - 960 * pct:,}"
                if pct
                else ""
            )
            self.assertEqual(
                unescape(re.sub(r"<[^>]+>", "", r["page"])), f"₩96,000₩97,000{table}", t
            )
            body = r["quote"]
            day = utc(self.base, t)[:10]
            if t % 2:
                at = int(re.search(r"<p>From (\d+) until ", body)[1])
                self.assertEqual(
                    body,
                    f"<article><h1>Lab</h1><p>Lab1 / {TERMS}</p><p>{day} / revision 1</p>"
                    f"<p>From {at} until {at + 60000}</p><table><tr><th>SKU</th><th>Count</th><th>Unit</th><th>Amount</th></tr>"
                    f"<tr><td>A</td><td>2</td><td>96000</td><td>{line}</td></tr>"
                    f"<tr><td>B</td><td>1</td><td>97000</td><td>97000</td></tr></table><p>Total {expected} KRW</p></article>",
                    t,
                )
            else:
                doc = json.loads(body)
                at = doc["at"]
                self.assertEqual(
                    doc,
                    {
                        "series": "Lab1",
                        "terms": TERMS,
                        "rev": 1,
                        "at": at,
                        "until": at + 60000,
                        "quote": {
                            "day": day,
                            "shop": "Lab",
                            "skus": ["A", "B"],
                            "price_minor": [96000, 97000],
                            "lines": [["A", 2, line], ["B", 1, 97000]],
                            "basket_minor": expected,
                        },
                    },
                    t,
                )
            self.assertTrue(r["now"] <= at <= r["received"], t)

    def test_accepted_visits_and_candidate_reconstruction(self):
        spent = Counter()
        last = {}
        for r in self.rows:
            t = r["tick"]
            self.assertEqual(r["chosen"], reads(t), t)
            show = {}
            for a in reads(t):
                if t >= 0:
                    spent[a, t // 10] += 1
                    self.assertLessEqual(spent[a, t // 10], 2)
                    self.assertLess(t - last[a], 60)
                    if price(last[a]) > CAP >= price(t):
                        show[a] = price(t)
                last[a] = t
            self.assertEqual(r["show"], show, t)
        counts = [sum(spent[a, i] for i in range(15)) for a in ARMS]
        self.assertEqual(counts, [22, 22, 24, 27, 30, 24] + [30] * 5)

    def test_real_alerts_vs_full_second_by_second_oracle(self):
        profitable = [t for t in range(150) if price(t) <= CAP]
        self.assertEqual(len(profitable), 35)
        self.assertEqual(
            [t for t in profitable if t - 1 not in profitable],
            [2, 11, 22, 36, 54, 63, 74, 91, 103, 112, 124, 131, 144],
        )
        seen = {a: set() for a in ARMS}
        hits = {a: [] for a in ARMS}
        outcomes = Counter()
        for r in self.rows:
            t = r["tick"]
            begin = self.base + t * 1000
            v = r["view"]
            times = [begin, r["begin"], r["now"], r["received"], v["stamp"], r["ack"]]
            self.assertEqual(times, sorted(times))
            self.assertLess(r["ack"], begin + 980)
            self.assertEqual(v["foreground"], "visible")
            self.assertEqual(v["seen"], r["show"], t)
            for a, money in v["seen"].items():
                status = grade(t, money, r["ack"] - self.base, seen[a])
                outcomes[status] += 1
                if status == "hit":
                    hits[a].append(t)
        self.assertEqual(hits, HITS)
        self.assertEqual(outcomes, {"hit": 79})
        self.assertEqual(
            [13 - len(hits[a]) for a in ARMS], [8, 8, 4, 4, 4, 4, 8, 7, 6, 6, 5]
        )

    def test_published_score_uses_economic_window_not_display_second(self):
        from optional.catch_renew_feedbridge import score

        report = score(self.data)
        self.assertEqual(set(report), set(ARMS))
        opportunities = {}
        for tick in range(150):
            if price(tick) <= CAP:
                head = opportunities.get(tick - 1, tick)
                opportunities[tick] = head
        for arm in ARMS:
            # The first visit within a qualifying period is counted only if
            # the last confirmation had actually been above the threshold.
            visits = [t for t in range(150) if arm in reads(t)]
            observed = sorted({opportunities[t] for t in visits if t in opportunities})
            wins = [opportunities[t] for t in HITS[arm]]
            misses = sorted(set(opportunities.values()) - set(wins))
            self.assertEqual(
                report[arm],
                {
                    "reads": len(visits),
                    "hits": wins,
                    "wrong": [],
                    "late": [],
                    "duplicates": [],
                    "observed": observed,
                    "missed": misses,
                    "unarmed": sorted(set(misses) & set(observed)),
                },
                arm,
            )

    def test_grading_rejects_wrong_duplicate_and_expires_at_end(self):
        seen = set()
        self.assertEqual(grade(82, 269800, 82100, seen), "wrong")
        self.assertEqual(grade(124, price(123), 124500, seen), "wrong")
        self.assertEqual(grade(124, price(124), 126000, seen), "late")
        self.assertEqual(grade(124, price(124), 125999, seen), "hit")
        self.assertEqual(grade(125, price(125), 125999, seen), "duplicate")
