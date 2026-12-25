import io
import unittest

from experiments import field, field_followup
from experiments.field_cases import DAY, Revision, histories


class Followup(unittest.TestCase):
    def test_final_read_at_current_time_and_race_after_read(self):
        original = next(histories("dev", 6101, 1, 1))
        base = Revision(0, 12000, 0, 0, "A", "USD", True, True, True, DAY)
        sale = base._replace(at=100, price=9000)
        case = original._replace(
            currency="USD",
            opt_in=True,
            revoke=DAY,
            limit=9000,
            transit=3,
            revisions=(base, sale, base._replace(at=111)),
            packets=((100, 1, 110),),
            service_down=(0, 0),
            device_offline=(0, 0),
            quote_lag=10,
        )

        def run(c, mode, gap):
            trace = field.play(c, "adaptive", 2, reserve=True, final=mode, gap=gap)
            return field.grade(c, field.oracle(c), trace), trace

        cached, _ = run(case, "cached", 3)
        fresh, trace = run(case, "checkout", 3)
        self.assertEqual(cached.invalid, 1)
        self.assertEqual(fresh.invalid, 0)
        self.assertEqual(trace.queries, [(110, 1), (113, 2)])
        # A rollback one second after the bypass can still invalidate a delayed commit.
        late = case._replace(revisions=(base, sale, base._replace(at=114)))
        self.assertEqual(run(late, "checkout", 0)[0].delay, 13)
        self.assertEqual(run(late, "checkout", 3)[0].invalid, 1)
        self.assertFalse(run(late._replace(revoke=116), "checkout", 3)[1].receipts)
        self.assertFalse(
            run(late._replace(service_down=(113, 114)), "checkout", 0)[1].receipts
        )

    def test_new_merchants_and_budget_accounting(self):
        self.assertTrue(set(field.SEEDS).isdisjoint(field_followup.SEEDS))
        totals = field_followup.generate(io.BytesIO(), count=10, merchants=2)
        self.assertEqual(totals["n"], 60)
        for budget, panel in totals["caps"].items():
            for arm in panel["policies"].values():
                self.assertLessEqual(arm["reads"], int(budget) * 60)
                self.assertLessEqual(arm["final_reads"], arm["reads"])
                self.assertEqual(arm["unauthorized"], 0)
                self.assertEqual(arm["duplicates"], 0)
            for pair, counts in panel["pairs"].items():
                a, b = pair.split("_vs_")
                self.assertEqual(
                    counts["gained"] - counts["lost"],
                    panel["policies"][a]["hits"] - panel["policies"][b]["hits"],
                )
