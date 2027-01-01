"""Independent tiny catalogs, including presentations with absent channels."""

from itertools import product
from unittest import TestCase

from optional import catch_renew_firstdesk_history as desk
from optional import catch_renew_firstdesk_history_follow as follow
from optional import catch_renew_firstdesk_history_source as subject
from optional import catch_renew_firstdesk_history_trigger as trigger

data = subject.data


class DeskTest(TestCase):
    def test_exhaustive_two_types_of_gaps_and_schedules(self):
        missing = None
        priced = (data.ON, 100)
        high = (data.ON, 101)
        off = (data.OFF, 300)
        unclear = (data.MAYBE, 310)
        free = (data.ON, 0)
        choices = [missing, priced, high, off, unclear, free]

        def reason(row):
            if high in row:
                return 3 if off in row else 1
            return 2 if off in row else 0

        for middle in product(choices, repeat=3):
            for neighbor in (False, True):
                with self.subTest(middle=middle, neighbor=neighbor):
                    rows = [priced, *middle, priced, priced, priced, priced, priced]
                    tables = [{} if r is None else {"target": r} for r in rows]
                    if neighbor:
                        for t in tables:
                            t["second"] = off
                    result = subject.analyze(tables, list(range(9)))
                    w = result["windows"]["8"]
                    group = w["cohorts"]
                    gaps = missing in middle
                    vague = unclear in middle or free in middle
                    key = (
                        ("bothGaps" if vague else "onlyMissing")
                        if gaps
                        else ("onlyUnclear" if vague else "complete")
                    )
                    truth = reason(middle)
                    self.assertEqual(sum(group["all"]), 1)
                    self.assertEqual(group["all"][truth], 1)
                    self.assertEqual(group[key][truth], 1)
                    self.assertEqual(group["continuousKey"][truth], int(not gaps))
                    self.assertEqual(group["exactRoster"][truth], int(not gaps))
                    kept = []
                    for r in middle:
                        if r is missing:
                            kept = []
                        else:
                            kept.append(r)
                    self.assertEqual(w["reset"][truth][reason(kept)], 1)
                    for stride in (2, 4, 8):
                        read = [rows[i] for i in range(stride, 8, stride)]
                        self.assertEqual(
                            w["cadence"][str(stride)][truth][reason(read)], 1
                        )
                    second = follow.analyze(tables)
                    checks = second["control"][
                        "empty" if gaps and not neighbor else "nonempty"
                    ]
                    self.assertEqual(checks["windows"], 1)
                    self.assertEqual(
                        checks["unsupportedReturn"], int(gaps and off not in middle)
                    )
                    self.assertEqual(checks["unsupportedOnly"], int(gaps and not truth))
                    self.assertEqual(
                        checks["resetLoss"], int(bool(truth and not reason(kept)))
                    )
                    self.assertEqual(
                        second["watch"]["100"]["schedules"]["0"]["supported"],
                        int(bool(truth)),
                    )

    def test_reordering_is_not_an_id_lookup(self):
        first = list(range(101))
        pages = [first, [101, *first], [], first]
        flags = [99] * 102
        flags[99] = 0
        values = [[1, 1, -2, 1] for _ in range(101)] + [[-2, 1, -2, -2]]
        result = subject.page_cost(pages, flags, values)["1"]["100"]
        self.assertEqual(result["custom"], 3)
        self.assertEqual(result["ready"], 2)
        self.assertEqual(result["oldReady"], 0)
        self.assertEqual(result["oldPages"], 2)
        self.assertEqual(result["priorMissing"], 1)
        self.assertEqual(result["stable"], 3)

    def test_gap_then_real_return_with_shifted_catalog(self):
        panels = [
            {"old": (data.OFF, 100)},
            {},
            {"new": (data.ON, 30)},
            {"old": (data.ON, 90)},
        ]
        c = subject.analyze(panels, list(range(len(panels))))["churn"]
        self.assertEqual(
            (c["union"], c["newcomers"], c["comeback"], c["exits"]), (2, 1, 1, 2)
        )
        self.assertEqual((c["reentryReady"], c["continuousReady"]), (1, 0))
        self.assertEqual(c["permanent"], 0)
        with self.assertRaises(ValueError):
            subject.analyze(panels, [1, 2, 2, 3])

    def test_unknown_ids_and_delayed_trigger(self):
        # New key 1 begins before the next full scan. A second new key is still off.
        pages = [[0], [0, 1, 2], [1, 2], [2]]
        ready = [[0], [1], [1], [2]]
        earned = [[], [1], [], [2]]
        args = (100, [0, 0, 0], ready, earned, pages)
        fixed = follow.replay(*args)["schedules"]
        self.assertEqual((fixed["0"]["lost"], fixed["0"]["missedReady"]), (2, 3))
        self.assertEqual((fixed["2"]["lost"], fixed["2"]["missedReady"]), (1, 1))
        self.assertEqual(fixed["2"]["fullReads"], 2)
        models = trigger.replay(*args)
        self.assertEqual(models["registered"]["directReads"], 4)
        self.assertEqual(models["registered"]["fullReads"], 0)
        self.assertEqual(models["signal"]["signalReads"], 3)
        self.assertEqual(models["signal"]["triggered"], 1)
        self.assertEqual(models["signal"]["lost"], 0)
        self.assertEqual(models["lagged"]["triggered"], 1)
        self.assertEqual(models["lagged"]["lost"], 1)
        # Eligibility is a label. It cannot change the discovery schedule.
        no_labels = trigger.replay(100, [0, 0, 0], ready, [[]] * 4, pages)
        for name, row in models.items():
            row["lost"] = 0
            self.assertEqual(row, no_labels[name])

    def test_scheduled_refresh_replaces_signal(self):
        pages = [[]] * 16 + [[0]]
        r = trigger.replay(100, [0], pages, pages, pages)
        self.assertEqual(r["signal16"]["signalReads"], 15)
        self.assertEqual(r["signal16"]["triggered"], 0)
        self.assertEqual(r["signal16"]["fullReads"], 2)
        self.assertEqual(r["lagged"]["lost"], 1)
        self.assertEqual(r["lagged16"]["lost"], 0)

    def test_frozen_and_source_invariants(self):
        summary = desk.check()
        self.assertEqual(summary["pairs"], 6772111)
        self.assertEqual(summary["sourceRows"], 4710986)
        main = summary["groups"]["colesDaily-0"]
        self.assertEqual(main["control"]["nonempty"]["unsupportedReturn"], 0)
        self.assertEqual(main["control"]["empty"]["unsupportedReturn"], 88794)
        secondary = summary["groups"]["wool-1003"]
        self.assertEqual(secondary["discovery"]["1"]["every"]["16"]["lost"], 150)
        self.assertEqual(secondary["enrollment"]["1"]["modes"]["lagged"]["lost"], 22)
        a, b, c = desk.frozen()
        n = "colesDaily"
        a["markets"][n]["stores"]["0"]["windows"]["8"]["cadence"]["2"][1][2] += 1
        with self.assertRaises(ValueError):
            desk.summarize(a, b, c)
        a, b, c = desk.frozen()
        b["markets"][n]["0"]["control"]["nonempty"]["unsupportedReturn"] += 1
        with self.assertRaises(ValueError):
            desk.summarize(a, b, c)
        a, b, c = desk.frozen()
        c["markets"][n]["0"]["1"]["signal"]["missedReady"] += 1
        with self.assertRaises(ValueError):
            desk.summarize(a, b, c)
