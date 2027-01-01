"""Boundary and paired accounting checks for the fresh-seed simulation."""

import json
import unittest

from experiments import field, field_followup, scale


def sale(arrival=601, correction=613, known=True):
    regular = field.Revision(0, 900, 0, 0, "A", "KRW", True, True, True, field.DAY)
    offer = regular._replace(at=600, price=680, delivery=20, known=known, expires=1800)
    return field.Case(
        id="test",
        merchant="shop",
        scenario="correction",
        product="mattress",
        currency="KRW",
        limit=700,
        opt_in=True,
        revoke=field.DAY,
        page_lag=0,
        quote_lag=0,
        callback_blackout=(0, 0),
        service_down=(0, 0),
        device_offline=(0, 0),
        transit=10,
        revisions=(regular, offer, regular._replace(at=correction)),
        packets=((600, 1, arrival),),
    )


class ScaleTests(unittest.TestCase):
    def test_rollback_during_final_gap_and_before_last_read(self):
        truth = [(600, 613, 700)]
        outcomes = scale.observe(sale(), truth)
        fast = outcomes["repaired_1s"]
        self.assertEqual(fast.trace.queries, [(601, 1), (611, 1)])
        self.assertEqual(fast.trace.receipts, [(612, 700, 1)])
        self.assertEqual(fast.finals, 1)
        slow = outcomes["repaired_15s"]
        self.assertEqual(slow.trace.queries, fast.trace.queries)
        self.assertEqual(slow.score.invalid, 1)
        self.assertIsNone(slow.score.delay)
        changed = scale.observe(sale(correction=611), [(600, 611, 700)])
        self.assertEqual(changed["adaptive"].score.invalid, 1)
        self.assertEqual(changed["repaired_1s"].trace.receipts, [])

    def test_inclusive_deadline_and_disclosure(self):
        for arrival in (1489, 1490):
            case = sale(arrival=arrival, correction=1800, known=False)
            outcomes = scale.observe(case, [(600, 1800, 700)])
            self.assertIsNone(outcomes["original_1s"].score.delay)
            self.assertEqual(outcomes["repaired_1s"].timely, arrival == 1489)
            self.assertEqual(outcomes["repaired_1s"].score.delay, arrival + 11 - 600)

    def test_filter_preserves_sellout_and_revocation_but_gap_can_still_fail(self):
        for at in (611, 612):
            c = sale()
            initial, offer, _ = c.revisions
            c = c._replace(
                revisions=(initial, offer, offer._replace(at=at, stock=False)),
                packets=c.packets + ((at, 2, at + 1),),
            )
            self.assertEqual(scale.stock_wakes(c)._replace(packets=c.packets), c)
            self.assertEqual(scale.stock_wakes(c).packets, ((600, 1, 601),))
            obs = scale.observe(c, [(600, at, 700)], scale.RECOVERY)["in_stock"]
            self.assertEqual(len(obs.trace.receipts), int(at == 612))
            self.assertEqual(obs.score.invalid, int(at == 612))
        revoked = sale()._replace(revoke=612)
        obs = scale.observe(revoked, [(600, 612, 700)], scale.RECOVERY)["in_stock"]
        self.assertEqual(obs.trace.receipts, [])

    def test_late_sold_out_hint_can_reveal_an_unannounced_restock(self):
        c = sale()
        initial, offer, _ = c.revisions
        c = c._replace(
            revisions=(initial, offer._replace(stock=False), offer._replace(at=650)),
            packets=((600, 1, 680), (650, 2, -1)),
        )
        outcomes = scale.observe(c, [(650, 1800, 700)], scale.RECOVERY)
        self.assertEqual(outcomes["repaired_1s"].score.delay, 41)
        self.assertIsNone(outcomes["in_stock"].score.delay)

    def test_matched_histories_and_request_budgets(self):
        for case in field.histories("holdout", scale.SEEDS[0], 50, 2):
            outcomes = scale.observe(case, field.oracle(case))
            for name, obs in outcomes.items():
                self.assertLessEqual(len(obs.trace.queries), 4)
                self.assertLessEqual(obs.finals, len(obs.trace.queries))
                if name in ("fixed", "adaptive"):
                    self.assertEqual(field.play(case, name, 4), obs.trace)
        report = scale.generate(count=25, merchants=2)
        self.assertEqual(report["overall"]["n"], 350)
        for name, arm in report["overall"]["arms"].items():
            self.assertEqual(arm["requests"], arm["reads"] + arm["callbacks"])
            if name.startswith("fixed"):
                self.assertEqual(arm["callbacks"], 0)
            else:
                self.assertEqual(
                    arm["callbacks"], report["overall"]["arms"]["adaptive"]["callbacks"]
                )

    def test_all_saved_failures_and_paired_differences(self):
        report = json.loads(scale.REPORT.read_text())
        self.assertEqual(len(set(report["seeds"])), 7)
        self.assertTrue(set(report["seeds"]).isdisjoint(field.SEEDS + field_followup.SEEDS))
        self.assertEqual(report["merchants"], 126)
        self.assertEqual(report["overall"]["n"], 100800)
        recovery = report["recovery"]
        self.assertTrue(set(recovery["seeds"]).isdisjoint(report["seeds"]))
        self.assertEqual(recovery["merchants"], 54)
        self.assertEqual(recovery["overall"]["n"], 43200)
        self.check_accounting(report)
        self.check_accounting(recovery)

    def check_accounting(self, report):
        self.assertEqual(len(report["by_scenario"]), 13)
        for group in ("by_seed", "by_scenario"):
            panels = report[group].values()
            for name, overall in report["overall"]["arms"].items():
                for key in (
                    "hits",
                    "timely",
                    "misses",
                    "invalid",
                    "requests",
                    "reads",
                    "final_reads",
                ):
                    self.assertEqual(overall[key], sum(p["arms"][name][key] for p in panels))
            for panel in (*panels, report["overall"]):
                primary = panel["arms"][report["primary"]]
                for ref, counts in panel["primary_vs"].items():
                    other = panel["arms"][ref]
                    for key, gain, loss in (
                        ("hits", "gained", "lost"),
                        ("timely", "timely_gained", "timely_lost"),
                        ("invalid", "invalid_created", "invalid_prevented"),
                    ):
                        self.assertEqual(primary[key] - other[key], counts[gain] - counts[loss])


if __name__ == "__main__":
    unittest.main()
