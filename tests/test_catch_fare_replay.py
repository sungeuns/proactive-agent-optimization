import hashlib
import json
import unittest
from fractions import Fraction
from itertools import combinations, combinations_with_replacement, product

from optional import catch_fare_replay as lab


class ReceiptReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = lab.series()
        cls.report = json.loads(lab.FILE.read_bytes())["results"]

    def test_record_and_plan(self):
        before = lab.PLAN.read_bytes().split("## 첫 집계".encode())[0].rstrip() + b"\n"
        self.assertEqual(
            hashlib.sha256(before).hexdigest(),
            "b8c632cb9d845bfee28ed19c20d5ab5774c800c018d7906ed13b070eb8037d38",
        )
        self.assertEqual(lab.encode(lab.run()), lab.FILE.read_bytes())
        changed = json.loads(lab.FILE.read_bytes())
        changed["results"]["meter"]["all"]["highest"]["first"] += 1
        with self.assertRaises(ValueError):
            lab.verify(changed)

    def test_cart_arithmetic(self):
        doc = json.loads((lab.HERE / "sieve.json").read_bytes())
        row = doc["shops"][0]["cases"][1]["seller"]["full"][2]
        next(iter(row.values()))[2] += 1
        with self.assertRaises(ValueError):
            list(lab.sieve(doc))
        doc = json.loads((lab.HERE / "meter-live.json").read_bytes())
        doc["scenes"]["A"][3]["carts"]["A0"]["shipping"] += 1
        with self.assertRaises(ValueError):
            list(lab.meter(doc))

    def test_repeated_hits_only_count_once_for_first(self):
        for domain, totals in [("sieve", (1440, 508, 95)), ("meter", (61, 25, 8))]:
            scores = self.report[domain]["all"]["all"]
            self.assertEqual(
                [scores[k] for k in ("reads", "hits", "first")], list(totals)
            )
            rounds = self.data[domain]
            split = len(rounds) // 2
            for panel in (rounds[:split], rounds[split:]):
                seen = set()
                for rows in panel:
                    for r in rows:
                        self.assertEqual(r.first, r.actual <= 0 and r.sku not in seen)
                        if r.actual <= 0:
                            seen.add(r.sku)

    def test_budget_respects_information_boundary(self):
        for domain, rounds in self.data.items():
            for rows in rounds:
                blind = [r._replace(actual=0, first=True) for r in reversed(rows)]
                for k in (0, *lab.BUDGETS[domain]):
                    for policy in ("price", "rank", "filter", "reserve"):
                        picked = lab.rank(rows, policy, k)
                        self.assertLessEqual(len(picked), k)
                        self.assertEqual(
                            [r.sku for r in picked],
                            [r.sku for r in lab.rank(blind, policy, k)],
                        )

    def test_trigger_not_just_one_more_probe(self):
        stats = self.report["sieve"]["all"]
        self.assertEqual(stats["prior"]["first"], 29)
        self.assertEqual(stats["probe"]["first"], 32)
        self.assertEqual(stats["expand_0"]["first"], 83)
        high = stats["highest"]
        self.assertEqual(high["first"], 95)
        self.assertEqual(high["hits"], 491)
        self.assertEqual(high["additional_first"], 65)
        self.assertEqual(
            stats["prior"]["reads"] + high["probes"] + high["additional"], 1104
        )

    def test_threshold_change_can_favor_highest_unit(self):
        rows = self.data["meter"][2]
        self.assertEqual(lab.audit(rows, 1)["first"], 0)
        self.assertEqual(lab.audit(rows, 1, key=lab.high)["first"], 2)
        self.assertEqual(lab.audit(rows, 1, key=lab.high)["reads"], 4)
        self.assertEqual(self.report["meter"]["all"]["highest"]["first"], 8)

    def test_uniform_expectation_by_enumerating_subsets(self):
        for gaps in product((-1, 0, 1, 2, 3), repeat=3):
            rows = [
                lab.Item(str(i), i, 2, 2, gap, gap <= 0 and i == 1)
                for i, gap in enumerate(gaps)
            ]
            for n in range(5):
                samples = list(combinations(rows, min(n, len(rows))))
                observed = []
                for sample in samples:
                    tail = (
                        [r for r in rows if r not in sample]
                        if any(r.actual < 2 for r in sample)
                        else []
                    )
                    observed.append(
                        lab.score([*sample, *tail])
                        | {
                            "additional": len(tail),
                            "additional_hits": sum(r.actual <= 0 for r in tail),
                            "additional_first": sum(r.first for r in tail),
                            "expanded": bool(tail),
                        }
                    )
                exact = lab.audit(rows, n, random=True)
                for key in observed[0]:
                    self.assertEqual(
                        exact[key],
                        Fraction(sum(o[key] for o in observed), len(samples)),
                    )

    def test_no_extra_sampling_after_known_decline(self):
        rows = [lab.Item("a", 2, 0, 0, -1, True), lab.Item("b", 3, 2, 2, 1, False)]
        for uniform in (False, True):
            measure = lab.audit(rows, 1, random=uniform)
            self.assertEqual(measure["probes"], 0)
            self.assertEqual(measure["empty_expansions"], 1)
            self.assertEqual(measure["reads"], 2)
            self.assertEqual(lab.audit([], 4, random=uniform)["reads"], 0)

    def test_monotone_bound_for_every_small_tariff_and_budget(self):
        for fees in combinations_with_replacement(range(5), 4):
            for cap in range(1, 13):
                rows = [
                    lab.Item(str(p), p, 1, 1, p + fee - cap, False)
                    for p, fee in zip(range(5, 1, -1), fees, strict=True)
                ]
                self.assertTrue(lab.monotone(rows))
                self.assertEqual(
                    lab.score(lab.descending(rows))["hits"], lab.score(rows)["hits"]
                )

    def test_highest_probe_when_all_deferred_items_share_a_prior_charge(self):
        for fees in combinations_with_replacement(range(5), 4):
            for cap, previous in product(range(5, 10), range(5)):
                rows = [
                    lab.Item(str(p), p, 1, p + previous - cap, p + fee - cap, False)
                    for p, fee in zip(range(5, 1, -1), fees, strict=True)
                ]
                self.assertEqual(
                    lab.audit(rows, 1, key=lab.high)["hits"], lab.score(rows)["hits"]
                )

    def test_monotone_current_charge_alone_does_not_guarantee_detection(self):
        # Both charged 2 now, but only the cheaper one's prior charge was 3.
        rows = [lab.Item("x", 5, 1, 1, 1, False), lab.Item("y", 4, 1, 1, 0, True)]
        self.assertTrue(lab.monotone(rows))
        self.assertEqual(lab.audit(rows, 1, key=lab.high)["first"], 0)

    def test_do_not_skip_on_equal_cap_or_assume_tied_prices_share_fees(self):
        rows = [lab.Item("x", 5, 0, 0, 1, False), lab.Item("y", 4, 0, 0, 0, True)]
        self.assertEqual(lab.descending(rows), rows)
        self.assertFalse(lab.monotone([rows[0], rows[1]._replace(unit=5)]))

    def test_fee_exceptions_break_price_order_guarantee(self):
        rows = self.data["sieve"][4]
        self.assertFalse(lab.monotone(rows))
        chosen = lab.descending(rows)
        missed = next(r for r in rows if r.sku == "X36")
        self.assertTrue(missed.first)
        self.assertNotIn(missed, chosen)
        self.assertEqual(self.report["sieve"]["all"]["descending"]["missed_rounds"], 8)
        self.assertEqual(self.report["meter"]["all"]["descending"]["violations"], 0)
