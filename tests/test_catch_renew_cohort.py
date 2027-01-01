"""Check exact common-boundary costs, sharing limits and observation-only scoring."""

import gzip
import itertools
import json
import unittest
from unittest.mock import patch

from optional import catch_renew_cohort as study


def signal_path(values):
    active = {}
    signals = []
    for index, value in enumerate(values):
        active, events = study.p.emit(active, {8: value}, index)
        if events:
            signals.append(index)
    return 0, values, signals


def row(key, age):
    return study.compact(str(key)), study.compact([str(key), 10, True]), age


class Lists(unittest.TestCase):
    def test_watch_lists_have_unique_prefixes_and_repeat_independently(self):
        a = study.lists(range(900), "one")
        self.assertEqual(a, study.lists(reversed(range(900)), "one"))
        self.assertNotEqual(a, study.lists(range(900), "two"))
        self.assertEqual(len(a), 64)
        for basket in a:
            self.assertEqual(len(set(basket)), 256)
        self.assertLess(len(set().union(*a)), sum(map(len, a)))

    def test_same_plate_duplicates_are_shared_only_within_a_group(self):
        slots = [{8: row(8, 0), 16: row(16, 1), 24: row(24, 2)}, {8: row(8, 3)}]
        separate = study.physical(slots, [{8, 16}, {8, 24}])
        shared = study.physical(slots, [{8, 16, 24}])
        self.assertEqual(
            (shared["periodic"]["calls"], shared["periodic"]["items"]), (2, 4)
        )
        self.assertEqual(
            (separate["periodic"]["calls"], separate["periodic"]["items"]), (4, 6)
        )
        self.assertEqual([shared[str(k)]["items"] for k in study.WAIT], [1, 2, 4, 4, 4])
        self.assertEqual(
            [separate[str(k)]["items"] for k in study.WAIT], [2, 3, 6, 6, 6]
        )

    def test_gzip_size_chunks_and_actual_decoded_rows(self):
        bodies = []
        original = gzip.compress

        def capture(payload, **kw):
            blob = original(payload, **kw)
            bodies.append(gzip.decompress(blob))
            return blob

        with patch.object(study.gzip, "compress", side_effect=capture):
            record = dict(
                zip(
                    study.FIELDS,
                    study.wire([row(i, 0) for i in range(203)]),
                    strict=True,
                )
            )
        study.validate_wire(record)
        self.assertEqual([len(json.loads(raw)) for raw in bodies], [100, 100, 3])
        self.assertEqual(sum(map(len, bodies)), record["raw"])
        self.assertEqual(
            (record["calls"], record["items"], record["full"], record["small"]),
            (3, 203, 2, 1),
        )
        self.assertEqual(
            record["request"],
            sum(len(study.compact([r[0] for r in json.loads(raw)])) for raw in bodies),
        )

    def test_do_not_borrow_a_newer_offer_for_an_old_trigger(self):
        path = signal_path([2, -3, 2, -4, 1, -6, 2, 0])
        slots = [{} for _ in range(8)]
        grade = study.cells(8, path, list(range(8)), slots)
        self.assertEqual(grade["counts"]["eligible"], 2)
        self.assertEqual(grade["e1"]["partial"], 1)
        self.assertEqual(grade["e2"]["stale"], 2)
        self.assertGreater(grade["e4"]["merged"], 0)
        self.assertGreater(grade["e4"]["gap"], 0)
        self.assertEqual(grade["e4"]["panel"], 0)
        self.assertEqual(study.physical(slots, [{8}])["4"]["items"], 5)

    def test_all_boundaries_match_explicit_phase_simulation(self):
        for inside in itertools.product((1, 2, -1, -3), repeat=4):
            path = signal_path([1, *inside, 1, -2])
            _, values, events = path
            end = len(values)
            slots = [{} for _ in values]
            grade = study.cells(8, path, list(range(end)), slots)
            for k in study.WAIT:
                actual = grade[f"e{k}"]
                expected = dict.fromkeys(("hit", "stale", "merged", "panel", "wait"), 0)
                for offset in range(k):
                    pending = []
                    for i in range(1, end):
                        if i in events:
                            pending.append(i)
                        if i % k == offset and pending:
                            expected["merged"] += len(pending) - 1
                            trigger = pending[-1]
                            pending = []
                            expected["wait"] += i - trigger
                            proof = next(
                                -n for n in reversed(values[:trigger]) if n < 0
                            )
                            valid = (
                                all(v > 0 for v in values[trigger : i + 1])
                                and values[i] < proof
                            )
                            expected["hit" if valid else "stale"] += 1
                    expected["panel"] += len(pending)
                self.assertEqual(expected, {f: actual[f] for f in expected})
            for k in study.PERIOD:
                expected = 0
                for offset in range(k):
                    normal = 0
                    for i in range(1, end):
                        sale = values[i]
                        if sale < 0:
                            normal = -sale
                        elif i % k == offset and sale < normal:
                            expected += 1
                            normal = 0
                self.assertEqual(expected, grade[f"p{k}"]["hit"])

    def test_fees_count_all_offsets_and_receivers(self):
        one = {"request": 10, "gzip": 40, "calls": 1}
        many = {"request": 20, "gzip": 60, "calls": 2}
        inputs = {
            "hosts": {
                "1": {"periodic": many, "4": many},
                "16": {"periodic": one, "4": one},
            }
        }
        self.assertEqual(study.price(inputs, 500, 16, "e4"), 562 + 4 * 4 * 500)
        self.assertEqual(study.price(inputs, 500, 16, "p14"), 562)
        self.assertEqual(study.price(inputs, 500, 16, "e4", False), 1104 + 4 * 4 * 500)
        self.assertEqual(study.price(inputs, 500, 16, "p7", False), 1104)


class Recorded(unittest.TestCase):
    def test_changed_counts_and_identifiers_are_rejected(self):
        for edit in (
            lambda x: x["grade"]["e4"].update(stale=-1),
            lambda x: x["grade"]["e1"].update(hit=1),
            lambda x: x["grade"]["counts"].update(watches=True),
            lambda x: x["hosts"]["64"]["periodic"].update(private=[]),
            lambda x: x["hosts"]["1"]["1"].update(calls=0),
            lambda x: x["hosts"].pop("16"),
        ):
            doc = json.loads(study.FILE.read_bytes())
            edit(doc["panels"]["summer"]["regions"]["us"]["lists"]["256"])
            with self.assertRaises(ValueError):
                study.report(doc)

    def test_public_rollups_and_reversal(self):
        data = study.verify()
        for width, basket in data.items():
            grade = basket["grade"]
            self.assertEqual(grade["e2"]["hit"], 2 * grade["counts"]["eligible"])
            for k in (7, 14):
                for label in ("hit", "same_hit", "partial"):
                    self.assertEqual(grade[f"p{k}"][label], grade[f"e{k}"][label])
            for count, group in basket["pool"].items():
                wins = (
                    16
                    if (width, count) in {("256", "16"), ("256", "64"), ("64", "64")}
                    else 0
                )
                self.assertEqual(group["e1"]["wins"]["14"], wins)
        large = data["256"]
        self.assertEqual(large["grade"]["e4"]["hit"], 104326)
        for group, expected in (
            ("1", (24466, 153103)),
            ("16", (18501, 10847)),
            ("64", (11553, 3041)),
        ):
            costs = large["pool"][group]
            averaged = tuple(
                round(costs[k]["bytes"] / costs[k]["denominator"])
                for k in ("p14", "e1")
            )
            self.assertEqual(averaged, expected)
