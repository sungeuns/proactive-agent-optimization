"""Independent audit of the scheduling (36) and SQLite grouping (20) traces."""

import hashlib
import json
import unittest
from collections import Counter
from copy import deepcopy
from statistics import median

from tests.test_dispatch_screen import (
    BUDGET,
    PIN,
    RAW,
    ROOT,
    amounts,
    catalog,
    publication,
    queue,
    unique,
)

PINS = {
    "first": "e546d0a7d2bb9cf736a6950ecffa2460b0044973ab3dedad24b26e1ce5858470",
    "holds": "d35bb9983e28c54acc421bc35640ad517ca04e2e6bbf5356705e18ccb0d94ec6",
}
FIRST = ("shared", "unitFirst", "upperFirst")
HOLDS = ("upperFirst", "upper4Batch", "upper16", "upper16Batch", "fifo16Batch")
# For each pair of stores the columns are (200ms hits, 500ms hits,
# saved first holds, commits including reservation and confirmation).
EXPECTED = {
    "first": {
        (False, 600): [(2, 0, 1016, 1030), (8, 0, 513, 529), (8, 0, 537, 553)],
        (False, 800): [(6, 0, 1016, 1032), (8, 0, 782, 798), (8, 0, 635, 651)],
        (False, 1000): [(8, 4, 1016, 1032), (8, 8, 1016, 1032), (8, 8, 1016, 1032)],
        (True, 600): [(2, 0, 1016, 1031), (2, 0, 1016, 1031), (8, 0, 519, 535)],
        (True, 800): [(6, 0, 1016, 1032), (6, 0, 1016, 1032), (8, 0, 693, 709)],
        (True, 1000): [(8, 4, 1016, 1032), (8, 4, 1016, 1032), (8, 8, 903, 919)],
    },
    "holds": {
        (True, 600): [
            (8, 0, 424, 440),
            (8, 0, 1016, 290),
            (0, 0, 1001, 1017),
            (8, 0, 1016, 102),
            (7, 0, 1016, 90),
        ],
        (True, 800): [
            (8, 0, 700, 716),
            (8, 0, 1016, 302),
            (8, 0, 1016, 1032),
            (8, 0, 1016, 102),
            (8, 0, 1016, 90),
        ],
    },
}


def design(name):
    if name == "first":
        return [
            (m, dense, t)
            for dense in (False, True)
            for t, order in (
                (600, FIRST),
                (800, FIRST[1:] + FIRST[:1]),
                (1000, FIRST[2:] + FIRST[:2]),
            )
            for m in order
        ]
    return [
        (m, True, t)
        for t, order in ((600, HOLDS), (800, HOLDS[2:] + HOLDS[:2]))
        for m in order
    ]


def assigned(c, order):
    """Reconstruct an initially empty host's stable job order."""
    rows = amounts(c)
    jobs = queue(c, order)
    if c["mode"] == "unitFirst":
        jobs.sort(key=lambda k: rows[k][0] > BUDGET)
    elif c["mode"].startswith("upper"):
        # With an exact 500-won multiple the upper bound has the same
        # eligibility as the actual cart, even for a 1-won overrun.
        jobs.sort(key=lambda k: sum(rows[k]) > BUDGET)
    return jobs


def grouped_holds(jobs, eligible):
    """16 workers, no cart completed before the four reservations were issued.

    A worker waiting for a cart is unavailable for the next hold transaction.
    When the registration queue empties, a partial group can still commit.
    """
    groups = []
    active = 0
    pos = 0
    while pos < len(jobs):
        turn = jobs[pos : pos + 16 - active]
        opened = sum(k in eligible for k in turn)
        active += opened
        pos += len(turn)
        if len(turn) > opened:
            groups.append(len(turn) - opened)
    return groups


class DispatchFirst(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = {}
        for name, pin in PINS.items():
            raw = RAW.with_name(f"dispatch-{name}.json").read_bytes()
            if hashlib.sha256(raw).hexdigest() != pin:
                raise ValueError("Unexpected screen archive")
            cls.data[name] = json.loads(raw, object_pairs_hook=unique)

    def trials(self, name):
        for shop in self.data[name]["stores"]:
            for c in shop["cases"]:
                yield shop["order"], c

    def ordered(self, *values):
        self.assertTrue(all(type(v) is int for v in values))
        self.assertEqual(list(values), sorted(values))

    def test_lineage_and_non_overlapping_fresh_observations(self):
        self.assertEqual(hashlib.sha256(RAW.read_bytes()).hexdigest(), PIN)
        self.assertEqual(self.data["holds"]["prior"], PINS["first"])
        prior = 0
        for name, data in self.data.items():
            plan = ROOT / "research" / f"dispatch-{name}-plan.ko.md"
            self.assertEqual(
                data["plan"], hashlib.sha256(plan.read_bytes()).hexdigest()
            )
            self.assertEqual(data["original"], PIN)
            self.assertEqual([s["swap"] for s in data["stores"]], [False, True])
            for shop in data["stores"]:
                swap = shop["swap"]
                self.assertEqual(shop["orders"], 0)
                self.assertEqual(
                    shop["browser"],
                    {
                        "chromium": "151.0.7922.34",
                        "sqlite": "3.53.3",
                        "node": "v24.19.0",
                    },
                )
                self.assertEqual(shop["versions"]["woocommerce"], "11.4.1")
                self.assertEqual(
                    shop["order"],
                    ["X39", "X37", "X41", "X40"]
                    if swap
                    else ["X34", "X35", "X36", "X38"],
                )
                self.assertEqual(len(shop["before"]), 3)
                for phase, (a, b, row) in enumerate(shop["before"]):
                    self.assertEqual(row, catalog(swap, phase))
                    self.ordered(prior, a, b)
                    prior = b + 1
                cases = shop["cases"]
                expected = design(name)
                self.assertEqual(
                    [(c["mode"], c["dense"], c["duration"]) for c in cases],
                    expected[::-1] if swap else expected,
                )
                for c in cases:
                    a, b, snapshot = c["sample"]
                    self.assertEqual(snapshot, catalog(swap, 2))
                    self.ordered(prior, a, b, c["built"], c["start"] - 1)
                    self.ordered(c["start"], c["begin"], c["start"] + 2, c["finish"])
                    self.assertEqual(c["duration"], c["until"] - c["start"])
                    self.assertLess(c["until"] - a, 60000)
                    self.assertLess(c["until"] - shop["before"][0][0] + 1000, 86400000)
                    self.assertEqual("log" in c, name == "holds")
                    prior = max(c["finish"], c["start"] + c["screen"]["last"])

    def test_all_2000_rows_and_relative_positions(self):
        for name in PINS:
            for order, c in self.trials(name):
                self.assertEqual((c["width"], c["n"]), (2000, 512))
                raw = publication({**c, "mode": "shared"}).encode("ascii")
                self.assertEqual(
                    (c["sha256"], c["bytes"]),
                    (hashlib.sha256(raw).hexdigest(), len(raw)),
                )
                self.assertEqual(len(raw), 40955 if c["dense"] else 42947)
                rows = amounts(c)
                self.assertEqual(len(rows), 2000)
                self.assertEqual(
                    {k for k, v in rows.items() if sum(v) <= BUDGET}, set(order)
                )
                self.assertEqual(
                    sum(p <= BUDGET for p, f in rows.values()),
                    2000 if c["dense"] else 8,
                )
                original = queue(c, order)
                self.assertEqual(len(set(original)), 512)
                self.assertEqual([original.index(k) for k in order], [0, 170, 341, 511])
                jobs = assigned(c, order)
                if c["mode"].startswith("upper"):
                    positions = [0, 1, 2, 3]
                elif c["mode"] == "unitFirst" and not c["dense"]:
                    positions = [0, 5, 6, 7]
                else:
                    positions = [0, 170, 341, 511]
                self.assertEqual([jobs.index(k) for k in order], positions)
                self.assertEqual(
                    [k for k in jobs if k.startswith("X")], list(c["events"])
                )
                self.assertEqual(list(c["carts"]), order)
                self.ordered(*(seq[0][1] for seq in c["events"].values()))
                self.ordered(*(c["events"][k][1][1] for k in order))

    def verify_costs(self, c, order):
        rows = amounts(c)
        deadline = c["until"]
        self.assertEqual(set(c["carts"]), set(order))
        self.assertEqual(c["checks"], 4)
        saved = reported = 0
        for item, seq in c["events"].items():
            at = seq[0][1]
            self.ordered(c["begin"], at, min(c["finish"], deadline - 1))
            self.assertEqual(seq[0], ["write", at, int(item in order), False])
            if item not in order:
                self.assertEqual(len(seq), 1)
                continue
            q = seq[1][1]
            self.assertEqual(seq[1], ["quote", q])
            a, b, receipt = c["carts"][item]
            self.ordered(at, q, a, b)
            self.assertGreater(deadline - q, 80)
            unit, fee = rows[item]
            self.assertEqual(receipt, [item, unit, unit + fee, fee])
            self.assertLessEqual(unit + fee, BUDGET)
            if b >= deadline:
                self.assertEqual(len(seq), 2)
                continue
            commit = seq[2][1]
            self.ordered(b, commit, c["finish"])
            self.assertEqual(seq[2], ["write", commit, 1, True])
            saved += 1
            if commit >= deadline:
                self.assertEqual(len(seq), 3)
                continue
            self.assertEqual(len(seq), 4)
            report = seq[3][1]
            self.ordered(commit, report, min(deadline - 1, c["finish"]))
            self.assertEqual(seq[3], ["report", report, unit + fee])
            reported += 1
        self.assertEqual(c["approved"], saved)
        holds = c["writes"] - 4 - saved
        self.assertTrue(0 <= holds <= 508)
        missed = 508 - holds
        self.assertEqual(
            c["outcomes"],
            dict(
                +Counter(
                    held=holds,
                    failed=4 - saved,
                    reported=reported,
                    late=missed + saved - reported,
                )
            ),
        )
        self.assertEqual(
            c["replay"], dict(+Counter(closed=4, duplicate=holds, late=missed))
        )
        if missed:
            self.assertGreaterEqual(c["finish"], deadline - 80)
        carts = list(c["carts"].values())
        peak = max(sum(x <= a < y for x, y, _ in carts) for a, _, _ in carts)
        if "log" not in c:
            sequential = c["mode"] == "shared" or (
                c["mode"] == "unitFirst" and c["dense"]
            )
            self.assertEqual(peak, 2 if sequential else 4)
            return c["writes"]
        log = c["log"]
        self.assertEqual(log["peak"], peak)
        self.assertEqual(peak, 4)
        self.assertIs(log["batch"], c["mode"].endswith("Batch"))
        groups = log["groups"]
        if not log["batch"]:
            self.assertEqual(groups, [])
            self.assertEqual(log["single"], c["writes"])
        else:
            self.assertEqual(log["single"], 4 + saved)
            self.assertEqual(sum(groups), holds)
            limit = 16 if "16" in c["mode"] else 4
            self.assertTrue(all(type(x) is int and 1 <= x <= limit for x in groups))
            if limit == 16:
                self.assertEqual(groups, grouped_holds(assigned(c, order), order))
        self.assertEqual(log["single"] + sum(groups), c["writes"])
        return log["single"] + len(groups)

    def test_cart_timing_sqlite_commits_held_rows_and_replay(self):
        for name, expected in (
            ("first", (144, 186, 212, 256, 16042, 16042, 15758, 2530)),
            ("holds", (80, 205, 228, 381, 9397, 4181, 9237, 923)),
        ):
            durations = []
            writes = commits = held = missed = 0
            for order, c in self.trials(name):
                commits += self.verify_costs(c, order)
                writes += c["writes"]
                held += c["outcomes"]["held"]
                missed += 508 - c["outcomes"]["held"]
                durations.extend(b - a for a, b, _ in c["carts"].values())
            self.assertEqual(
                (
                    len(durations),
                    min(durations),
                    median(durations),
                    max(durations),
                    writes,
                    commits,
                    held,
                    missed,
                ),
                expected,
            )

    def verify_screen(self, c):
        x = c["screen"]
        start = c["start"]
        duration = c["duration"]
        gap = x["maxGap"]
        self.assertEqual((x["late"], x["remaining"]), (0, 0))
        self.ordered(0, x["first"], gap, 26)
        self.ordered(
            duration - 60, x["cleared"], duration - 59, duration + 120, x["last"]
        )
        self.assertLessEqual(x["last"], x["frames"] * gap)
        writes = {}
        for k, price, t in x["writes"]:
            self.assertNotIn(k, writes)
            label, reported, total = c["events"][k][-1]
            self.assertEqual(label, "report")
            self.assertEqual(total, c["carts"][k][2][2])
            self.assertLessEqual(total, BUDGET)
            self.assertEqual(price, f"{total:,}원")
            self.ordered(reported, start + t, c["finish"])
            self.ordered(x["first"], t, duration - 61)
            writes[k] = (price, t)
        visible = {}
        for k, price, a, b, frames in x["runs"]:
            self.assertIn(k, writes)
            value, t = writes.pop(k)
            self.assertEqual(value, price)
            self.ordered(t, a, b, x["cleared"])
            self.assertTrue(1 <= frames <= x["frames"])
            self.assertLessEqual(a - t, gap)
            self.assertLessEqual(b - a, (frames - 1) * gap)
            self.assertLessEqual(x["cleared"] - b, gap)
            visible[k] = b - a
        for _, t in writes.values():
            self.assertLessEqual(x["cleared"] - t, gap)
        return visible

    def test_thresholds_commit_costs_and_original_eligibility_positions(self):
        for name, modes in (("first", FIRST), ("holds", HOLDS)):
            metrics = Counter()
            successes = Counter()
            frames = approved = reported = writes = runs = 0
            for order, c in self.trials(name):
                key = (c["dense"], c["duration"], c["mode"])
                times = self.verify_screen(c)
                frames += c["screen"]["frames"]
                approved += c["approved"]
                reported += c["outcomes"]["reported"]
                writes += len(c["screen"]["writes"])
                runs += len(times)
                for k, ms in times.items():
                    if ms >= 200:
                        successes[c["mode"], order.index(k)] += 1
                    for threshold in (200, 500):
                        if ms >= threshold:
                            metrics[key, threshold] += 1
                metrics[key, "holds"] += c["outcomes"]["held"]
                metrics[key, "commits"] += self.verify_costs(c, order)
            self.assertEqual(
                (frames, approved, reported, writes, runs),
                (2023, 140, 139, 138, 137)
                if name == "first"
                else (1004, 80, 80, 80, 80),
            )
            for (dense, t), rows in EXPECTED[name].items():
                self.assertEqual(
                    [
                        tuple(
                            metrics[(dense, t, m), k]
                            for k in (200, 500, "holds", "commits")
                        )
                        for m in modes
                    ],
                    rows,
                )
            self.assertEqual(
                [[successes[m, j] for j in range(4)] for m in modes],
                [[12, 8, 8, 4], [12, 10, 10, 8], [12] * 4]
                if name == "first"
                else [[4] * 4, [4] * 4, [2] * 4, [4] * 4, [4, 4, 4, 3]],
            )

    def test_late_save_absent_display_and_single_frame_are_distinct(self):
        a, b = self.data["first"]["stores"]
        last = a["cases"][10]
        self.assertEqual(
            last["events"]["X38"][-1], ["write", last["start"] + 601, 1, True]
        )
        self.assertEqual(last["outcomes"]["late"], 1)
        self.assertNotIn("late", last["replay"])
        done = a["cases"][9]
        self.assertEqual(
            done["events"]["X38"][-1], ["report", done["start"] + 598, 9999]
        )
        self.assertNotIn("X38", {r[0] for r in done["screen"]["writes"]})
        x = b["cases"][8]["screen"]
        self.assertIn(["X41", "10,000원", 536], x["writes"])
        self.assertNotIn("X41", {r[0] for r in x["runs"]})
        self.assertIn(["X36", "10,000원", 535, 535, 1], a["cases"][0]["screen"]["runs"])

    def test_audit_rejects_misattributed_totals_overstated_times_and_moved_charges(
        self,
    ):
        shop = self.data["holds"]["stores"][0]
        original = shop["cases"][3]
        for edit in (
            lambda c: c["carts"]["X34"][2].__setitem__(2, 10000),
            lambda c: c["log"].update(single=7),
            lambda c: c["log"]["groups"].reverse(),
            lambda c: c["replay"].update(closed=3),
        ):
            c = deepcopy(original)
            edit(c)
            with self.assertRaises(AssertionError):
                self.verify_costs(c, shop["order"])
        c = deepcopy(original)
        c["screen"]["runs"][0][3] += 200
        with self.assertRaises(AssertionError):
            self.verify_screen(c)


if __name__ == "__main__":
    unittest.main()
