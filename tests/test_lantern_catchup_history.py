"""Compare incomplete restorations with a known endpoint. Test all paths on tiny states."""

import itertools
import json
import unittest
import zlib
from datetime import date

from optional import lantern_catchup_history as survey


def fields(scores, name, budget=-1):
    return dict(zip(survey.METRICS, scores[name][budget], strict=True))


class Restore(unittest.TestCase):
    def test_endpoint_types_and_reversion(self):
        history = [
            {"A": 50, "B": 30, "D": 10, "E": 1},
            {"A": 51, "B": 20, "C": 10, "R": 3},
            {"A": 50, "B": 31, "C": 10, "E": 1, "F": 5},
        ]
        totals, scores, lower = survey.compare(history, 0, 2)
        self.assertEqual([totals[k] for k in survey.FIELDS], [2, 0, 1, 1])
        self.assertEqual(lower, set())
        self.assertEqual((totals["restored"], totals["transient"]), (2, 1))
        self.assertEqual(fields(scores, "latest")["wrong"], 2)
        self.assertEqual(fields(scores, "latest")["stale"], 1)
        self.assertEqual(fields(scores, "forward", 0)["stale"], 3)
        self.assertEqual(fields(scores, "net")["rows"], 4)
        self.assertEqual(fields(scores, "three")["rows"], 7)
        self.assertEqual(fields(scores, "three")["wrong"], 0)

    def test_one_page_ambiguity(self):
        history = [
            {"Z": 10, "Y": 25},
            {"Z": 10, "Y": 25} | {f"A{i:03}": 2 for i in range(100)},
            {"Z": 9} | {f"A{i:03}": 2 for i in range(100)},
        ]
        _, scores, lower = survey.compare(history, 0, 2)
        self.assertEqual(lower, {"Z"})
        self.assertEqual(fields(scores, "full", 0)["removed"], 0)
        self.assertEqual(fields(scores, "full", 1)["removed"], 1)
        self.assertEqual(fields(scores, "three", 0)["lower"], 0)
        self.assertEqual(fields(scores, "recent", 0)["lower"], 1)
        self.assertEqual(fields(scores, "recent", 0)["removed"], 1)
        self.assertEqual(fields(scores, "forward", 0)["added"], 100)
        self.assertEqual(fields(scores, "backward", 0)["added"], 0)
        self.assertEqual(fields(scores, "backward", 0)["lower"], 1)

    def test_window_around_baseline(self):
        history = [
            {"A": 10},
            {"A": 9},
            {"A": 9, "B": 3},
            {"B": 3, "A": 9},
            {"B": 3, "A": 9},
        ]
        _, scores, _ = survey.compare(history, 0, 4)
        self.assertEqual(fields(scores, "three")["lower"], 0)
        self.assertEqual(fields(scores, "three")["added"], 1)
        self.assertEqual(fields(scores, "fallback")["lower"], 1)
        self.assertEqual(fields(scores, "forward")["pages"], 4)
        _, scores, _ = survey.compare(history, 3, 4)
        self.assertEqual(fields(scores, "net")["rows"], 0)
        self.assertEqual(fields(scores, "three")["rows"], 1)
        self.assertEqual(fields(scores, "three")["exact"], 1)

    def test_empty_page_and_compression(self):
        self.assertEqual(
            list(survey.pages({})), [([], 2, len(zlib.compress(b"[]", 6)))]
        )
        data = {str(i): (i if i % 2 else None) for i in range(201)}
        batches = list(survey.pages(data))
        self.assertEqual([len(chunk) for chunk, *_ in batches], [100, 100, 1])
        for block, raw, gzip in batches:
            encoded = json.dumps(block, sort_keys=True, separators=(",", ":")).encode()
            self.assertEqual(
                (len(encoded), len(zlib.compress(encoded, 6))), (raw, gzip)
            )

    def test_absent_branch_excluded(self):
        a = {"a": {"X": 2}, "b": {"B": 1}, "c": {}}
        b = {"b": {"B": 1}, "c": {}}
        c = {"a": {"X": 4}, "c": {}}
        rows = survey.timeline([a, b, c], [date(2026, 12, i) for i in (18, 20, 21)])
        self.assertEqual([r["days"] for r in rows], [2, 3, 1])
        self.assertEqual(
            [rows[1]["totals"][k] for k in ("gap", "absent", "branches")], [1, 1, 1]
        )
        self.assertEqual(rows[1]["totals"]["removed"], 0)
        with self.assertRaises(ValueError):
            survey.compare([{}, None, {}], 0, 2)

    def test_three_edition_exhaustion(self):
        states = [
            {k: v for k, v in zip("ab", vals, strict=True) if v}
            for vals in itertools.product((0, 1, 2), repeat=2)
        ]
        for old, middle, current in itertools.product(states, repeat=3):
            _, scores, _ = survey.compare([old, middle, current], 0, 2)
            for mode in set(survey.POLICIES) - {"latest"}:
                self.assertEqual(fields(scores, mode)["wrong"], 0)
            missed = {
                k
                for k in "ab"
                if old.get(k) != current.get(k) and middle.get(k) == current.get(k)
            }
            self.assertEqual(fields(scores, "latest")["wrong"], len(missed))
            self.assertEqual(
                fields(scores, "forward", 0)["wrong"],
                sum(middle.get(k) != current.get(k) for k in "ab"),
            )


class Evidence(unittest.TestCase):
    def test_reuse_overlap_and_price_interruption(self):
        sample = [
            {"S": {"X": 7}},
            {"S": {"A": 2}},
            {"S": {"A": 2, "X": 6}},
            {"S": {"A": 3, "X": 6}},
            {"S": {"A": 4, "X": 6}},
        ]
        rows = survey.timeline(
            sample, [date(2026, 12, i) for i in range(1, 6)], shared=True
        )
        self.assertEqual(rows["distinct"]["3"], [1, 1])
        self.assertEqual(rows["windows"][2]["totals"]["through_lower"], 0)
        self.assertEqual(rows["windows"][3]["methods"]["archived"][-1][4], 2)
        self.assertEqual(rows["windows"][3]["methods"]["powers"][-1][4], 1)
        self.assertEqual(rows["origin"]["net"][0], 10)
        self.assertEqual(rows["origin"]["full"][0], 4)
        self.assertEqual(rows["origin"]["powers"][0], 9)
        self.assertEqual(rows["origin"]["archived"][0], 4)

    def test_real_windows(self):
        doc = survey.verify()
        for key, branches, folds, first, added, lower, removed, compressed in (
            ("goodpharm", 420, 5, 3, 9023, 115, 5466, 123740),
            ("netivhased", 346, 4, 0, 3437, 76, 5691, 63377),
        ):
            end = doc["totals"][key]["3"]
            self.assertEqual(end["totals"]["pairs"], folds)
            self.assertEqual(end["totals"]["branches"], branches)
            self.assertEqual(fields(end["methods"], "latest")["exact"], first)
            for mode in (
                "net",
                "three",
                "forward",
                "backward",
                "powers",
                "archived",
                "fallback",
                "full",
                "recent",
            ):
                v = fields(end["methods"], mode)
                self.assertEqual(
                    (v["added"], v["lower"], v["removed"], v["exact"], v["stale"]),
                    (added, lower, removed, branches, 0),
                )
            self.assertEqual(fields(end["methods"], "three")["compressed"], compressed)
            for g, window in doc["totals"][key].items():
                if g.isdigit():
                    volume = window["totals"]["branches"]
                    for tag in ("powers", "archived", "fallback", "net", "full"):
                        self.assertEqual(
                            fields(window["methods"], tag)["exact"], volume
                        )

    def test_mutated_evidence(self):
        from copy import deepcopy

        package = survey.verify()
        for path, value in [
            (["windows", 0, "days"], 8),
            (["origin", "archived", 0], 10**8),
            (["windows", 0, "methods", "net", 2, 4], 1),
            (["distinct", "3", 1], -1),
            (["windows", 0, "totals", "lower"], 42),
        ]:
            raw = deepcopy(package["series"])
            changed = raw["goodpharm"]
            for k in path[:-1]:
                changed = changed[k]
            changed[path[-1]] = value
            with self.assertRaises(ValueError):
                survey.package(raw)

    def test_date_gap_and_prior_absence(self):
        d = survey.verify()
        g = d["totals"]["goodpharm"]["3"]["totals"]
        n = d["totals"]["netivhased"]["3"]["totals"]
        self.assertEqual((g["lower"], g["through_lower"]), (115, 0))
        self.assertEqual((n["lower"], n["through_lower"]), (76, 76))
        self.assertEqual(d["series"]["netivhased"]["distinct"]["3"], [38, 1])
        consecutive = d["totals"]["netivhased"]["daily3"]
        self.assertEqual(consecutive["totals"]["branches"], 261)

        def ratio(group, cost):
            volumes = [fields(group["methods"], mode) for mode in ("full", "three")]
            full, delta = [v["compressed"] + v["pages"] * cost for v in volumes]
            return full / delta

        self.assertGreater(ratio(consecutive, 289), 10)
        self.assertLess(ratio(consecutive, 290), 10)
        total = d["totals"]["netivhased"]["3"]
        self.assertGreater(ratio(total, 145), 10)
        self.assertLess(ratio(total, 146), 10)

    def test_cross_origin_cost_inversion(self):
        d = survey.verify()
        for chain in d["series"]:
            groups = d["totals"][chain]["all"]["methods"]

            def cost(k, reuse, groups=groups, chain=chain):
                a = fields(groups, k)
                if not reuse:
                    return a["pages"] * 256 + a["compressed"]
                _, p, _, z = d["series"][chain]["origin"][k]
                return p * 256 + z

            for reuse in (False, True):
                options = {k: cost(k, reuse) for k in d["series"][chain]["origin"]}
                self.assertEqual(
                    min(options, key=options.get), "forward" if reuse else "net"
                )
