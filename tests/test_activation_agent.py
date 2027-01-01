"""Offline checks independent of the optional OpenClaw installation."""

import json
import unittest
from collections import Counter
from copy import deepcopy
from itertools import product

from optional import activation_agent as a


class ActivationAgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = json.loads(a.REPORT.read_bytes())
        cls.primary = cls.result["capture"]["primary"]
        cls.race = cls.result["capture"]["race"]["out"]
        cls.rows = {(r[0], r[1]): r for w in cls.primary["workers"] for r in w["out"]}
        cls.requests = {(g[0], g[1]): g for g in cls.primary["gets"]}

    def test_archive(self):
        a.verify(self.result)
        self.assertEqual((len(self.rows), len(self.requests)), (1620, 1080))
        self.assertEqual(len(a.matrix()), 540)
        self.assertEqual(len({w["pid"] for w in self.primary["workers"]}), 3)
        self.assertEqual(sum(x[3] is True for x in self.rows.values()), 540)
        self.assertTrue(all(r[3] is r[4] for r in self.rows.values()))
        self.assertEqual(sum(len(x["gets"]) for x in self.race), 112)

    def test_axis_isolation(self):
        for arm in a.ARMS:
            panels = Counter()
            for i, case in enumerate(a.matrix()):
                if case["arm"] != arm:
                    continue
                visits = [p for p in range(3) if (i, p) in self.requests]
                panels[tuple(visits)] += 1
                self.assertEqual(case["served"][0], self.rows[i, 0][2])
                for p in (1, 2):
                    row = self.rows[i, p]
                    earlier = (
                        0
                        if arm == "once" and p == 2
                        else max(q for q in visits if q <= p)
                    )
                    self.assertEqual(row[2], self.requests[i, earlier][2])
                    if row[3]:
                        self.assertEqual(row[5], self.rows[i, earlier][5])
            if arm in ("same", "instance", "session_key", "channel", "clamped"):
                self.assertEqual(panels, {(0,): 36})
            elif arm in ("restart", "mode", "limit", "session_owner", "once"):
                self.assertEqual(panels, {(0, 1): 36})
            else:
                self.assertEqual(panels, {(0, 1, 2): 36})

    def test_direct_http(self):
        total = Counter()
        for i, entry in enumerate(a.matrix()):
            if entry["arm"] != "conditional":
                continue
            for p in range(3):
                _, _, _, status, tag, size = self.requests[i, p]
                total[status] += 1
                self.assertEqual(tag is None, p == 0 or entry["header"] == "no-store")
                self.assertEqual(size == 0, status == 304)
        self.assertEqual(total, {200: 100, 304: 8})

    def test_candidate_outcomes(self):
        self.assertEqual(
            {x for x in a.STATES if a.candidate(x)}, {"low", "open", "drop", "last"}
        )
        summary = self.result["activation"]
        for arm, row in summary.items():
            self.assertEqual(row["lag_false"], 4)
            self.assertEqual(row["guarded_false"], 0)
            self.assertEqual(
                row["miss"] + row["wrong_price"] + row["right_candidate"], 12
            )
            if arm in ("off", "after", "restart_every", "session_every", "conditional"):
                self.assertEqual(
                    [row["final_exact"], row["guarded_right"], row["false_candidate"]],
                    [32, 12, 0],
                )
                self.assertEqual(row["lag_get"], 4)
            else:
                self.assertEqual(
                    [row["guarded_right"], row["false_candidate"], row["wrong_price"]],
                    [0, 20, 4],
                )
                self.assertEqual(row["lag_get"], 0)
        self.assertEqual(summary["same"]["miss"], 4)
        self.assertEqual(summary["once"]["miss"], 4)
        self.assertEqual(summary["restart"]["miss"], 0)

    def test_completion_order_and_rollback(self):
        combinations = set()
        for case, trial in zip(a.race_fixture()["races"], self.race, strict=True):
            combinations.add((case["header"], case["mode"], case["off"]))
            late, current, third, confirmed = trial["issued"]
            self.assertGreater(late[2], current[2])
            self.assertFalse(late[1])
            self.assertFalse(confirmed[1])
            self.assertEqual(current[0], confirmed[0])
            self.assertEqual(third[0], current[0] if case["off"] else late[0])
        self.assertEqual(combinations, set(product(a.POLICIES, a.MODES, (False, True))))
        summary = self.result["overlap"]
        self.assertEqual(
            [
                summary["default"][k]
                for k in ("third_false", "third_miss", "third_wrong")
            ],
            [8, 4, 12],
        )
        self.assertEqual(summary["off"]["third_wrong"], 0)
        for item in summary.values():
            self.assertEqual(
                [item[k] for k in ("late_older", "forced_wrong", "ordered_wrong")],
                [12, 0, 0],
            )

    def test_mutations(self):
        for path, new in [
            (("primary", "workers", 0, "out", 1, 4), False),
            (("primary", "workers", 0, "out", 1, 2), "open"),
            (("primary", "workers", 0, "out", 1, 5), 99),
            (("primary", "workers", 0, "out", 1, 9), 9000),
            (("primary", "gets", 0, 1), 2),
            (("primary", "workers", 1, "pid"), self.primary["workers"][0]["pid"]),
            (("race", "out", 0, "issued", 0, 2), 0),
            (("race", "out", 1, "issued", 2, 1), False),
            (("race", "out", 2, "gets", 0), "other"),
        ]:
            with self.subTest(path=path):
                damaged = deepcopy(self.result)
                target = damaged["capture"]
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = new
                with self.assertRaises(ValueError):
                    a.verify(damaged)
