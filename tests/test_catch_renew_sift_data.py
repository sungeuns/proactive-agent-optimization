import json
from hashlib import sha256
from random import Random
from unittest import TestCase

from optional import catch_renew_sift_data as s


class SiftData(TestCase):
    def test_tied_changes_are_one_publication(self):
        panels = [
            {"a": (100, False), "b": (100, False)},
            {"a": (81, True), "b": (80, True)},
            {"a": (79, True), "b": (85, True)},
        ]
        result = s.score(panels, ["a", "b"], sizes=(2,))
        self.assertEqual(result, s.score(panels, ["b", "a"], sizes=(2,)))
        row = result["budgets"]["80"]
        self.assertEqual(row["eligible"], 2)
        self.assertEqual(row["idHits"], 1)
        self.assertEqual(row["lastSnapshot"], 1)
        self.assertEqual(row["nextStillValid"], 0)
        self.assertEqual(
            row["lists"]["2"], {"reads": 2, "hits": 1, "otherFirst": 0, "sameOver": 1}
        )

    def test_earlier_other_drop_and_later_over_budget(self):
        panels = [
            {"a": (100, False), "b": (100, False), "c": (100, False)},
            {"a": (100, False), "b": (95, True), "c": (100, False)},
            {"a": (85, True), "b": (95, True), "c": (50, True)},
            {"a": (80, True), "b": (95, True), "c": (50, True)},
        ]
        result = s.score(panels, ["a", "b", "c"], sizes=(3,))
        self.assertEqual(result["idReads"], 3)
        row = result["budgets"]["80"]
        self.assertEqual(
            row["lists"]["3"], {"reads": 3, "hits": 0, "otherFirst": 2, "sameOver": 0}
        )
        self.assertEqual(row["idHits"], 1)
        self.assertEqual(row["nextStillValid"], 1)
        self.assertEqual(result["budgets"]["50"]["eligible"], 1)

    def test_missing_quotes_break_adjacency_and_regular_price_is_not_an_offer(self):
        panels = [
            {"k": (100, False)},
            {},
            {"k": (70, True)},
            {"k": (65, False)},
            {"k": (65, True)},
            {"k": (49, True)},
        ]
        self.assertEqual(s.drops(panels, "k"), [(5, 49)])
        no_offer = s.score(panels[:-1], ["k"], sizes=(1,))
        self.assertEqual(no_offer["signals"], 0)
        self.assertEqual(no_offer["budgets"]["80"]["lists"]["1"]["reads"], 0)

    def test_fixed_population_from_first_observation(self):
        normal = {str(k): (100, False) for k in range(1004)}
        first = {**normal, "missing": None, "sale": (99, True)}
        pool, enrolled = s.enroll(first, "test")
        self.assertEqual(set(pool), set(normal))
        self.assertEqual(len(enrolled), 1000)
        self.assertEqual(
            enrolled, s.enroll(dict(reversed(list(first.items()))), "test")[1]
        )
        result = s.window([first, {}], "test", 0)
        self.assertEqual(result["enrolled"], 1000)
        self.assertEqual(result["signals"], 0)

    def test_published_totals_and_rejection_of_inconsistent_counts(self):
        raw = s.OUT.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), s.PIN)
        doc = json.loads(raw)
        s.check(doc)
        row = doc["markets"]["wool"]["windows"]["8"][0]
        row["budgets"]["80"]["lists"]["100"]["otherFirst"] += 1
        with self.assertRaises(ValueError):
            s.check(doc)

    def test_online_broadcast_matches_batch_score(self):
        # Independent streaming implementation consumes the first matching
        # broadcast with no future information, before the next panel arrives.
        rng = Random(382)
        for _ in range(120):
            keys = [str(k) for k in range(10)]
            panels = [dict.fromkeys(keys, (100, False))]
            for _ in range(7):
                panels.append(
                    {
                        k: rng.choice(
                            [
                                None,
                                (101, False),
                                (100, False),
                                (50, True),
                                (81, True),
                                (80, True),
                                (49, True),
                            ]
                        )
                        for k in keys
                    }
                )
            any_tick = None
            id_ticks = {}
            qualified = {}
            for t in range(1, len(panels)):
                for k in keys:
                    old = panels[t - 1][k]
                    new = panels[t][k]
                    if not (old and new and new[1] and new[0] < old[0]):
                        continue
                    any_tick = any_tick or t
                    id_ticks.setdefault(k, t)
                    if new[0] <= 80:
                        qualified.setdefault(k, t)
            row = s.score(panels, keys, sizes=(10,))
            b = row["budgets"]["80"]
            self.assertEqual(row["idReads"], len(id_ticks))
            self.assertEqual(b["eligible"], len(qualified))
            self.assertEqual(
                b["idHits"], sum(id_ticks[k] == t for k, t in qualified.items())
            )
            self.assertEqual(
                b["lists"]["10"]["hits"], sum(t == any_tick for t in qualified.values())
            )

    def test_primary_table(self):
        doc = json.loads(s.OUT.read_bytes())
        for market, counts in (
            ("steam", (212000, 10597, 5651, 10597)),
            ("wool", (25000, 8750, 5472, 8743)),
        ):
            table = s.summary(doc["markets"][market]["windows"]["8"], 80, 100)
            self.assertEqual(
                tuple(table[k] for k in ("enrolled", "eligible", "hits", "idHits")),
                counts,
            )
