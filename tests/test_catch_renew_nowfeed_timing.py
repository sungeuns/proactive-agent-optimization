"""Recompute the preregistered NowFeed trial from seller and browser traces only."""

import json
import random
import re
import unittest
from collections import Counter
from datetime import datetime, timezone

from optional import catch_renew_nowfeed as trial

# Independent transcription of research/catch-renew-nowfeed-plan.ko.md.
CHOICES = (0, 4, 5, 5, 0, 16, -9, 6, 4, 9, 2, 14, 0, 19, 1, 1, 5, -15, 4, 13)
CASES = (
    (0, 4, 5),
    (5, 6, 5),
    (0, 4, 5),
    (6, 9, 9),
    (4, 9, 9),
    (9, 9, 9),
    (0, 5, 0),
    (16, 0, 6),
    (6, -9, 6),
    (6, 5, 5),
    (4, 0, 0),
    (0, 19, 19),
)
MODES = ("stable", "id", "link", "both")
READERS = {f"{reader}_{mode}" for reader in ("hermes", "blog") for mode in MODES}
TRACKS = READERS | {"blind", "prior", "page", "html", "json"}
CAP = 280000


def rates():
    rng = random.Random(847213)
    return [
        None,
        *[p for group in CASES for p in group],
        *[rng.choice(CHOICES) for _ in range(48)],
        0,
    ]


def amount(discount):
    # The single-item tier changes display markup but cannot discount a pair.
    return 97000 + 2 * 96000 * (100 - max(0, discount or 0)) // 100


def articles(rows, prices):
    # Scan the full earlier history backwards, without using the production stack.
    prior = []
    for row, total in zip(rows, prices, strict=True):
        if prior and prior[-1] == total:
            yield None
            continue
        peaks = []
        highest = total
        for revision in range(len(prior), 0, -1):
            if prior[revision - 1] > highest:
                highest = prior[revision - 1]
                peaks.append([revision, highest])
        prior.append(total)
        yield {
            "channel": "Demo",
            "rev": len(prior),
            "amount": total,
            "at": json.loads(row["source"])["at"],
            "peaks": peaks,
        }


class NowFeedTimingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = trial.frozen()
        cls.rows = cls.data["trial"]
        cls.rates = rates()
        cls.prices = list(map(amount, cls.rates))
        cls.expected = list(articles(cls.rows, cls.prices))
        cls.checks = range(0, 85, 3)

    def assert_cart(self, raw, total):
        frame = json.loads(raw)
        self.assertEqual(frame["series"], "Lab1")
        self.assertEqual(frame["terms"], "guest-KRW-no-coupon-no-tax-no-shipping-v1")
        self.assertEqual(frame["rev"], 1)
        self.assertEqual(frame["until"], frame["at"] + 60000)
        day = (
            datetime.fromtimestamp(frame["at"] / 1000, timezone.utc).date().isoformat()
        )
        self.assertEqual(
            frame["quote"],
            {
                "shop": "Lab",
                "skus": ["A", "B"],
                "day": day,
                "price_minor": [96000, 97000],
                "basket_minor": total,
                "lines": [["A", 2, total - 97000], ["B", 1, 97000]],
            },
        )
        return frame["at"]

    def test_registration_84_saves_and_closing_cart(self):
        self.assertEqual([r["t"] for r in self.rows], list(range(86)))
        self.assertEqual([r["t"] for r in self.rows if "scan" in r], list(self.checks))
        self.assertEqual(len(self.checks), 29)
        self.assertEqual(self.prices[0], 289000)
        self.assertGreaterEqual(CAP, self.prices[-2])
        self.assertEqual(self.prices[-1], 289000)
        prior = 0
        for t, record in enumerate(self.rows):
            with self.subTest(t=t):
                pct = self.rates[t]
                if t:
                    self.assertEqual(len(record["signal"]), 2)
                    self.assertTrue(
                        all(type(n) is int and n > 0 for n in record["signal"])
                    )
                else:
                    self.assertIsNone(record["signal"])
                markup = record["page"]
                visible = [
                    int(v.replace(",", ""))
                    for v in re.findall(r"&#8361;</span>([0-9,]+)</bdi>", markup)
                ]
                unit = 960 * (100 - abs(pct or 0))
                self.assertEqual(
                    visible, [96000, unit, 97000] if (pct or 0) < 0 else [96000, 97000]
                )
                surface = re.findall(r"<p>(.*?)</p>", markup)
                tier = 1 if (pct or 0) < 0 else 2
                self.assertEqual(
                    surface,
                    [
                        f"Title Range Discount QuotePulse local {tier} {abs(pct)}% &#8361;{unit:,}"
                        if pct
                        else ""
                    ],
                )
                total = self.prices[t]
                at = self.assert_cart(record["source"], total)
                order = [prior, record["start"], at, record["ready"]]
                if t in self.checks:
                    verified = self.assert_cart(record["verify"], total)
                    self.assertGreater(verified, at)
                    order.extend(
                        [
                            record["inbox"],
                            verified,
                            record["fresh"],
                            record["view"]["stamp"],
                            record["ack"],
                            record["clear"],
                        ]
                    )
                else:
                    self.assertFalse(
                        {"log", "answer", "view", "verify", "inbox", "fresh", "ack"}
                        & record.keys()
                    )
                self.assertEqual(order, sorted(order))
                prior = order[-1]

    def test_all_notice_revisions_and_retained_history(self):
        self.assertEqual([r["published"] for r in self.rows], self.expected)
        self.assertEqual(sum(bool(v) for v in self.expected), 68)
        self.assertEqual(self.expected[-1]["rev"], 68)
        self.assertEqual(self.expected[-1]["peaks"], [])
        self.assertIsNone(self.expected[1])
        self.assertIsNone(self.expected[18])

    def test_eight_subscription_streams_and_logged_fetches(self):
        # The two readers key notices differently. Build their encountered sets
        # from the link suffix or entry ID respectively. Hermes primes silently.
        identities = {name: set() for name in READERS}
        seen = Counter()
        frame = None
        for t, item in enumerate(self.rows):
            frame = self.expected[t] or frame
            if t not in self.checks:
                continue
            self.assertEqual(set(item["scan"]), READERS)
            files = Counter({f"/{mode}/atom.xml": 2 for mode in MODES})
            for k, results in item["scan"].items():
                reader, mode = k.split("_")
                rev = frame["rev"]
                path = (
                    mode
                    + "/offer"
                    + (f"-{rev}" if mode in ("link", "both") else "")
                    + ".html"
                )
                entry = f"Demo/{rev}" if mode in ("id", "both") else "Demo"
                key = path if reader == "blog" else entry
                new = key not in identities[k] and (t != 0 or reader == "blog")
                identities[k].add(key)
                self.assertGreater(results["ns"], 0)
                self.assertEqual(results["row"], frame if new else None)
                self.assertEqual(results["links"], [path] if new else [])
                self.assertEqual(
                    results["title"],
                    f"## Demo revision {rev}" if new and reader == "hermes" else "",
                )
                if new:
                    files["/" + path] += 1
                    if t:
                        seen[k] += 1
            self.assertTrue(
                all(code == 200 and size > 0 for path, code, size in item["log"])
            )
            self.assertEqual(Counter(p for p, _, _ in item["log"]), files)
        self.assertEqual(
            seen, Counter(blog_link=27, blog_both=27, hermes_id=27, hermes_both=27)
        )

    def test_budget_entries_and_every_screen(self):
        # Find the connected runs in the full price series, independently of
        # when a reader ran or which higher totals were retained.
        starts = [
            i
            for i in range(1, len(self.rows))
            if self.prices[i] <= CAP < self.prices[i - 1]
        ]
        ends = [
            i
            for i in range(1, len(self.rows))
            if self.prices[i - 1] <= CAP < self.prices[i]
        ]
        windows = list(zip(starts, ends, strict=True))
        active = {t: (a, b) for a, b in windows for t in range(a, b)}
        available = {active[t][0] for t in self.checks if t in active}
        self.assertEqual(len(starts), 21)
        self.assertEqual(set(starts) - available, {20, 22, 52, 58, 64, 67, 74, 76})
        self.assertEqual(len(available), 13)
        seen = {name: [] for name in TRACKS}
        duplicates = {name: [] for name in TRACKS}
        elapsed = {name: [] for name in TRACKS}
        from_entry = {name: [] for name in TRACKS}
        inbox = Counter()
        previous = {}
        revision = 0
        for t, row in enumerate(self.rows):
            revision += int(self.expected[t] is not None)
            if t not in self.checks:
                continue
            decisions = {}
            for name in TRACKS:
                key = "blog_both" if name in ("prior", "blind") else name
                if t and key in READERS and not row["scan"][key]["links"]:
                    continue
                if t:
                    inbox[name] += 1
                if not t:
                    result = "registered"
                else:
                    last, rev = previous[name]
                    if rev == revision:
                        result = "repeat"
                    elif self.prices[t] > CAP:
                        result = "high"
                    elif self.prices[last] > CAP:
                        result = "drop"
                    elif name == "blind":
                        result = "again"
                    elif (
                        name not in ("prior", "page", "json")
                        and max(self.prices[last + 1 : t + 1]) > CAP
                    ):
                        result = "return"
                    else:
                        result = "continuing"
                previous[name] = (t, revision)
                decisions[name] = result
            self.assertEqual(row["answer"], decisions)
            should_show = {
                name: self.prices[t]
                for name, why in decisions.items()
                if why in ("drop", "return", "again")
            }
            self.assertEqual(row["view"]["seen"], should_show)
            self.assertEqual(row["view"]["foreground"], "visible")
            for name in should_show:
                a, b = active[t]
                self.assertLess(row["ack"], row["start"] + 1500)
                self.assertLess(row["ack"], self.rows[b]["start"])
                if a in seen[name]:
                    duplicates[name].append(t)
                else:
                    seen[name].append(a)
                    elapsed[name].append(row["ack"] - row["start"])
                    from_entry[name].append(row["ack"] - self.rows[a]["start"])
        self.assertEqual(set(seen["blog_both"]), available)
        self.assertEqual(set(seen["hermes_both"]), available)
        self.assertEqual(seen["html"], seen["blog_both"])
        self.assertEqual(seen["page"], seen["json"])
        self.assertEqual(seen["prior"], seen["page"])
        self.assertEqual(available - set(seen["prior"]), {9, 14, 27, 39, 42})
        self.assertEqual(
            {k: v for k, v in duplicates.items() if v}, {"blind": [6, 12, 30]}
        )
        stats = trial.score(self.data)
        self.assertEqual(stats["revisions"], revision)
        self.assertEqual(stats["intervals"], windows)
        self.assertEqual(stats["seen"], sorted(available))
        self.assertEqual(set(stats["stats"]), TRACKS)
        for name, counts in stats["stats"].items():
            self.assertEqual(
                counts,
                {
                    "inbox": inbox[name],
                    "hits": seen[name],
                    "duplicate": duplicates[name],
                    "time": elapsed[name],
                    "from_start": from_entry[name],
                    "wrong": [],
                    "late": [],
                },
            )

    def test_synthetic_host_deadline_boundaries(self):
        # Change only an in-memory copy of the final checkout timeline. The
        # original foreground frames stay intact. These are scoring controls.
        from copy import deepcopy

        for deadline in (900, 1500):
            for early in (0, 1):
                sample = deepcopy(self.data)
                last, end = sample["trial"][-2:]
                self.assertEqual(last["t"], 84)
                self.assertLess(last["ack"] - last["start"], deadline - 1)
                last["clear"] = last["ack"] = last["start"] + deadline - early
                new_end = last["start"] + (900 if deadline == 900 else 1800)
                delta = new_end - end["start"]
                end["start"] = new_end
                end["ready"] += delta
                source = json.loads(end["source"])
                for name in ("at", "until"):
                    source[name] += delta
                end["source"] = json.dumps(source, separators=(",", ":"))
                end["published"]["at"] = source["at"]
                observed = trial.score(sample)["stats"]["blog_both"]
                self.assertEqual(84 in observed["hits"], bool(early))
                self.assertEqual(observed["late"], [] if early else [84])
