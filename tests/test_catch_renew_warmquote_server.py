"""Offline, independent audit of the warm server and crossover observations."""

import json
import unittest
from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
from itertools import pairwise
from pathlib import Path
from statistics import median

FOLDER = Path(__file__).resolve().parents[1] / "results/measured"
BASE = "3ed0f1bd210cd21ce4d5d0e6be38041335661f0586f78e37be2ade66a4a9010d"
CROSS = "b94d587b863f16ac00fea75f718c2a1d962bebb26b031aad3d3b9e0edd081e71"
METHODS = ["split-html", "join-json", "split-json", "join-html"]
PLAN = [0, 4, 5, 5, 0, 16, -9, 6, 4, 9, 2, 14, 0, 19, 1, 1, 5, -15, 4, 13]
CAP = 280000
DUE = {3, 6, 8, 10, 12, 14, 17, 20}
TERMS = "guest-KRW-no-coupon-no-tax-no-shipping-v1"


def load(suffix, pin):
    data = (FOLDER / f"catch-renew-warmquote{suffix}.json").read_bytes()
    if sha256(data).hexdigest() != pin:
        raise AssertionError("Unverified warm HTTP capture")
    return json.loads(data)


class Visible(HTMLParser):
    """Audit the supplied markup. Only the later agent output was browser-tested."""

    def __init__(self, body):
        super().__init__(convert_charrefs=True)
        self.text = []
        self.tags = []
        self.attributes = []
        self.feed(body)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attributes.extend(attrs)

    def handle_data(self, text):
        if text.strip():
            self.text.append(text.strip())


def total(pct):
    # Negative promotions apply to a single A only. No tax, coupon or freight.
    unit = 96000 * (100 - pct) // 100 if pct > 0 else 96000
    return 2 * unit + 97000


def series(data):
    tight = data["window"] == 100
    for shop in data["shops"]:
        on = shop["table"]
        # The four cyclic Latin-square rows are repeated in reverse order.
        order = METHODS[::-1] if on else METHODS
        rotations = [order[j:] + order[:j] for j in range(4)]
        for group in shop["order"]:
            if tight:
                row = (rotations + rotations[::-1])[int(group)] * 5
            else:
                row = [group] * len(PLAN)
            for step, (name, m) in enumerate(
                zip(row, shop["rows"][group], strict=True), 1
            ):
                yield on, int(group) // 4 if tight else 0, step, name, m


def classify(step, m, limit):
    seen = m["view"]["seen"].get("agent")
    if seen is None:
        return "hidden"
    if m["us"][2] >= 1000 * limit:
        return "late"
    if step in DUE and seen == total(PLAN[step - 1]):
        return "hit"
    return "wrong"


def by_method(data, limit):
    scores = defaultdict(Counter)
    for _, _, step, name, m in series(data):
        scores[name][classify(step, m, limit)] += 1
    return {
        k: (v["hit"], v["wrong"], v["late"], v["hidden"]) for k, v in scores.items()
    }


def paired(data, which, limit):
    rows = defaultdict(dict)
    for on, block, step, name, m in series(data):
        if step in DUE and name.startswith(which + "-"):
            rows[on, block, step][name.split("-")[1]] = (
                classify(step, m, limit) == "hit"
            )
    return Counter((row["html"], row["json"]) for row in rows.values())


class WarmQuoteServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = load("", BASE)
        cls.cross = load("-cross", CROSS)

    def test_plans_and_crossover_balance(self):
        priced = [total(r) for r in PLAN]
        self.assertEqual(
            {i for i, (a, b) in enumerate(pairwise(priced), 2) if a > CAP >= b}, DUE
        )
        for d, window, groups in ((self.base, 300, 5), (self.cross, 100, 8)):
            self.assertEqual((d["window"], d["cap"], d["plan"]), (window, CAP, PLAN))
            self.assertEqual([s["table"] for s in d["shops"]], [False, True])
            for key in ("browser", "display", "router", "plugin"):
                self.assertEqual(d[key], self.base[key])
            for shop in d["shops"]:
                order = (
                    [str(j) for j in range(8)] if groups == 8 else ["page", *METHODS]
                )
                if groups == 5 and shop["table"]:
                    order.reverse()
                self.assertEqual(shop["order"], order)
                self.assertEqual(set(shop["rows"]), set(order))
                self.assertEqual(len(shop["warmup"]), 6)
                sequence = shop["warmup"].copy()
                for label in order:
                    for m in shop["rows"][label]:
                        a, b, c = m["hits"]
                        sequence.extend([a, c] if a == b else [a, b, c])
                self.assertTrue(all(a < b for a, b in pairwise(sequence)))
        bins = defaultdict(Counter)
        for on, group, step, name, m in series(self.cross):
            bins[on, group, step][name] += 1
            self.assertEqual(m["hits"][0] == m["hits"][1], name.startswith("join"))
            self.assertEqual(m["body"].startswith("<article>"), name.endswith("html"))
        self.assertEqual(len(bins), 80)
        self.assertTrue(all(v == Counter(METHODS) for v in bins.values()))

    def test_opposite_order_reference(self):
        for d in (self.base, self.cross):
            for on, _, step, _, m in series(d):
                price = total(PLAN[step - 1])
                line = price - 97000
                unit = line // 2
                self.assertEqual(
                    m["ref"],
                    {
                        "total": price,
                        "steps": [line if on else 97000, price],
                        "lines": [[2, unit, line], [1, 97000, 97000]],
                        "raw": [[6, unit * 10**6], [6, 97000 * 10**6]],
                    },
                )

    def test_html_visible_fields_and_json_equivalent(self):
        for d in (self.base, self.cross):
            for _, _, step, name, m in series(d):
                if name == "page":
                    continue
                price = total(PLAN[step - 1])
                at = m["at"]
                day = (
                    datetime.fromtimestamp(at // 1000, timezone.utc).date().isoformat()
                )
                line = price - 97000
                body = m["body"]
                self.assertEqual(m["total"], price)
                if name.endswith("html"):
                    visible = Visible(body)
                    self.assertEqual(visible.attributes, [])
                    self.assertEqual(
                        visible.tags,
                        [
                            "article",
                            "h1",
                            "p",
                            "p",
                            "p",
                            "table",
                            "tr",
                            *(["th"] * 4),
                            "tr",
                            *(["td"] * 4),
                            "tr",
                            *(["td"] * 4),
                            "p",
                        ],
                    )
                    self.assertEqual(
                        visible.text,
                        [
                            "Lab",
                            f"Lab1 / {TERMS}",
                            f"{day} / revision {step}",
                            f"From {at} until {at + 60000}",
                            "SKU",
                            "Count",
                            "Unit",
                            "Amount",
                            "A",
                            "2",
                            "96000",
                            str(line),
                            "B",
                            "1",
                            "97000",
                            "97000",
                            f"Total {price} KRW",
                        ],
                    )
                else:
                    self.assertEqual(
                        json.loads(body),
                        {
                            "series": "Lab1",
                            "terms": TERMS,
                            "rev": step,
                            "at": at,
                            "until": at + 60000,
                            "quote": {
                                "day": day,
                                "shop": "Lab",
                                "skus": ["A", "B"],
                                "price_minor": [96000, 97000],
                                "lines": [["A", 2, line], ["B", 1, 97000]],
                                "basket_minor": price,
                            },
                        },
                    )

    def test_product_page_only(self):
        for on, _, step, name, m in series(self.base):
            if name != "page":
                continue
            rate = PLAN[step - 1]
            unit = 960 * (100 - abs(rate))
            fields = ["₩", "96,000"]
            if rate < 0:
                fields.extend(["₩", f"{unit:,}"])
            fields.extend(["₩", "97,000"])
            if rate and on:
                fields.append(
                    f"Title Range Discount QuotePulse local {1 if rate < 0 else 2} {abs(rate)}% ₩{unit:,}"
                )
            self.assertEqual(Visible(m["body"]).text, fields)
            self.assertEqual(m["total"], total(rate) if on else total(max(-rate, 0)))

    def test_causal_clocks_candidates_and_expiry(self):
        for d in (self.base, self.cross):
            for on, _, step, name, m in series(d):
                saved, body, reply, check, done, after = m["us"]
                self.assertTrue(0 < saved <= body <= reply <= check <= done <= after)
                self.assertEqual(saved == body, name.startswith("join"))
                self.assertGreater(m["writeUs"], 0)
                self.assertGreaterEqual(after, (d["window"] + 75) * 1000)
                view = m["view"]
                self.assertEqual(view["foreground"], "visible")
                self.assertEqual(view["after"], {})
                start = m["deadline"] - d["window"]
                self.assertTrue(
                    start <= m["at"] <= m["received"] <= view["stamp"] < m["at"] + 60000
                )
                self.assertLessEqual(body - 2000, 1000 * (m["received"] - start))
                self.assertLessEqual(1000 * (view["stamp"] - start), reply + 2000)
                due = step in DUE if (on or name != "page") else step in {7, 18}
                self.assertEqual(m["candidate"], m["total"] if due else None)
                if view["seen"]:
                    self.assertIsNotNone(m["candidate"])
                    self.assertEqual(view["seen"], {"agent": m["candidate"]})

    def test_original_window_and_posthoc_cutoffs(self):
        for limit in (300, 200, 150):
            self.assertEqual(
                by_method(self.base, limit),
                {"page": (8, 2, 0, 30), **dict.fromkeys(METHODS, (16, 0, 0, 24))},
            )
        scores = by_method(self.base, 100)
        self.assertEqual(scores["split-html"], (12, 0, 4, 24))
        self.assertEqual(scores["split-json"], (14, 0, 2, 24))
        self.assertEqual(paired(self.base, "join", 100), {(True, True): 16})
        self.assertEqual(
            paired(self.base, "split", 100),
            {(True, True): 11, (True, False): 1, (False, True): 3, (False, False): 1},
        )

    def test_cutoff_is_exclusive(self):
        attempt = {"view": {"seen": {"agent": 279400}}, "us": [1, 2, 99999]}
        self.assertEqual(classify(3, attempt, 100), "hit")
        self.assertEqual(classify(4, attempt, 100), "wrong")
        attempt["us"][2] = 100000
        self.assertEqual(classify(3, attempt, 100), "late")
        attempt["view"]["seen"].clear()
        self.assertEqual(classify(3, attempt, 100), "hidden")

    def test_attempts_visibility_and_100ms_deadline(self):
        self.assertEqual(
            by_method(self.cross, 100),
            {
                "split-html": (23, 0, 0, 57),
                "split-json": (25, 0, 0, 55),
                "join-html": (29, 0, 1, 50),
                "join-json": (30, 0, 0, 50),
            },
        )
        self.assertEqual(
            paired(self.cross, "split", 100),
            {(True, True): 17, (True, False): 6, (False, True): 8, (False, False): 1},
        )
        self.assertEqual(
            paired(self.cross, "join", 100),
            {(True, True): 27, (True, False): 2, (False, True): 3},
        )
        attempts = Counter()
        boundary = []
        for _, _, step, name, m in series(self.cross):
            if m["candidate"] is not None:
                attempts[name] += 1
            view = m["view"]
            if view["seen"] and view["stamp"] >= m["deadline"]:
                boundary.append(
                    (
                        name,
                        m["us"][2],
                        view["stamp"] - m["deadline"],
                        view["seen"]["agent"],
                    )
                )
                self.assertEqual(classify(step, m, 100), "late")
        self.assertEqual(attempts, dict.fromkeys(METHODS, 32))
        # At the deadline one element was still visible. Its later check was clear.
        self.assertEqual(boundary, [("join-html", 100991, 0, 279400)])

    def test_same_format_join_vs_split(self):
        for fmt, common, only_join, only_split, faster in [
            ("html", 20, 9, 3, 29),
            ("json", 23, 7, 2, 30),
        ]:
            matched = defaultdict(dict)
            for on, group, step, name, m in series(self.cross):
                if name.endswith("-" + fmt) and step in DUE:
                    matched[on, group, step][name.split("-")[0]] = (
                        classify(step, m, 100) == "hit",
                        m["us"][2],
                    )
            self.assertEqual(len(matched), 32)
            self.assertEqual(
                Counter((r["join"][0], r["split"][0]) for r in matched.values()),
                {
                    (True, True): common,
                    (True, False): only_join,
                    (False, True): only_split,
                },
            )
            self.assertEqual(
                sum(r["join"][1] < r["split"][1] for r in matched.values()), faster
            )

    def test_http_work_bytes_and_latency(self):
        # Only quote/page payloads are retained. Split saves also returned "ok".
        for d, expected, requests in [
            (
                self.base,
                {
                    "page": (15937, 59469.5),
                    "split-html": (15102, 94159.5),
                    "split-json": (10662, 91137.5),
                    "join-html": (15102, 55567),
                    "join-json": (10662, 53673.5),
                },
                320,
            ),
            (
                self.cross,
                {
                    "split-html": (30204, 95150),
                    "split-json": (21324, 94255),
                    "join-html": (30204, 58514.5),
                    "join-json": (21324, 58369),
                },
                480,
            ),
        ]:
            sizes = Counter()
            times = defaultdict(list)
            count = 0
            for _, _, step, name, m in series(d):
                count += 1 + int(m["hits"][0] != m["hits"][1])
                sizes[name] += len(m["body"].encode("utf8"))
                if step in DUE:
                    times[name].append(m["us"][2])
            self.assertEqual(count, requests)
            self.assertEqual(
                {name: (size, median(times[name])) for name, size in sizes.items()},
                expected,
            )

    def test_alternate_clock_includes_pre_signal_write(self):
        # A post-hoc cutoff on the write request, separate from the planned
        # post-signal deadline. Both recorded intervals truncate microseconds.
        for data, expected in (
            (self.base, dict.fromkeys(METHODS, 0)),
            (
                self.cross,
                {"join-html": 8, "join-json": 9, "split-html": 0, "split-json": 0},
            ),
        ):
            totals = Counter()
            for _, _, step, name, m in series(data):
                if step not in DUE or name == "page":
                    continue
                elapsed = m["writeUs"] + m["us"][2]
                self.assertNotIn(elapsed, (99998, 99999))
                totals[name] += int(
                    elapsed < 100000
                    and m["view"]["seen"].get("agent") == total(PLAN[step - 1])
                )
            self.assertEqual(dict(totals), expected)
