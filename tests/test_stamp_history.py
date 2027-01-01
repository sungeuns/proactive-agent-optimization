"""Counterfactual contacts scored independently on synthetic seller histories."""

import io
import shutil
import unittest
from itertools import pairwise
from tempfile import TemporaryDirectory

from optional import stamp_history as study
from tests.test_patrol_hour import BASE, WINDOWS, day_number, histories, row


def calendars():
    yield "always", 0, list(range(1, 25))
    for width in (1, 4, 8, 12):
        for start in range(25 - width):
            yield (
                f"gap{width}",
                start,
                [t + 1 for t in range(24) if t not in range(start, start + width)],
            )
    for stride in (2, 4, 6):
        for phase in range(stride):
            yield f"every{stride}", phase, list(range(phase + 1, 25, stride))


def oracle(days, times):
    counts = dict.fromkeys(study.FIELDS, 0)
    for policy in study.POLICIES:
        counts[policy] = dict.fromkeys(study.STATS, 0)
    for d in days:
        initial = sum(d[0])
        b = initial - (initial + 19) // 20
        eligible = [t for t in range(1, 25) if sum(d[t]) <= b]
        first = min(eligible, default=25)
        end = next((t for t in range(first, 25) if t not in eligible), 25)
        connected = [t for t in times if t < end]
        visible = sorted(set(eligible).intersection(connected))
        edits = {t for t in range(1, 25) if d[t - 1] != d[t]}
        fees = {t for t in range(1, 25) if d[t - 1][1] != d[t][1]}
        counts["atOpen"] += first in connected
        counts["reachable"] += bool(visible)
        counts["byChange"] += not edits.isdisjoint(visible)
        counts["finalLost"] += (
            bool(visible)
            and edits.isdisjoint(visible)
            and max(edits) in eligible
            and max(edits) < end
        )
        counts["scans"] += (
            connected.index(visible[0]) + 1 if visible else len(connected)
        )
        # Compare the entire history since the last paid receipt against
        # each policy's information, without simulating version counters.
        pairs = list(pairwise([0, *connected]))
        for method in study.POLICIES:
            s = counts[method]
            receipt = 0
            for prev, t in pairs:
                p, fee = d[t]
                if p > b:
                    continue
                if method == "price":
                    ask = True
                elif method == "changed":
                    ask = d[prev][0] != p
                elif method == "exact":
                    ask = p + fee <= b
                else:
                    paid = d[receipt][1]
                    signals = [(i, j) for i, j in pairs if receipt < j <= t]
                    unsure = any(j in fees for _, j in signals)
                    if method == "stamp":
                        unsure = not fees.isdisjoint(range(receipt + 1, t + 1))
                    if method == "reset":
                        unsure |= any(j - i > 1 for i, j in signals)
                    if method == "edit":
                        unsure |= any(
                            j - i > 1 and not edits.isdisjoint(range(i + 1, j + 1))
                            for i, j in signals
                        )
                    ask = unsure or p + paid <= b
                if ask:
                    receipt = t
                    s["checks"] += 1
                    if t in visible:
                        s["found"] += 1
                        s["timely"] += t == visible[0]
                        break
    return counts


@unittest.skipUnless(shutil.which("g++"), "optional research compiler")
class StampOracle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.binary = study.compile_reducer(temp.name)

    def capture(self, days, index="1", extra=()):
        day = day_number(WINDOWS[index][0]) + 1
        rows = [
            row(index, day, "P", str(i), t, q)
            for i, d in enumerate(days)
            for t, q in enumerate(d, -1)
        ]
        rows.extend(extra)
        data = ("\n".join(rows) + "\n").encode("ascii")
        result = study.reduce(self.binary, index, io.BytesIO(data))
        self.assertEqual(result["full"], result["paper"])
        return result["full"]

    def test_all_schedules_use_independent_receipt_histories(self):
        days = [d for _, _, d in histories()]
        days.extend(
            [
                [BASE, (900, 50), BASE] + [BASE] * 22,  # hidden fee reversal
                [BASE, (899, 101), BASE] + [BASE] * 22,  # hidden unit reversal
                [BASE, (1000, 0), (1001, 0), (900, 0)] + [BASE] * 21,
                [BASE] * 8 + [(900, 50)] * 17,  # last change while offline
                [BASE] * 14 + [(900, 50)] * 2 + [(900, 49)] * 9,  # later recovery
                [BASE] * 23 + [(900, 51), (900, 50)],  # integer-cent cutoff
            ]
        )
        full = self.capture(days)
        for name, phase, times in calendars():
            with self.subTest(name=name, phase=phase):
                self.assertEqual(full[name][phase], oracle(days, times))

    def test_final_change_lost_but_latest_snapshot_can_still_recover(self):
        d = [BASE] + [(900, 50)] * 24
        output = self.capture([d], "2")
        summary = output["gap8"][0]
        self.assertEqual([summary[k] for k in study.FIELDS], [0, 1, 0, 1, 1])
        for k in ("bit", "changed"):
            self.assertEqual(summary[k], {"checks": 0, "found": 0, "timely": 0})
        for k in ("stamp", "edit", "exact", "price", "reset"):
            self.assertEqual(summary[k], {"checks": 1, "found": 1, "timely": 1})

    def test_coverage_exclusions_and_same_hour_conflict(self):
        day = day_number(WINDOWS["1"][0]) + 1
        more = [
            row(
                "1",
                day,
                "P",
                s,
                t,
                flags=("no", "no") if s == "flip" and t == 1 else ("yes", "no"),
            )
            for t in range(-1, 24)
            for s in ("partial", "flip", "duplicate")
            if s != "partial" or t not in (5, 12, 21)
        ]
        more.append(row("1", day, "P", "duplicate", 1, (800, 0)))
        result = self.capture([[(1000, 0)] * 25], extra=more)
        self.assertEqual(
            result["counts"],
            {
                "anchors": 4,
                "missing": 1,
                "invalid": 1,
                "changed": 1,
                "complete": 1,
                "absent": 3,
                "neverAffordable": 1,
                "firsts": 0,
            },
        )
        for name, phase, times in calendars():
            self.assertEqual(result[name][phase], oracle([[(1000, 0)] * 25], times))


class Archived(unittest.TestCase):
    def test_all_reconnection_schedules_and_no_gap_controls(self):
        for item in study.load()["files"].values():
            for panel in (item["full"], item["paper"]):
                for name, phase, times in calendars():
                    s = panel[name][phase]
                    self.assertLessEqual(
                        s["scans"], len(times) * panel["counts"]["complete"]
                    )
                    self.assertGreaterEqual(
                        s["scans"], len(times) * panel["counts"]["neverAffordable"]
                    )
                    if times == list(range(1, len(times) + 1)):
                        self.assertEqual(s["bit"], s["reset"])
                        self.assertEqual(s["reachable"], s["byChange"])


if __name__ == "__main__":
    unittest.main()
