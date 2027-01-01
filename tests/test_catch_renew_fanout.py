"""In-memory checks for anonymous cart grouping and the archived display trial."""

import copy
import json
import unittest
from collections import Counter
from contextlib import nullcontext
from itertools import pairwise
from statistics import median
from unittest.mock import Mock, patch

from optional import catch_renew_fanout as lab
from tools import offerwatch_renew_fanout as fan

NOW = 100000


def applicant(i, zone="63122"):
    return [
        ["PocketLab", "CL-101", zone],
        [3, NOW - 200, 96000, 4000, True, NOW + 29800],
        {"status": "ask", "revision": 3, "ticket": f"private-{i}"},
    ]


class GroupBoundary(unittest.TestCase):
    def test_explicit_sharing_and_exact_match(self):
        batch = [applicant(i) for i in range(10)]
        batch[1][0][0] = "Other"
        batch[2][0][1] = "CL-102"
        batch[3][0][2] = "04524"
        batch[4][1][0] = batch[4][2]["revision"] = 4
        batch[5][1][1] += 1
        batch[6][1][2] += 1
        batch[7][1][3] += 1
        batch[8][1][-1] += 1
        self.assertEqual(fan.groups(batch), [[i] for i in range(10)])
        self.assertEqual(
            fan.groups(batch, public=True), [[0, 9], *[[i] for i in range(1, 9)]]
        )
        batch[6][1][3] -= 1  # Same total, different item price and fee.
        self.assertNotIn(6, fan.groups(batch, public=True)[0])

    def test_unsupported_or_reused_request_rejected_before_read(self):
        reader = Mock()
        self.assertEqual(
            len(fan.groups([applicant(i) for i in range(128)], public=True)[0]), 128
        )
        for malformed in (
            [],
            [applicant(i) for i in range(129)],
            [applicant(0), applicant(0)],
        ):
            with self.assertRaises(ValueError):
                fan.issue(malformed, reader, public=True)
        for part, key, value in [
            (0, 2, "4524"),
            (1, 4, False),
            (1, 4, 1),
            (2, "revision", True),
            (2, "revision", 4),
            (2, "status", "revoked"),
            (2, "ticket", ""),
        ]:
            batch = [applicant(0), applicant(1)]
            batch[1][part][key] = value
            with (
                self.subTest(part=part, key=key, value=value),
                self.assertRaises(ValueError),
            ):
                fan.issue(batch, reader, public=True)
        with self.assertRaises(ValueError):
            fan.issue([applicant(0)], reader, public=1)
        reader.assert_not_called()

    def test_public_reader_does_not_receive_tickets_or_reuse_across_batches(self):
        batch = [applicant(i, ("63122", "04524")[i % 2]) for i in range(16)]
        original = copy.deepcopy(batch)
        calls = []

        def read(scope):
            calls.append(tuple(scope))
            scope[0] = "discarded"
            return 96000, 4000, 100000, NOW

        with patch.object(fan.w, "now", return_value=NOW):
            for sharing, n in [(True, 2), (True, 2), (False, 16)]:
                calls.clear()
                replies = fan.issue(batch, read, public=sharing)
                self.assertEqual(calls, [tuple(r[0]) for r in batch[:n]])
                self.assertEqual(len(replies), 16)
                for i, q in enumerate(replies):
                    self.assertEqual(
                        q,
                        {
                            "scope": batch[i][0],
                            "ticket": f"private-{i}",
                            "revision": 3,
                            "checked": NOW,
                            "unit": 96000,
                            "fee": 4000,
                            "available": True,
                            "until": NOW + 29800,
                        },
                    )
                replies[0]["scope"][1] = "not shared"
                self.assertEqual(replies[2]["scope"], original[2][0])
                self.assertEqual(batch, original)

    def test_reader_clock_and_total(self):
        for unit, fee, total, stamp in [
            (96000, 4000, 100001, NOW),
            (0, 4000, 4000, NOW),
            (96000, -1, 95999, NOW),
            (True, 0, 1, NOW),
            (96000, 4000, 100000, NOW + 1),
            (96000, 4000, 100000, NOW - 1),
        ]:
            with (
                patch.object(fan.w, "now", return_value=NOW),
                self.assertRaises(ValueError),
            ):
                fan.issue(
                    [applicant(0)],
                    Mock(return_value=(unit, fee, total, stamp)),
                    public=True,
                )
        for t in (NOW - 201, NOW + 28800):
            reader = Mock()
            with (
                patch.object(fan.w, "now", return_value=t),
                self.assertRaises(ValueError),
            ):
                fan.issue([applicant(0)], reader)
            reader.assert_not_called()

    def test_recipient_still_checks_private_ticket_and_cart(self):
        batch = [applicant(i) for i in range(2)]
        key, row, req = batch[1]
        with patch.object(fan.w, "now", return_value=NOW):
            for unit, fee, want in [
                (96000, 4000, "ready"),
                (95999, 4001, "refresh"),
                (96000, 4001, "skip"),
            ]:
                replies = fan.issue(
                    batch, Mock(return_value=(unit, fee, unit + fee, NOW)), public=True
                )
                state = {
                    "active": True,
                    "budget": 100000,
                    "rows": [row],
                    "scope": key,
                    "pending": [req["ticket"], NOW - 1],
                    "ready": None,
                }
                with patch.object(fan.w, "local", return_value=nullcontext(state)):
                    with self.assertRaises(ValueError):
                        fan.w.confirm(None, replies[0])
                    self.assertEqual(fan.w.confirm(None, replies[1])["status"], want)
                    with self.assertRaises(ValueError):
                        fan.w.confirm(None, replies[1])


class Recorded(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(lab.OUT.read_bytes())
        cls.rows = {(r["mode"], r["scene"]): r for r in lab.verified()}
        cls.cases = {
            (lab.MODES[i], c["scene"]): c
            for i, t in enumerate(cls.data["main"])
            for c in t["cases"]
        }

    def test_independent_post_display_truth_and_cost(self):
        all_results = Counter()
        for (mode, scene), c in self.cases.items():
            score = self.rows[mode, scene]
            zones = {x["zone"] for x in c["lanes"]}
            self.assertEqual(set(c["truth"]), zones)
            check = mode.endswith("_check")
            pooled = mode.startswith("pooled")
            n = len(zones) if pooled else 16
            self.assertEqual((score["carts"], score["reads"]), (n, int(check)))
            self.assertEqual(len(c["carts"]), n)
            all_results["guest"] += n
            all_results["truth"] += len(zones)
            all_results["reads"] += int(check)
            via_zone = {z: g["finish"] for z, g in c["carts"]}
            hits = stale = 0
            waits = []
            for i, lane in enumerate(c["lanes"]):
                zone = lane["zone"]
                final = c["truth"][zone]["cart"]
                self.assertEqual(final[0], 201)
                self.assertEqual(final[-1], sum(final[1:3]))
                self.assertEqual(
                    lane["checked"],
                    via_zone[zone] if pooled else c["carts"][i][1]["finish"],
                )
                if "card" not in lane:
                    self.assertEqual((check, scene), (True, "before"))
                    self.assertEqual([tag for tag, _ in lane["frames"]], ["blank"])
                    all_results["blocked"] += 1
                    continue
                self.assertEqual(lane["ack"], "confirmed")
                self.assertEqual(
                    [tag for tag, _ in lane["frames"]], ["blank", "expected", "blank"]
                )
                points = lane["frames"][1][1]
                gap = max(y - x for x, y in pairwise(points))
                self.assertLessEqual(gap, 150)
                self.assertGreaterEqual(points[-1] - points[0], 1000)
                self.assertLess(lane["done"] - c["begin"], 8000)
                self.assertEqual(
                    lane["evidence"],
                    [points[0], points[-1], len(points), gap, lane["card"]["revision"]],
                )
                waits.append(lane["send"] - lane["checked"])
                if final[-1] == lane["card"]["total"]:
                    hits += 1
                else:
                    self.assertEqual(final[-1] - lane["card"]["total"], 1)
                    stale += 1
            self.assertEqual(
                (score["hit"], score["stale"], score["stale_full"], score["unknown"]),
                (hits, stale, stale, 0),
            )
            self.assertEqual(score["age"], median(waits) if waits else None)
            self.assertEqual(score["confirmed"], hits + stale)
            all_results.update(hit=hits, stale=stale)
        self.assertEqual(
            all_results,
            {
                "guest": 138,
                "truth": 20,
                "reads": 8,
                "blocked": 32,
                "hit": 128,
                "stale": 96,
            },
        )

    def test_per_mode_latency_and_count_separation(self):
        # Each tuple omits oracle carts. Timings are per batch, not per recipient.
        for mode, expected in {
            "each": (64, 0, 3393, 4971, 1564.5, 32),
            "pooled": (5, 0, 197, 1702, 57, 32),
            "each_check": (64, 4, 3183, 4869, 1713.5, 16),
            "pooled_check": (5, 4, 200, 1929, 208, 16),
        }.items():
            rows = [self.rows[mode, s] for s in lab.CASES]
            one = rows[0]
            self.assertEqual(
                (
                    sum(r["carts"] for r in rows),
                    sum(r["reads"] for r in rows),
                    one["quoted"],
                    one["elapsed"],
                    one["age"],
                    sum(r["stale_full"] for r in rows),
                ),
                expected,
            )
        timing = []
        for key, c in self.cases.items():
            self.assertEqual(self.rows[key]["quoted"], c["quoted"] - c["begin"])
            self.assertEqual(self.rows[key]["elapsed"], c["end"] - c["begin"])
            if self.rows[key]["reads"]:
                timing.append(c["check"][1] - c["check"][0])
        self.assertEqual(sorted(timing), [140, 141, 141, 142, 142, 147, 147, 154])

    def test_tampered_capture_and_template_rejected(self):
        for mode, scene, path, value in [
            ("pooled", "two", ("carts", 1, 0), "63122"),
            ("pooled", "two", ("lanes", 0, "checked"), 0),
            ("each", "one", ("lanes", 0, "card", "revision"), 2),
            ("each", "one", ("lanes", 0, "card", "total"), 100001),
            ("each", "one", ("lanes", 0, "evidence", 0), 0),
            ("each", "one", ("lanes", 0, "evidence", 2), 500),
            ("each", "one", ("lanes", 0, "evidence", 3), 151),
            ("each", "one", ("lanes", 0, "evidence", 4), 2),
            ("each", "one", ("lanes", 0, "frames", 1, 0), "old"),
            ("each", "one", ("lanes", 0, "close"), 0),
            ("pooled_check", "before", ("check", 2), 1),
            ("pooled_check", "before", ("lanes", 0, "ack"), "confirmed"),
            ("pooled_check", "before", ("states", 0), "queued"),
            ("each_check", "after", ("truth", "63122", "cart", 3), 100000),
            ("pooled", "one", ("templates", 0), {}),
        ]:
            with self.subTest(path=path):
                c = copy.deepcopy(self.cases[mode, scene])
                ref = c
                for k in path[:-1]:
                    ref = ref[k]
                ref[path[-1]] = value
                with self.assertRaises(ValueError):
                    lab.analyze(c, mode, scene, c["head"])

    def test_missing_revision_cross_zone_skew_and_changed_prefix(self):
        for changes in ({3: 1}, {4: 1, 8: 1}, {8: 1}, {5: 1}):
            d = copy.deepcopy(self.data)
            old = d["main"][0]["cases"][1]["latest"]
            lines = old["63122"].splitlines()
            index = 1 if 5 in changes else len(lines) - 1
            fields = lines[index].split(",")
            for k, offset in changes.items():
                fields[k] = str(int(fields[k]) + offset)
            lines[index] = ",".join(fields)
            old["63122"] = "\n".join(lines) + "\n"
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                lab.audit(d)


if __name__ == "__main__":
    unittest.main()
