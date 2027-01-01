"""Independent per-hour oracle. Synthetic TSV only, no Amazon archive required."""

import io
import shutil
import unittest
from collections import Counter
from datetime import date
from functools import partial
from itertools import pairwise
from tempfile import TemporaryDirectory

from optional import patrol_hour as h

WINDOWS = {"1": ("2014-09-15", "2014-12-08"), "2": ("2015-08-11", "2015-09-21")}
PCTS = (1, 5, 10)
STRIDES = (2, 4, 6, 12, 24)
BASE = (900, 101)


def day_number(d):
    return (date.fromisoformat(d) - date(1970, 1, 1)).days


def row(index, day, product, seller, hour, values=BASE, second=0, flags=("yes", "no")):
    # hour -1 is the reference hour of the previous UTC day.
    def dollars(n):
        if isinstance(n, str):
            return n
        units, cents = divmod(n, 100)
        return f"{units}.{cents:02d}"

    stamp = (day * 24 + hour) * 3600 + second
    fields = ["-"] * (14 if index == "1" else 16)
    fields[:4] = [product, str(stamp), seller, dollars(values[0])]
    fields[7] = dollars(values[1])
    fields[12:14] = flags
    return "\t".join(fields)


def limit(d, pct):
    # Floor the integer-cent target without any binary floating point.
    initial = sum(d[0])
    return initial - (initial * pct + 99) // 100


def first_run(d, pct):
    eligible = [sum(q) <= limit(d, pct) for q in d[1:]]
    if not any(eligible):
        return set()
    start = eligible.index(True)
    return set(range(start, (eligible + [False]).index(False, start)))


def publications(days):
    counts = {
        "anchors": len(days),
        "missing": 0,
        "invalid": 0,
        "changed": 0,
        "complete": len(days),
        "edits": 0,
        "drops": 0,
        "lows": 0,
        "steps": 0,
        "shippingEdits": 0,
    }
    for _, _, d in days:
        counts["edits"] += sum(a != b for a, b in pairwise(d))
        counts["drops"] += sum(sum(a) > sum(b) for a, b in pairwise(d))
        counts["shippingEdits"] += sum(a[1] != b[1] for a, b in pairwise(d))
        totals = list(map(sum, d))
        counts["lows"] += sum(t < min(totals[:i]) for i, t in enumerate(totals) if i)
        firsts = [first_run(d, pct) for pct in PCTS]
        counts["steps"] += len({min(win) for win in firsts if win})
    return counts


def outcome(days, pct):
    schedules = {str(k): [0] * k for k in STRIDES}
    products, sellers = Counter(), Counter()
    counts = Counter()
    for sku, seller, d in days:
        goal = limit(d, pct)
        win = first_run(d, pct)
        if win:
            first = min(win)
            previous, now = d[first : first + 2]
            counts["hits"] += 1
            counts["shipping"] += now[0] == previous[0]
            counts["mixed"] += all(a != b for a, b in zip(now, previous))
            counts["closed"] += 23 not in win
            counts["singleClosed"] += len(win) == 1 and 23 not in win
            counts["delayed"] += len(win) > 1
            products[sku] += 1
            sellers[seller] += 1
            for k in STRIDES:
                for phase in range(k):
                    schedules[str(k)][phase] += not win.isdisjoint(range(phase, 24, k))
        counts["hourlyChecks"] += min(win) + 1 if win else 24
        for policy in ("change", "previous", "mark", "low"):
            # Reconstruct the information available at each check independently.
            paid_at = 0
            for i in range(1, max(win) + 2 if win else 25):
                price, fee = d[i]
                old_price, old_fee = d[i - 1]
                if policy == "mark":
                    remembered = d[paid_at][1]
                    lost = any(q[1] != remembered for q in d[paid_at + 1 : i + 1])
                    attempt = price <= goal and (lost or price + remembered <= goal)
                elif policy == "low":
                    attempt = price <= goal and price + fee < min(map(sum, d[:i]))
                elif policy == "previous":
                    attempt = price + old_fee <= goal
                else:
                    attempt = price <= goal and price != old_price
                if not attempt:
                    continue
                counts[policy + "Checks"] += 1
                paid_at = i
                if price + fee <= goal:
                    counts[policy + "Hits"] += 1
                    break
    counts.update(
        products=len(products),
        sellers=len(sellers),
        topProduct=max(products.values(), default=0),
        topSeller=max(sellers.values(), default=0),
    )
    return {**{k: counts[k] for k in h.STAT.split()}, "schedule": schedules}


def histories():
    # Cover every start hour including the last open interval, long runs,
    # delayed recovery, early closure and successful but irrelevant re-entry.
    days = []
    for hour in range(24):
        for n, length in enumerate((1, 2, 7, 24)):
            d = [BASE] * 25
            for j in range(hour, min(hour + length, 24)):
                d[j + 1] = [(900, 50), (895, 50), (800, 90)][(j - hour) % 3]
            if hour + length + 1 < 24:
                d[hour + length + 2] = (650, 0)
            days.append((f"P{hour:02}", f"S{n}", d))
    for i, d in enumerate(
        [
            [BASE] * 25,
            [(1, 0)] * 25,
            [BASE, (900, 51), (900, 50), (900, 0)] + [BASE] * 21,
            [BASE, (1100, 0), (1100, 101), (899, 101), (899, 80), (895, 49)]
            + [BASE] * 19,
            [BASE, (800, 201), (750, 249), (900, 50), (1000, 0)] + [BASE] * 20,
            [BASE, (500, 0)] + [BASE] * 23,
        ]
    ):
        days.append((f"Q{i}", "S0", d))
    return days


@unittest.skipUnless(shutil.which("g++"), "optional C++ reducer")
class SyntheticHours(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.binary = h.compile_reducer(temp.name)

    def run_tsv(self, index, records):
        raw = ("\r\n".join(records) + "\r\n").encode("ascii")
        result = h.reduce(self.binary, index, io.BytesIO(raw))
        h.check(result)
        return result

    def test_independent_first_intervals_schedules_and_costs(self):
        days = histories()
        for index, (start, _) in WINDOWS.items():
            day = day_number(start) + 1
            rows = [
                row(index, day, sku, seller, t, q, 3599)
                for sku, seller, d in days
                for t, q in enumerate(d, -1)
            ]
            if index == "2":
                rows.reverse()
            output = self.run_tsv(index, rows)
            self.assertEqual(output["source"]["offers"], 25 * len(days))
            self.assertEqual(output["full"], output["paper"])
            self.assertEqual(output["full"]["counts"], publications(days))
            for pct in PCTS:
                self.assertEqual(output["full"][str(pct)], outcome(days, pct))

    def test_product_wide_earliest_sample_duplicate_conflicts_and_exclusions(self):
        for key, (start, _) in WINDOWS.items():
            day = day_number(start) + 5

            offer = partial(row, key, day, "P", second=5)

            names = [
                "same",
                "conflict",
                "late",
                "unknown",
                "zero",
                "negative",
                "fraction",
                "fba",
                "prime",
            ]
            rows = [offer(s, t) for t in range(-1, 24) for s in names if t != 7]
            rows.extend(
                [
                    offer("late", 7, (500, 0), second=8),
                    offer("same", 7),
                    offer("same", 7, ("9.0", "1.01")),
                    offer("conflict", 7),
                    offer("conflict", 7, (899, 102)),
                    offer("unknown", 7, flags=("?", "no")),
                    offer("zero", 7, (0, 1)),
                    offer("negative", 7, ("9", "-1")),
                    offer("fraction", 7, ("9.000", "1")),
                    offer("fba", 7, flags=("no", "no")),
                    offer("prime", 7, flags=("yes", "yes")),
                    "wrong\twidth",
                    offer("same", 6) + "\textra",
                ]
            )
            for seq in (rows, rows[::-1]):
                result = self.run_tsv(key, seq)
                m = result["source"]
                self.assertEqual(
                    [
                        m[x]
                        for x in (
                            "malformed",
                            "hours",
                            "offers",
                            "invalid",
                            "duplicates",
                            "conflicts",
                        )
                    ],
                    [2, 25, 224, 5, 2, 1],
                )
                s = result["full"]
                self.assertEqual(
                    [
                        s["counts"][k]
                        for k in (
                            "anchors",
                            "missing",
                            "invalid",
                            "changed",
                            "complete",
                        )
                    ],
                    [9, 1, 5, 2, 1],
                )
                for pct in PCTS:
                    self.assertEqual(
                        s[str(pct)], outcome([("P", "same", [BASE] * 25)], pct)
                    )

    def test_zero_complete_days_and_exclusion_precedence(self):
        for index, (start, _) in WINDOWS.items():
            day = day_number(start) + 3
            rows = [
                row(
                    index,
                    day,
                    "A",
                    seller,
                    t,
                    (0, 100) if t == 4 and seller != "flags" else BASE,
                    flags=("no", "yes") if t == 2 else ("yes", "no"),
                )
                for seller in ("gap", "invalid", "flags")
                for t in range(-1, 24)
                if not (t == 20 and seller == "gap")
            ]
            result = self.run_tsv(index, rows)
            expected = {
                **publications([]),
                "anchors": 3,
                "missing": 1,
                "invalid": 1,
                "changed": 1,
            }
            self.assertEqual(result["full"]["counts"], expected)
            for pct in PCTS:
                self.assertEqual(result["full"][str(pct)], outcome([], pct))

    def test_previous_utc_23_anchor_and_final_hour_censoring_at_both_paper_edges(self):
        for index, dates in WINDOWS.items():
            lower, upper = map(day_number, dates)
            rows = []
            for i, day in enumerate([lower, lower + 1, upper, upper + 1]):
                for t in range(-1, 24):
                    rows.append(
                        row(
                            index, day, str(i), "same", t, (900, 0) if t == 23 else BASE
                        )
                    )
            # No anchor if the whole next day is missing or the file ends.
            rows += [
                row(index, lower, "gap", "s", -1, BASE),
                row(index, lower + 1, "gap", "s", 0, BASE),
                row(index, upper, "end", "s", 23, BASE),
            ]
            doc = self.run_tsv(index, rows)
            for section, count in [("full", 4), ("paper", 2)]:
                self.assertEqual(doc[section]["counts"]["anchors"], count)
                for pct in PCTS:
                    s = doc[section][str(pct)]
                    self.assertEqual(s["schedule"]["24"], [0] * 23 + [count])
                    self.assertEqual(
                        [
                            s[k]
                            for k in (
                                "hits",
                                "closed",
                                "singleClosed",
                                "delayed",
                                "hourlyChecks",
                            )
                        ],
                        [count, 0, 0, 0, 24 * count],
                    )

    def test_later_conflicting_sample_discarded_even_when_read_first(self):
        for index, (start, _) in WINDOWS.items():
            day = day_number(start) + 2
            track = [BASE] * 25
            track[10] = (890, 0)
            rows = [
                row(index, day, "A", "S", hour, price)
                for hour, price in enumerate(track, -1)
            ]
            later = [
                row(index, day, "A", "S", 9, q, second=1) for q in [BASE, (850, 50)]
            ]
            for stream in (later + rows, rows + later):
                data = self.run_tsv(index, stream)
                self.assertEqual(data["source"]["invalid"], 0)
                for pct in PCTS:
                    self.assertEqual(
                        data["full"][str(pct)], outcome([("A", "S", track)], pct)
                    )


class ArchivedCounts(unittest.TestCase):
    def test_fixed_5_percent_observations_and_transferred_hour(self):
        files = h.load()["files"]
        a, b = [files[f]["full"] for f in ("1", "2")]
        # Both files were already observed when the follow-up plan was written.
        self.assertEqual(
            [(p["5"]["hits"], p["5"]["changeHits"]) for p in (a, b)],
            [(28908, 26976), (2474, 2340)],
        )
        first = a["5"]["schedule"]["24"]
        phase = first.index(max(first))
        self.assertEqual(
            (phase, first[phase], b["5"]["schedule"]["24"][phase]), (23, 20633, 1894)
        )
        self.assertEqual(files["2"]["full"], files["2"]["paper"])

    def test_invariants_of_hourly_totals_and_coarser_schedules(self):
        for index, source in h.load()["files"].items():
            for scope in ("full", "paper"):
                panel = source[scope]
                n = panel["counts"]
                totals = [panel[str(pct)]["hits"] for pct in PCTS]
                self.assertTrue(max(totals) <= n["steps"] <= sum(totals))
                for pct in PCTS:
                    with self.subTest(file=index, scope=scope, pct=pct):
                        s = panel[str(pct)]
                        hits = s["hits"]
                        self.assertGreaterEqual(s["changeHits"], hits - s["shipping"])
                        # Only first intervals still open at midnight are caught at 23.
                        phases = s["schedule"]
                        self.assertEqual(phases["24"][23], hits - s["closed"])
                        single_open = hits - s["singleClosed"] - s["delayed"]
                        self.assertTrue(0 <= single_open <= phases["24"][23])
                        # Each first interval contributes its length to the 24 phases.
                        # The first successful hourly check is already in that length.
                        self.assertLessEqual(
                            s["hourlyChecks"] + sum(phases["24"]) - hits,
                            24 * n["complete"],
                        )
                        self.assertEqual(s["markHits"], hits)
                        self.assertEqual(s["lowHits"], hits)
                        for field in ("Product", "Seller"):
                            self.assertGreaterEqual(
                                s["top" + field] * s[field.lower() + "s"], hits
                            )
                        for k in STRIDES:
                            for multiple in STRIDES:
                                if multiple <= k or multiple % k:
                                    continue
                                for phase, union in enumerate(phases[str(k)]):
                                    parts = phases[str(multiple)][phase::k]
                                    self.assertTrue(max(parts) <= union <= sum(parts))


if __name__ == "__main__":
    unittest.main()
