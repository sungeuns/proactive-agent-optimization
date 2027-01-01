"""Offline cross-check of the second NowFeed capture, independent of its selectors."""

import json
import random
import re
import unittest
from collections import Counter
from copy import deepcopy
from itertools import pairwise

from optional import catch_renew_nowfeed_drop as experiment
from tests import test_catch_renew_nowfeed_timing as prereg

CAP = 280000
PERIOD = 1200
DUE = 1000


def plan():
    rng = random.Random(13993)
    return [*prereg.rates()[:-1], *[rng.choice(prereg.CHOICES) for _ in range(45)], 0]


def reads(prices):
    # Index in all public price drops, not index among personal matches.
    drop = [i for i in range(1, 130) if prices[i] < prices[i - 1]]
    cheap = [i for i in drop if prices[i] <= CAP]
    crossing = [i for i in cheap if prices[i - 1] > CAP]
    retained = set(crossing) - set(drop[4::5])
    poll = {
        f"poll{phase}": {i for i in range(1, 130) if i % 3 == phase}
        for phase in range(3)
    }
    return {
        **poll,
        "blog": set(drop),
        "hermes": set(drop),
        "cheap": set(cheap),
        "private": set(crossing),
        "loss": retained,
        "backup": retained | poll["poll0"],
    }


class NowFeedDropTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = experiment.frozen()
        cls.rows = cls.data["trial"]
        cls.rates = plan()
        cls.prices = list(map(prereg.amount, cls.rates))
        cls.versions = list(prereg.articles(cls.rows, cls.prices))
        cls.selected = reads(cls.prices)
        cls.metrics = experiment.score(cls.data)

    def test_repeated_84_new_45_and_separate_closing_request(self):
        original = prereg.trial.frozen()
        self.assertEqual(self.data["plugin"], original["plugin"])
        self.assertEqual([r["t"] for r in self.rows], list(range(131)))
        self.assertEqual(self.rates[-1], 0)
        for t, r in enumerate(self.rows):
            value = self.prices[t]
            q = json.loads(r["source"])
            self.assertEqual(q["quote"]["basket_minor"], value)
            self.assertEqual(
                q["quote"]["lines"], [["A", 2, value - 97000], ["B", 1, 97000]]
            )
            self.assertEqual(q["quote"]["price_minor"], [96000, 97000])
            self.assertEqual(q["terms"], "guest-KRW-no-coupon-no-tax-no-shipping-v1")
            pct = self.rates[t]
            unit = 960 * (100 - abs(pct or 0))
            tier = 1 if (pct or 0) < 0 else 2
            self.assertEqual(
                re.findall("<p>(.*?)</p>", r["page"]),
                [
                    f"Title Range Discount QuotePulse local {tier} {abs(pct)}% &#8361;{unit:,}"
                    if pct
                    else ""
                ],
            )
            if t <= 84:
                previous = original["trial"][t]
                self.assertEqual(r["page"], previous["page"])
                self.assertEqual(
                    q["quote"]["lines"],
                    json.loads(previous["source"])["quote"]["lines"],
                )
            if t < 130:
                confirm = json.loads(r["verify"])
                self.assertGreater(confirm["at"], q["at"])
                self.assertEqual(confirm["quote"], q["quote"])
            else:
                self.assertIsNone(r["verify"])
                self.assertEqual(r["answer"], {})
                self.assertEqual(value, 289000)

    def test_public_hint_content_and_reader_results(self):
        self.assertEqual([r["published"] for r in self.rows], self.versions)
        self.assertEqual(sum(p is not None for p in self.versions), 104)
        sizes = {}
        for t, row in enumerate(self.rows):
            note = row["note"]
            expected = None
            frame = self.versions[t]
            if t and self.prices[t] < self.prices[t - 1]:
                expected = {k: frame[k] for k in ("at", "rev", "amount", "channel")}
                expected["previous"] = self.prices[t - 1]
                sizes[t] = len(json.dumps(expected, separators=(",", ":")).encode())
            self.assertEqual(note, expected)
            if t and expected is None:
                self.assertEqual(row["log"], [])
                self.assertEqual(row["scan"], {})
                continue
            self.assertEqual(set(row["scan"]), {"blog", "hermes"})
            article = f"both/offer-{frame['rev']}.html"
            for host, reader in row["scan"].items():
                fetched = t > 0 or host == "blog"
                self.assertEqual(reader["links"], [article] if fetched else [])
                self.assertEqual(reader["row"], frame if fetched else None)
                self.assertEqual(
                    reader["title"],
                    f"## Demo revision {frame['rev']}"
                    if t and host == "hermes"
                    else "",
                )
                self.assertGreater(reader["ns"], 0)
            files = Counter(path for path, _, _ in row["log"])
            self.assertEqual(files, {"/both/atom.xml": 2, "/" + article: 2 if t else 1})
            self.assertTrue(
                all(code == 200 and size > 0 for _, code, size in row["log"])
            )
        self.assertEqual(len(sizes), 51)
        self.assertEqual(sum(sizes.values()), 4077)
        self.assertEqual(sizes, self.metrics["notes"])
        self.assertEqual(self.metrics["revisions"], 104)

    def test_injected_loss_and_backup_overlap(self):
        drops = sorted(self.selected["blog"])
        self.assertEqual(drops[4::5], [9, 22, 39, 49, 60, 74, 91, 105, 118, 127])
        lost = self.selected["private"] - self.selected["loss"]
        self.assertEqual(lost, {9, 22, 39, 60, 74, 105})
        self.assertEqual(lost - self.selected["backup"], {22, 74})
        self.assertEqual(len(self.selected["loss"] & self.selected["poll0"]), 12)
        for t, row in enumerate(self.rows):
            selected = {
                key for key, moments in self.selected.items() if not t or t in moments
            }
            self.assertEqual(set(row["answer"]), selected)
        self.assertEqual(
            {k: len(v) for k, v in self.selected.items()},
            {
                "poll0": 43,
                "poll1": 43,
                "poll2": 43,
                "blog": 51,
                "hermes": 51,
                "cheap": 40,
                "private": 30,
                "loss": 24,
                "backup": 55,
            },
        )

    def test_deadlines_are_relative_to_scheduled_slot(self):
        last = 0
        for t, row in enumerate(self.rows):
            target = self.data["base"] + t * PERIOD
            source = json.loads(row["source"])
            timing = [
                last,
                target,
                row["start"],
                source["at"],
                row["ready"],
                row["inbox"],
            ]
            if row["verify"] is not None:
                timing.append(json.loads(row["verify"])["at"])
            timing.extend(
                [row["fresh"], row["view"]["stamp"], row["ack"], row["clear"]]
            )
            self.assertEqual(timing, sorted(timing), t)
            self.assertEqual(row["view"]["foreground"], "visible")
            self.assertLess(row["ack"], target + DUE, t)
            last = row["clear"]

    def test_each_visible_window_has_a_new_entry(self):
        # Full raw prices serve as a separate oracle, including all unobserved visits.
        intervals = {}
        for t, (before, after) in enumerate(pairwise(self.prices), 1):
            if after <= CAP < before:
                intervals[t] = next(
                    j for j in range(t + 1, len(self.rows)) if self.prices[j] > CAP
                )
        self.assertEqual(list(intervals.items()), self.metrics["intervals"])
        self.assertEqual(len(intervals), 30)
        self.assertEqual(sum(a <= 84 for a in intervals), 21)
        visible = {}
        for key, moments in self.selected.items():
            expected = {}
            last = 0
            self.assertEqual(self.rows[0]["answer"][key], "registered")
            for t in sorted(moments):
                tail = self.prices[last + 1 : t + 1]
                if all(x == self.prices[last] for x in tail):
                    why = "repeat"
                elif tail[-1] > CAP:
                    why = "high"
                elif self.prices[last] > CAP:
                    why = "drop"
                elif max(tail) > CAP:
                    why = "return"
                else:
                    why = "continuing"
                self.assertEqual(self.rows[t]["answer"][key], why, (t, key))
                last = t
            for entry, exit_at in intervals.items():
                first = min((t for t in moments if entry <= t < exit_at), default=None)
                if first is not None:
                    self.assertLess(
                        self.rows[first]["ack"], self.rows[exit_at]["start"]
                    )
                    expected[first] = entry
            visible[key] = expected
            self.assertEqual(
                self.metrics["stats"][key],
                {
                    "hits": list(expected.values()),
                    "seen": list(expected),
                    "checks": sorted(moments),
                    "lag": [
                        self.rows[i]["ack"] - self.rows[a]["start"]
                        for i, a in expected.items()
                    ],
                    "elapsed": [
                        self.rows[i]["ack"] - self.data["base"] - i * PERIOD
                        for i in expected
                    ],
                    "missing": [],
                    "late": [],
                    "duplicate": [],
                    "wrong": [],
                },
            )
        for t, row in enumerate(self.rows):
            self.assertEqual(
                row["view"]["seen"],
                {k: self.prices[t] for k, frames in visible.items() if t in frames},
            )
        self.assertEqual(
            {k: len(v) for k, v in visible.items()},
            {
                "poll0": 20,
                "poll1": 19,
                "poll2": 13,
                "blog": 30,
                "hermes": 30,
                "cheap": 30,
                "private": 30,
                "loss": 24,
                "backup": 28,
            },
        )
        self.assertEqual(
            {k: sum(t <= 84 for t in frames) for k, frames in visible.items()},
            {
                "poll0": 13,
                "poll1": 13,
                "poll2": 10,
                "blog": 21,
                "hermes": 21,
                "cheap": 21,
                "private": 21,
                "loss": 16,
                "backup": 19,
            },
        )

    def test_synthetic_score_controls_do_not_change_the_measurement(self):
        # Hold actual source and screen stamps fixed; vary the acknowledgment in
        # memory only. One millisecond relative to the slot is decisive.
        for offset in (DUE - 1, DUE):
            sample = deepcopy(self.data)
            item = sample["trial"][3]
            slot = sample["base"] + 3 * PERIOD
            item["start"] = slot + 1
            item["clear"] = item["ack"] = slot + offset
            observed = experiment.score(sample)["stats"]["private"]
            self.assertEqual(3 in observed["hits"], offset < DUE)
            self.assertEqual(observed["late"], [3] if offset == DUE else [])
        altered = deepcopy(self.data)
        outputs = altered["trial"][3]["view"]["seen"]
        del outputs["private"]
        outputs["blog"] += 1
        rescored = experiment.score(altered)["stats"]
        self.assertEqual(rescored["private"]["missing"], [3])
        self.assertEqual(rescored["blog"]["wrong"], [3])
        self.assertEqual(self.metrics["stats"]["private"]["missing"], [])
