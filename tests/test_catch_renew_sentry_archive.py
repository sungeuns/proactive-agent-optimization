"""Reconstruct Sentry without using its policy, parser or production scorer.

The archive has calibrated frame labels, not individual screen images. The
price-change boundary is the seller's changed timestamp, never a notice time.
All counts and deadlines below are specific to this recorded experiment.
"""

import copy
import csv
import hashlib
import io
import json
import unittest
from collections import Counter, defaultdict
from itertools import chain, pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "results/measured/catch-renew-sentry.json"
DIGEST = "da0a834d929c70c956ae2ba14264c9f91669ebc3d4590d7e65961b45cc9b8975"
APP = "bc7ff7a5e07ad2d6343fcb63b86833fef6513b89367f807d636fea13467d6f1e"
ZONES = ("63122", "04524")
MODES = ("once", "cart", "site", "zone", "read", "mixed")
HEADER = "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms"
# Unit price, the two shipping fees, and the number of reserved units.
LOW = (95000, 4000, 4000, 0)
HIGH = (100000, 4000, 4000, 0)
CARD = (96000, 4000, 4000, 0)
RAISE = (96000, 4001, 4000, 0)
SCENES = {
    "steady": [],
    "fee": [RAISE],
    "edge": [(96000, 4000, 4001, 0)],
    "unit": [HIGH],
    "lost": [RAISE],
    "silent": [RAISE],
    "held": [(96000, 4000, 4000, 1)],
    "restored": [RAISE, CARD],
    "visible": [RAISE],
    "dropped": [RAISE],
    "slow": [RAISE],
    "final": [RAISE],
}


def state_at(case, stamp):
    """Actual edits include the change that was intentionally never published."""
    states = [LOW, HIGH, CARD, *SCENES[case["scene"]]]
    return next(
        state
        for (_, changed, _, _), state in reversed(
            list(zip(case["edits"], states, strict=True))
        )
        if changed <= stamp
    )


def terms(state, z):
    return state[0], state[z + 1], not state[3]


def public(row, z):
    return row[2], row[3][z], row[4]


def reference(c, lane):
    """Classify each observed card against the seller at that sample, per zone."""
    z = ZONES.index(lane["zone"])
    expected = terms(CARD, z)
    shown = [t for name, ts in lane["frames"] if name == "expected" for t in ts]
    invalid = [t for t in shown if terms(state_at(c, t), z) != expected]
    return shown, invalid


def first_stop(c, lane):
    mode, zone = lane["mode"], lane["zone"]
    z = ZONES.index(zone)
    candidates = []
    if mode in {"site", "zone"}:
        for n in c["notices"]:
            if "delivered" not in n:
                continue
            if mode == "site":
                candidates.append((n["delivered"], "revision"))
            elif public(n["row"], z) != terms(CARD, z):
                candidates.append((n["delivered"], "terms"))
    if mode in {"read", "mixed"}:
        candidates.extend(
            (t, "terms")
            for _, t, _, row in c["reads"]
            if public(row, z) != terms(CARD, z)
        )
    if mode in {"cart", "mixed"}:
        for s in c["spots"]:
            t, g = s["checks"][zone]
            if g["cart"] != [201, 96000, 4000, 100000]:
                candidates.append((t, "cart"))
    return min(candidates, default=(None, None))


class SentryArchive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = ARCHIVE.read_bytes()
        if hashlib.sha256(raw).hexdigest() != DIGEST:
            raise ValueError("Sentry archive changed")
        cls.data = json.loads(raw)
        cls.cases = [c for part in cls.data["main"] for c in part["cases"]]

    def test_experiment_identity(self):
        for name, digest in self.data["inputs"].items():
            self.assertEqual(
                hashlib.sha256((ROOT / name).read_bytes()).hexdigest(), digest, name
            )
        self.assertEqual([c["scene"] for c in self.cases], list(SCENES))
        self.assertEqual(len(self.data["main"]), 3)
        for index, group in enumerate(self.data["main"]):
            self.assertEqual(group["app"], APP)
            self.assertEqual(group["part"], index)
            self.assertEqual(group["initial"], [1, 1, 0])
            self.assertEqual(group["end"], [0, 0, 0])
            self.assertEqual(len(group["cases"]), 4)
            self.assertEqual(group["versions"]["woocommerce"], "11.4.1")
        self.assertEqual(sum(c["scans"] for c in self.cases), 1196)

    def calibration(self, cases):
        # Same item/amount/revision should have an identical hash across servers.
        known = {}
        for c in cases:
            rev = c["head"] + 3
            keys = {
                "blank": None,
                "expected": (rev, 101, 100000),
                "old": (rev - 1, 101, 100000),
                "item": (rev, 102, 100000),
                "wrong": (rev, 101, 100001),
            }
            self.assertEqual(len(c["templates"]), 12)
            for mapping in c["templates"]:
                self.assertCountEqual(mapping.values(), keys.keys())
                for digest, kind in mapping.items():
                    self.assertRegex(digest, "^[a-f0-9]{64}$")
                    self.assertEqual(known.setdefault(keys[kind], digest), digest)
        self.assertEqual(len(set(known.values())), len(known))
        return len(known)

    def test_cross_server_reference_reuse(self):
        self.assertEqual(self.calibration(self.cases), 26)

    def cart(self, c, g, z):
        self.assertLessEqual(g["begin"], g["start"])
        self.assertLessEqual(g["start"], g["finish"])
        current = state_at(c, g["begin"])
        self.assertEqual(state_at(c, g["finish"]), current)
        unit, fee, available = terms(current, z)
        self.assertEqual(g["public"], [unit, True, True])
        self.assertEqual(g["counts"], [1, 1, int(not available)])
        self.assertTrue(all(type(x) is int for x in g["cart"]))
        self.assertEqual(
            g["cart"], [201, unit, fee, unit + fee] if available else [400]
        )
        return unit + fee if available else None

    def publications(self, c):
        scene = c["scene"]
        states = [LOW, HIGH, CARD, *SCENES[scene]]
        self.assertEqual(len(c["edits"]), len(states))
        self.assertTrue(
            c["start"] < c["ready"] < c["open"] < c["end"] < c["start"] + 8000
        )
        published = []
        previous = 0
        channels = []
        for zone in ZONES:
            rows = list(csv.reader(io.StringIO(c["latest"][zone])))
            self.assertEqual(rows[0], HEADER.split(","))
            self.assertEqual(
                len(rows) - 1, c["head"] + len(states) - int(scene == "silent")
            )
            channels.append(rows[c["head"] + 1 :])
        for i, (edit, state) in enumerate(zip(c["edits"], states, strict=True)):
            begin, changed, counts, end = edit
            self.assertTrue(previous <= begin <= changed <= end)
            previous = end
            self.assertEqual(counts, [1, 1, state[3]])
            if i < 3:
                self.assertLessEqual(end, c["start"])
            else:
                self.assertLessEqual(c["ready"], begin)
                if scene in ("visible", "slow", "dropped", "final"):
                    self.assertGreaterEqual(
                        begin - c["open"], 900 if scene == "final" else 100
                    )
                else:
                    self.assertLessEqual(end, c["open"])
                if scene == "silent":
                    continue
            rev = c["head"] + i + 1
            stamp = int(channels[0][i][4])
            self.assertTrue(changed <= stamp <= end)
            for z, zone in enumerate(ZONES):
                expected = [
                    rev,
                    stamp,
                    state[0],
                    state[z + 1],
                    1 - state[3],
                    stamp + 30000,
                ]
                self.assertEqual(
                    channels[z][i], ["PocketLab", "CL-101", zone, *map(str, expected)]
                )
            published.append(
                [rev, stamp, state[0], list(state[1:3]), not state[3], stamp + 30000]
            )
        self.assertEqual(c["first"], published[2])
        self.assertEqual([v["row"] for v in c["notices"]], published[3:])
        delivered = []
        last = 0
        for edit, notice in zip(c["edits"][3:], c["notices"]):
            observed = notice["observed"]
            self.assertTrue(last <= observed <= c["end"])
            self.assertLessEqual(notice["row"][1], observed)
            if edit[-1] <= c["open"]:
                # Synchronous edits finish before the host starts scanning.
                self.assertLessEqual(edit[-1], observed)
            last = observed
            lost = scene in ("lost", "dropped")
            self.assertEqual("delivered" not in notice, lost)
            if not lost:
                self.assertGreaterEqual(
                    notice["delivered"] - observed, 400 if scene == "slow" else 0
                )
                delivered.append(notice["delivered"])
        self.assertEqual(delivered, sorted(delivered))
        reads = c["reads"]
        previous = c["ready"]
        scheduled = []
        for start, finish, why, row in reads:
            self.assertTrue(previous <= start <= finish <= c["end"])
            previous = finish
            self.assertIn(why, ("scheduled", "signal"))
            available = [c["first"]] + [
                v["row"] for v in c["notices"] if v["observed"] <= start
            ]
            self.assertEqual(row, available[-1])
            if why == "scheduled":
                scheduled.append((start, finish))
        signal = [row for row in reads if row[2] == "signal"]
        self.assertEqual(len(signal), len(delivered))
        for i, (t, read) in enumerate(zip(delivered, signal, strict=True)):
            self.assertLessEqual(t, read[0])
            if i + 1 < len(delivered):
                self.assertLessEqual(read[1], delivered[i + 1])
        self.assertEqual(len(scheduled), 2)
        self.assertLess(scheduled[0][1], c["open"])
        self.assertGreaterEqual(scheduled[1][0], c["open"] + 600)
        self.assertEqual(len(c["spots"]), 2)
        for j, (s, (start, finish)) in enumerate(
            zip(c["spots"], scheduled, strict=True)
        ):
            self.assertTrue(c["ready"] <= s["begin"] <= start)
            self.assertEqual(set(s["checks"]), set(ZONES))
            for z, zone in enumerate(ZONES):
                seen, g = s["checks"][zone]
                self.assertTrue(finish <= g["begin"] <= g["finish"] <= seen <= c["end"])
                if not j:
                    self.assertLessEqual(seen, c["open"])
                    if scene == "edge":
                        self.assertLessEqual(seen, c["edits"][-1][0])
                self.cart(c, g, z)
        for z, zone in enumerate(ZONES):
            first, last = c["initial"][zone], c["truth"][zone]
            self.assertTrue(
                c["start"] <= first["begin"] <= first["finish"] <= c["ready"]
            )
            self.assertGreaterEqual(last["begin"], c["end"])
            self.assertEqual(self.cart(c, first, z), 100000)
            self.cart(c, last, z)

    def test_cart_and_publication_timeline(self):
        for part in self.data["main"]:
            prior = {z: HEADER + "\n" for z in ZONES}
            for c in part["cases"]:
                self.publications(c)
                for z in ZONES:
                    self.assertTrue(c["latest"][z].startswith(prior[z]))
                    self.assertEqual(c["head"], prior[z].count("\n") - 1)
                    prior[z] = c["latest"][z]
        self.assertEqual(sum(len(c["edits"]) for c in self.cases), 48)
        self.assertEqual(sum(len(c["notices"]) for c in self.cases), 11)
        self.assertEqual(sum(len(c["reads"]) for c in self.cases), 33)

    def test_notices_and_restored_price(self):
        by = {c["scene"]: c for c in self.cases}
        restored = by["restored"]
        old, new = restored["notices"]
        self.assertEqual((old["row"][0], new["row"][0]), (15, 16))
        self.assertLessEqual(new["observed"], old["delivered"])
        # Stale content arrived first, after the newer version was observable.
        self.assertEqual([x[3][0] for x in restored["reads"]], [16] * 4)
        for mode, want in (("zone", "terms"), ("read", None), ("mixed", None)):
            lane = next(
                x
                for x in restored["lanes"]
                if x["mode"] == mode and x["zone"] == ZONES[0]
            )
            self.assertEqual(lane.get("stopped"), want)
        for scene in ("lost", "dropped"):
            self.assertNotIn("delivered", by[scene]["notices"][0])
        self.assertEqual(by["silent"]["notices"], [])
        self.assertEqual(by["silent"]["truth"]["63122"]["cart"][-1], 100001)
        slow = by["slow"]
        event = slow["notices"][0]
        self.assertEqual(event["delivered"] - event["observed"], 412)
        self.assertLess(slow["reads"][1][1], event["delivered"])

    def lane(self, c, x):
        rev = c["head"] + 3
        self.assertEqual(
            x["card"],
            {
                "status": "ready",
                "revision": rev,
                "sku": "CL-101",
                "currency": "KRW",
                "total": 100000,
                "until": c["first"][-1],
            },
        )
        self.assertTrue(c["initial"][x["zone"]]["finish"] <= x["send"] <= c["ready"])
        self.assertTrue(
            c["open"] <= x["opened"] < x["end"] <= c["end"] < x["card"]["until"]
        )
        self.assertTrue(c["ready"] <= x["close"] <= x["closed"] <= x["end"])
        self.assertEqual(x["queued"], [1, 0, 1])
        self.assertEqual(x["empty"], [0, 0, 0])
        self.assertEqual(x["after"], "empty")
        before = x["close"] < c["open"]
        self.assertEqual(x["paused"], [1, 0, int(not before)])
        if before:
            self.assertLessEqual(x["closed"], c["open"])
        frames = x["frames"]
        self.assertIn(
            [name for name, _ in frames], (["blank"], ["blank", "expected", "blank"])
        )
        self.assertTrue(all(ts for _, ts in frames))
        samples = list(chain.from_iterable(ts for _, ts in frames))
        self.assertEqual(len(samples), c["scans"])
        self.assertTrue(all(type(t) is int for t in samples))
        self.assertTrue(all(t < u for t, u in pairwise(samples)))
        self.assertTrue(c["ready"] <= samples[0] < c["open"])
        self.assertTrue(x["closed"] <= samples[-1] <= x["end"] < c["start"] + 8000)
        shown, bad = reference(c, x)
        self.assertTrue(all(x["opened"] <= t <= x["close"] for t in shown))
        self.assertEqual(bool(shown), not before)
        trigger, reason = first_stop(c, x)
        self.assertEqual(x.get("stopped"), reason)
        ack = x["ack"] == "confirmed"
        if reason:
            self.assertLessEqual(trigger, x["close"])
            self.assertEqual(x["ack"], "stale")
            self.assertNotIn("evidence", x)
        else:
            self.assertTrue(ack and len(shown) >= 2)
            gap = max(b - a for a, b in pairwise(shown))
            self.assertTrue(gap <= 150 and shown[-1] - shown[0] >= 1000)
            self.assertEqual(x["evidence"], [shown[0], shown[-1], len(shown), gap, rev])
        wanted = c["truth"][x["zone"]]["cart"] == [201, 96000, 4000, 100000]
        at_open = terms(state_at(c, c["open"]), ZONES.index(x["zone"])) == (
            96000,
            4000,
            True,
        )
        good = len(shown) - len(bad)
        self.assertEqual(bad, shown[good:])
        pre = (
            not wanted
            and at_open
            and good >= 2
            and shown[good - 1] - shown[0] >= 1000
            and max(b - a for a, b in pairwise(shown[:good])) <= 150
        )
        outcome = Counter(
            expected=int(wanted),
            hit=int(ack and wanted and not bad),
            queued_bad=int(not at_open),
            blocked=int(not at_open and not shown),
            during=int(at_open and not wanted),
            pre_full=int(pre),
            wrong=int(bool(bad)),
            wrong_ack=int(ack and bool(bad)),
            ack=int(ack),
            count=len(samples),
            valid_samples=good,
            wrong_samples=len(bad),
            paused_out=int(before),
        )
        return outcome, samples

    def test_facts_by_sample_and_queue(self):
        by = defaultdict(Counter)
        for index, c in enumerate(self.cases):
            self.assertEqual(len(c["lanes"]), 12)
            times = []
            for k, x in enumerate(c["lanes"]):
                self.assertEqual(
                    (x["mode"], x["zone"]), (MODES[(index + k // 2) % 6], ZONES[k % 2])
                )
                metrics, seq = self.lane(c, x)
                by[x["mode"]].update(metrics)
                times.append(seq)
            # One host sampled all twelve surfaces serially on every scan.
            merged = chain.from_iterable(zip(*times, strict=True))
            self.assertTrue(all(a <= b for a, b in pairwise(merged)))
        fields = (
            "hit",
            "blocked",
            "wrong",
            "wrong_ack",
            "ack",
            "valid_samples",
            "wrong_samples",
            "paused_out",
        )
        table = {
            "once": (12, 0, 12, 12, 24, 1088, 920, 0),
            "cart": (12, 7, 5, 1, 13, 1088, 168, 7),
            "site": (5, 6, 6, 3, 8, 608, 264, 10),
            "zone": (11, 6, 6, 3, 14, 1008, 264, 7),
            "read": (12, 7, 5, 1, 13, 1088, 121, 7),
            "mixed": (12, 8, 4, 0, 12, 1088, 40, 8),
        }
        for mode, counts in by.items():
            self.assertEqual(tuple(counts[k] for k in fields), table[mode])
            self.assertEqual(
                [
                    counts[k]
                    for k in ("expected", "queued_bad", "during", "pre_full", "count")
                ],
                [12, 8, 4, 0, 2392],
            )

    def test_invalid_exposure_is_measured_from_edit_not_notice(self):
        delays = []
        for c in self.cases[-4:]:
            x = next(
                v for v in c["lanes"] if v["mode"] == "mixed" and v["zone"] == ZONES[0]
            )
            changed = c["edits"][-1][1]
            shown, wrong = reference(c, x)
            blank = x["frames"][-1][1][0]
            self.assertLess(shown[0], changed)
            self.assertLessEqual(wrong[0], blank)
            self.assertEqual(x["ack"], "stale")
            delays.append((len(wrong), wrong[-1] - changed, blank - changed))
        self.assertEqual(
            delays, [(1, 7, 46), (18, 300, 321), (20, 338, 359), (1, 2, 28)]
        )

    def test_thousand_ms_of_open_queue_is_not_a_thousand_ms_of_valid_cards(self):
        c = self.cases[-1]
        changed = c["edits"][-1][1]
        self.assertEqual(changed - c["open"], 1051)
        intervals = []
        for lane in c["lanes"]:
            if lane["zone"] != "63122":
                continue
            shown, wrong = reference(c, lane)
            self.assertTrue(wrong)
            before = [t for t in shown if t < changed]
            intervals.append(before[-1] - before[0])
        self.assertEqual(sorted(intervals), [972, 972, 973, 974, 975, 975])
        # Synthetic boundary probes exercise the inclusive cutoff, even if no
        # actual pixel was sampled during the exact millisecond of the edit.
        boundary = [changed - 1, changed, changed + 1]
        for z, affected in (("63122", boundary[1:]), ("04524", [])):
            _, bad = reference(c, {"zone": z, "frames": [["expected", boundary]]})
            self.assertEqual(bad, affected)

    def test_out_of_order_and_stale_publications_are_rejected(self):
        for name in (
            "reverse",
            "older_read",
            "early",
            "missing",
            "stale_fee",
            "blocked",
        ):
            with self.subTest(name=name), self.assertRaises(AssertionError):
                case = copy.deepcopy(self.cases[7])
                old, new = case["notices"]
                if name == "reverse":
                    case["notices"].reverse()
                elif name == "older_read":
                    case["reads"][0][3] = old["row"]
                elif name == "early":
                    new["delivered"] = new["observed"] - 1
                elif name == "missing":
                    del old["delivered"]
                elif name == "stale_fee":
                    new["row"][3][0] = 4001
                else:
                    case = copy.deepcopy(self.cases[6])
                    case["truth"][ZONES[0]]["cart"] = [201, 96000, 4000, 100000]
                self.publications(case)

    def test_reject_changed_timing_and_price_without_using_file_hash(self):
        for key in (
            "scans",
            "opened",
            "evidence",
            "gap",
            "stamp",
            "wrong_tag",
            "queued",
            "paused",
            "closed",
            "after",
            "ack",
            "total",
            "order",
            "after_close",
            "template",
            "notice",
            "cart",
            "expiry",
        ):
            with self.subTest(key=key), self.assertRaises(AssertionError):
                a, b, c = copy.deepcopy(self.cases[:3])
                x = a["lanes"][0]
                if key == "scans":
                    a["scans"] = 0
                if key == "opened":
                    x["opened"] = x["evidence"][1]
                if key == "evidence":
                    x["evidence"].append(0)
                if key == "gap":
                    x["evidence"][3] += 1
                if key == "stamp":
                    x["frames"][1][1].reverse()
                if key == "wrong_tag":
                    x["frames"][1][0] = "wrong"
                if key == "queued":
                    x["queued"][1:] = [1, 0]
                if key == "paused":
                    x["paused"][2] = 0
                if key == "closed":
                    x["closed"] = x["end"] + 1
                if key == "after":
                    x["after"] = "ready"
                if key == "ack":
                    x["ack"] = "stale"
                if key == "total":
                    x["card"]["total"] += 1
                if key == "order":
                    b["reads"][0], b["reads"][1] = b["reads"][1], b["reads"][0]
                if key == "after_close":
                    closed = b["lanes"][0]
                    ts = closed["frames"][0][1]
                    j = next(i for i, t in enumerate(ts) if t > b["open"])
                    closed["frames"] = [
                        ["blank", ts[:j]],
                        ["expected", ts[j : j + 1]],
                        ["blank", ts[j + 1 :]],
                    ]
                if key == "template":
                    c["templates"][1] = a["templates"][0]
                if key == "notice":
                    c["notices"][0]["observed"] = c["notices"][0]["row"][1]
                if key == "cart":
                    b["truth"]["63122"]["cart"][3] -= 1
                if key == "expiry":
                    x["card"]["until"] += 1
                self.calibration([a, b, c])
                for case in (a, b, c):
                    self.publications(case)
                    self.lane(case, case["lanes"][0])
