"""Audit all same-URL scope experiments from archived browser and server traces."""

import json
import unittest
from copy import deepcopy

from optional import public_scope as lab


class Scope(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(lab.REPORT.read_bytes())
        cls.traces = cls.data["traces"]

    def test_panel_and_each_response(self):
        lab.verify(self.data)
        self.assertEqual(self.data["chromium"], "151.0.7922.34")
        self.assertEqual(
            tuple(self.data["order"]), (0, 1, 2, 3, 3, 2, 1, 0, 0, 1, 2, 3)
        )
        self.assertEqual(len(self.traces), 8)
        for mode, paths in self.traces.items():
            self.assertEqual(len(paths), 13)
            totals = [0] * 7
            for kind, rows in paths.items():
                self.assertEqual(len(rows), 12)
                for n, (browser, (scope, revision, net)) in enumerate(
                    zip(self.data["order"], rows, strict=True)
                ):
                    target = 0 if kind == "same" else browser % 2
                    current = int(n >= 8)
                    if net:
                        self.assertEqual(net[:2], [target, current])
                        self.assertEqual([scope, revision], net[:2])
                        self.assertIn(net[2], (200, 304))
                        totals[0] += 1
                        totals[1] += int(net[2] == 304)
                        if net[2] == 200:
                            totals[2] += len(
                                lab.material(kind, scope, revision)[1].encode()
                            )
                    if mode in ("fresh", "validate", "cohort", "separate_validate"):
                        self.assertEqual((scope, revision), (target, current))
                    wrong = scope != target
                    old = revision != current
                    totals[3] += wrong
                    totals[4] += old
                    totals[5] += old or (wrong and kind != "format")
                    totals[6] += wrong or old
            keys = (
                "get",
                "304",
                "bytes",
                "wrong_scope",
                "older_revision",
                "wrong_start",
                "wrong_either",
            )
            self.assertEqual(
                dict(zip(keys, totals, strict=True)), self.data["summary"][mode]
            )

    def test_public_cohort_admission(self):
        for mode in ("scope", "cohort", "validate"):
            for name, trace in self.traces[mode].items():
                count = sum(1 for _, _, request in trace if request)
                if (
                    name in ("region", "currency", "language", "format", "same")
                    and mode != "validate"
                ):
                    copies = 1 if name == "same" else 2
                    self.assertEqual(count, copies * (3 if mode == "cohort" else 1))
                else:
                    self.assertEqual(count, 12)
                if name == "no_cache" and mode != "scope":
                    self.assertEqual(
                        sum(1 for _, _, r in trace if r and r[2] == 304), 8
                    )
                if name in (
                    "authorization",
                    "private",
                    "set_cookie",
                    "cookie",
                    "no_store",
                    "wildcard",
                    "missing",
                ):
                    self.assertTrue(all(r and r[2] == 200 for _, _, r in trace))

    def test_actual_isolation_and_freshness_are_distinct(self):
        for name in ("authorization", "cookie", "missing"):
            pool = self.traces["one_browser"][name]
            separate = self.traces["separate"][name]
            self.assertEqual(sum(1 for _, _, net in pool if net), 1)
            self.assertEqual(sum(1 for _, _, net in separate if net), 4)
            self.assertEqual([v for v, _, _ in pool], [0] * 12)
            self.assertEqual(
                [v for v, _, _ in separate], [i % 2 for i in self.data["order"]]
            )
            self.assertEqual([r for _, r, _ in separate], [0] * 12)
        for mode in ("one_browser", "separate", "separate_validate"):
            for name in ("no_cache", "no_store"):
                self.assertTrue(
                    all(
                        net and rev == int(i >= 8)
                        for i, (_, rev, net) in enumerate(self.traces[mode][name])
                    )
                )

    def test_wrong_scope_and_count_mutation(self):
        for label in ("body", "network", "count", "order"):
            d = deepcopy(self.data)
            if label == "body":
                d["traces"]["one_browser"]["region"][0][0] = 1
            if label == "network":
                d["traces"]["cohort"]["same"][0][2] = None
            if label == "count":
                d["summary"]["url"]["get"] += 1
            if label == "order":
                d["order"][0] = 1
            with self.assertRaises(ValueError):
                lab.verify(d)

    def test_totals_for_report(self):
        for mode, values in {
            "one_browser": (100, 2, 18, 22, 34),
            "separate": (76, 8, 0, 40, 40),
            "separate_validate": (156, 48, 0, 0, 0),
            "url": (68, 0, 42, 32, 56),
            "scope": (105, 0, 0, 20, 20),
            "cohort": (123, 17, 0, 0, 0),
            "validate": (156, 50, 0, 0, 0),
            "fresh": (156, 0, 0, 0, 0),
        }.items():
            self.assertEqual(
                tuple(
                    self.data["summary"][mode][k]
                    for k in (
                        "get",
                        "304",
                        "wrong_scope",
                        "older_revision",
                        "wrong_start",
                    )
                ),
                values,
            )
