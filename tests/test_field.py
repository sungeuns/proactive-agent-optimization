"""Independent edge cases, policy causality and paired aggregation checks."""

import hashlib
import io
import json
import unittest

from experiments import field
from experiments.field_cases import DAY, MIX, SEEDS, SPLITS, Case, Revision, histories


def watch(**changes):
    initial = Revision(0, 10000, 0, 0, "A", "USD", True, True, True, DAY)
    sale = Revision(100, 7300, 500, 200, "A", "USD", True, True, True, 700)
    case = Case(
        "watch",
        "store",
        "test",
        "shoes",
        "USD",
        8000,
        True,
        DAY,
        0,
        0,
        (0, 0),
        (0, 0),
        (0, 0),
        2,
        (initial, sale),
        ((100, 1, 101),),
    )
    return case._replace(**changes)


def score(case, policy, **kwargs):
    return field.grade(case, field.oracle(case), field.play(case, policy, **kwargs))


class Boundaries(unittest.TestCase):
    def test_total_including_shipping_and_fees(self):
        c = watch()
        self.assertEqual(field.oracle(c), [(100, 700, 8000)])
        self.assertEqual(score(c, "adaptive").delay, 3)
        self.assertEqual(score(c, "naive_push").wrong_total, 1)
        for change in (
            {"fees": 201},
            {"allowed": False},
            {"stock": False},
            {"sku": "B"},
            {"currency": "EUR"},
        ):
            alt = watch(revisions=(c.revisions[0], c.revisions[1]._replace(**change)))
            self.assertFalse(field.oracle(alt))
            self.assertFalse(field.play(alt, "bounded").receipts)

    def test_true_charge_can_be_hidden_from_reader(self):
        base, promo = watch().revisions
        c = watch(revisions=(base, promo._replace(known=False)))
        self.assertTrue(field.oracle(c))
        self.assertFalse(field.play(c, "guarded_push").receipts)

    def test_consent_and_expiry_are_exclusive_at_doorstep(self):
        for p in field.POLICIES:
            self.assertEqual(field.play(watch(opt_in=False), p), ([], [], 0))
        c = watch(revoke=103)
        self.assertEqual(field.oracle(c), [(100, 103, 8000)])
        self.assertEqual(score(c, "naive_push").unauthorized, 1)
        for p in ("bounded", "guarded_push", "adaptive"):
            self.assertFalse(field.play(c, p).receipts)
            self.assertFalse(field.play(watch(transit=599), p).receipts)
        self.assertEqual(score(watch(revoke=104), "adaptive").delay, 3)

    def test_out_of_order_and_replay(self):
        c = watch(packets=((100, 1, 114), (105, 1, 106), (109, 1, 110)))
        self.assertEqual(score(c, "naive_push").duplicates, 2)
        self.assertEqual(field.play(c, "guarded_push").queries, [(106, 1)])
        self.assertEqual(score(c, "adaptive").delay, 8)

    def test_version_gap_and_stale_storefront(self):
        c = watch(quote_lag=25, page_lag=550)
        self.assertIsNone(score(c, "bounded").delay)
        self.assertIsNone(score(c, "naive_push").delay)
        self.assertEqual(field.play(c, "adaptive").queries, [(101, 0), (401, 1)])
        self.assertEqual(score(c, "adaptive").delay, 303)
        self.assertIsNone(score(c, "adaptive", cap=1).delay)
        base, sale = c.revisions
        flash = c._replace(revisions=(base, sale._replace(expires=250)))
        self.assertIsNone(score(flash, "adaptive").delay)
        self.assertEqual(score(flash, "adaptive", backoff=15).delay, 63)

    def test_offline_queue_rollback_cost_and_residual_race(self):
        base, sale = watch().revisions
        c = watch(
            revisions=(base, sale, base._replace(at=102)), device_offline=(100, 200)
        )
        self.assertEqual(score(c, "bounded").unavailable, 1)
        self.assertEqual(field.play(c, "adaptive").queries[:2], [(101, 1), (200, 2)])
        self.assertFalse(field.play(c, "adaptive").receipts)
        self.assertFalse(field.play(c, "adaptive", cap=1).receipts)
        # A correction inside the 60 s grace interval still leaks a stale alert.
        race = c._replace(device_offline=(0, 0))
        self.assertEqual(score(race, "adaptive").invalid, 1)

    def test_unknown_future_does_not_change_prior_decisions(self):
        c = watch()
        changed = watch(
            revoke=600,
            service_down=(500, 800),
            revisions=(*c.revisions, c.revisions[0]._replace(at=500)),
            packets=(*c.packets, (500, 2, 501)),
        )

        def prefix(trace):
            return [
                [entry for entry in entries if entry[0] < 500]
                for entries in (trace.queries, trace.receipts)
            ]

        for p in field.POLICIES:
            self.assertEqual(prefix(field.play(c, p)), prefix(field.play(changed, p)))

    def test_first_opportunity_sets_clock_even_if_it_is_missed(self):
        base, sale = watch().revisions
        c = watch(
            revisions=(
                base,
                sale,
                base._replace(at=700),
                sale._replace(at=1000, expires=1200),
            ),
            packets=((100, 1, -1), (1000, 3, 1001)),
        )
        self.assertEqual(score(c, "guarded_push").delay, 903)
        self.assertEqual(score(c, "adaptive").delay, 903)


class Population(unittest.TestCase):
    def test_sources_disjoint_and_seeded(self):
        stores = [
            c.merchant
            for split in SPLITS
            for seed in SEEDS
            for c in histories(split, seed, count=1)
        ]
        self.assertEqual(len(set(stores)), 270)
        self.assertEqual(len(stores), 270)
        self.assertEqual(len(MIX), 100)
        self.assertEqual(
            list(histories("dev", SEEDS[0], 4, 1)),
            list(histories("dev", SEEDS[0], 4, 1)),
        )

    def test_causal_budget_checks(self):
        for c in histories("dev", SEEDS[0], count=25):
            self.assertTrue(
                all(a.at < b.at for a, b in zip(c.revisions, c.revisions[1:]))
            )
            for sent, rev, arrived in c.packets:
                self.assertTrue(c.revisions[rev].at <= sent < c.revoke)
                self.assertTrue(arrived == -1 or sent < arrived)
                if c.callback_blackout[0] <= sent < c.callback_blackout[1]:
                    self.assertEqual(arrived, -1)
            for budget in field.BUDGETS:
                for policy, (trace, result) in field.compare(
                    c, field.oracle(c), budget
                ).items():
                    self.assertLessEqual(len(trace.queries), budget)
                    for at, rev in trace.queries:
                        self.assertTrue(c.opt_in and at < c.revoke)
                        if rev > 0:
                            lag = c.page_lag if policy == "naive_push" else c.quote_lag
                            self.assertLessEqual(c.revisions[rev].at + lag, at)
                    if policy != "naive_push":
                        self.assertEqual(
                            (result.unauthorized, result.duplicates), (0, 0)
                        )

    def test_output_and_pair_arithmetic(self):
        stream = io.BytesIO()
        report, _ = field.generate(stream, count=3, merchants=2)
        digest = hashlib.sha256(stream.getvalue()).hexdigest()
        self.assertEqual(digest, report["jsonl_sha256"])
        self.assertEqual(report["n"], 54)
        rows = [json.loads(r) for r in stream.getvalue().splitlines()]
        self.assertEqual(len({r["case"]["id"] for r in rows}), 54)
        for split in SPLITS:
            data = report[split]
            for panel in (data, *data["sensitivity"].values()):
                for p, totals in panel["policies"].items():
                    self.assertEqual(totals["n"], 18)
                    self.assertEqual(
                        totals["hits"] + totals["misses"], totals["eligible"]
                    )
                    self.assertEqual(
                        totals["invalid_only_misses"] + totals["no_alert_misses"],
                        totals["misses"],
                    )
                    self.assertEqual(
                        totals["requests"], totals["reads"] + totals["callbacks"]
                    )
                    if p != "adaptive":
                        pairs = panel["adaptive_vs"][p]
                        self.assertEqual(sum(pairs.values()), 18)
                        self.assertEqual(
                            pairs["gained"] - pairs["lost"],
                            panel["policies"]["adaptive"]["hits"] - totals["hits"],
                        )

    def test_published_example_can_be_replayed(self):
        samples = json.loads(field.SAMPLE.read_text())
        self.assertEqual({r["case"]["scenario"] for r in samples["rows"]}, set(MIX))
        for row in samples["rows"]:
            c = Case(**row["case"])
            c = c._replace(revisions=tuple(Revision(*r) for r in c.revisions))
            truth = field.oracle(c)
            rebuilt = field.row(
                c, "holdout", truth, field.compare(c, truth, field.DEFAULT)
            )
            self.assertEqual(json.loads(field.canonical(rebuilt)), row)


if __name__ == "__main__":
    unittest.main()
