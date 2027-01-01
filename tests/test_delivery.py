"""Independent device timelines and paired summary checks."""

import json
import unittest

from experiments import delivery, field
from experiments.field_cases import DAY, Case, Revision

BASE = Revision(0, 900, 30, 20, "A", "USD", True, True, True, DAY)
SALE = BASE._replace(at=99, price=650, expires=500)


def watch(**changes):
    # Hint at 100, device at 105, late checkout at 119, display at 120.
    case = Case(
        id="delivery",
        merchant="store",
        scenario="sale",
        product="shoes",
        currency="USD",
        limit=700,
        opt_in=True,
        revoke=900,
        page_lag=0,
        quote_lag=0,
        callback_blackout=(0, 0),
        service_down=(0, 0),
        device_offline=(0, 0),
        transit=5,
        revisions=(BASE, SALE),
        packets=((99, 1, 100),),
    )
    return case._replace(**changes)


class DeliveryTests(unittest.TestCase):
    def test_early_control_matches_adaptive_checkout(self):
        for case in (
            watch(),
            watch(opt_in=False),
            watch(revoke=105),
            watch(service_down=(100, 101)),
            watch(service_down=(105, 106)),
            watch(device_offline=(104, 160)),
            watch(revisions=(BASE, SALE, BASE._replace(at=110))),
            watch(revisions=(BASE, SALE._replace(expires=105))),
            watch(packets=((99, 1, -1), (101, 1, 103), (102, 1, 104))),
            watch(packets=(), revoke=DAY, revisions=(BASE, SALE._replace(expires=DAY))),
        ):
            for stall in (0, 14):
                with self.subTest(case=case, stall=stall):
                    finals = []
                    expected = field.play(
                        case,
                        "adaptive",
                        final="checkout",
                        gap=15 + stall,
                        final_reads=finals,
                    )
                    actual = delivery.play(case, stall=stall)
                    self.assertEqual(actual.trace, expected)
                    self.assertEqual(actual.finals, len(finals))

    def test_same_display_clock_even_after_device_outage(self):
        case = watch(device_offline=(104, 160))
        for late, final_at in ((False, 160), (True, 174)):
            for stall in (0, 14):
                result = delivery.play(case, late=late, stall=stall)
                self.assertEqual(result.trace.queries, [(100, 1), (final_at, 1)])
                self.assertEqual(result.trace.receipts, [(175 + stall, 700, 1)])
                self.assertEqual(
                    (result.wakes, result.arrivals, result.finals), (1, 1, 1)
                )

    def test_rollback_at_checkout_and_one_second_later(self):
        at_checkout = watch(revisions=(BASE, SALE, BASE._replace(at=119)))
        early = delivery.play(at_checkout)
        self.assertEqual(early.trace.receipts, [(120, 700, 1)])
        late = delivery.play(at_checkout, late=True)
        self.assertEqual(late.trace.queries, [(100, 1), (119, 2)])
        self.assertEqual(late.trace.receipts, [])
        at_display = watch(revisions=(BASE, SALE, BASE._replace(at=120)))
        race = delivery.play(at_display, late=True, fresh=True)
        self.assertEqual(race.trace.receipts, [(120, 700, 1)])
        self.assertEqual(
            field.grade(at_display, field.oracle(at_display), race.trace).invalid, 1
        )

    def test_cancel_needs_distinct_newer_hint_on_device_strictly_before_display(self):
        for host, offline, cancelled in (
            (114, (0, 0), 1),
            (115, (0, 0), 0),
            (114, (118, 120), 0),
        ):
            with self.subTest(host=host, offline=offline):
                case = watch(
                    revisions=(BASE, SALE, BASE._replace(at=110)),
                    packets=(
                        (99, 1, 100),
                        (101, 1, 102),
                        (110, 2, host),
                        (111, 2, host),
                    ),
                    device_offline=offline,
                )
                result = delivery.play(case, cancel=True)
                self.assertEqual(result.coalesced, 3)
                self.assertEqual((result.relays, result.cancelled), (1, cancelled))
                self.assertEqual(
                    result.trace.receipts, [] if cancelled else [(120, 700, 1)]
                )

    def test_late_checkout_refreshes_the_version_that_can_be_cancelled(self):
        case = watch(
            revisions=(BASE, SALE, SALE._replace(at=110, price=600)),
            packets=((99, 1, 100), (110, 2, 111)),
        )
        result = delivery.play(case, late=True, cancel=True)
        self.assertEqual((result.relays, result.cancelled), (1, 0))
        self.assertEqual(result.trace.receipts, [(120, 650, 2)])

    def test_stall_suppression_can_lose_a_valid_display(self):
        for opaque in (False, True):
            normal = delivery.play(watch(), late=True, opaque=opaque, fresh=True)
            delayed = delivery.play(watch(), late=True, opaque=opaque, stall=14)
            guarded = delivery.play(
                watch(), late=True, opaque=opaque, stall=14, fresh=True
            )
            self.assertEqual(normal.trace.receipts, [(120, 700, 1)])
            self.assertEqual(delayed.trace.receipts, [(134, 700, 1)])
            self.assertEqual(guarded.trace.receipts, [])
            self.assertEqual(guarded.trace.queries, normal.trace.queries)
            self.assertEqual((normal.stale, guarded.stale), (0, 1))

    def test_silent_wake_reads_only_once_and_observes_restock(self):
        case = watch(
            revisions=(BASE, SALE._replace(stock=False), SALE._replace(at=115)),
            packets=((99, 1, 100), (101, 1, 104), (105, 1, 110)),
        )
        self.assertEqual(delivery.play(case, late=True).trace.receipts, [])
        result = delivery.play(case, late=True, opaque=True)
        self.assertEqual(result.trace.queries, [(119, 2)])
        self.assertEqual(result.trace.receipts, [(120, 700, 2)])
        self.assertEqual((result.wakes, result.arrivals, result.finals), (1, 1, 1))

    def test_permission_and_quote_expiry_are_exclusive(self):
        for opaque in (False, True):
            kwargs = {"late": True, "opaque": opaque}
            denied = delivery.play(watch(opt_in=False), **kwargs)
            self.assertEqual(
                (denied.wakes, denied.finals, denied.trace.receipts), (0, 0, [])
            )
            for revoke in (100, 105, 119, 120, 121):
                with self.subTest(opaque=opaque, revoke=revoke):
                    result = delivery.play(watch(revoke=revoke), **kwargs)
                    self.assertTrue(all(at < revoke for at, _ in result.trace.queries))
                    self.assertEqual(result.finals, int(revoke > 119))
                    self.assertEqual(len(result.trace.receipts), int(revoke > 120))
            for end in (120, 121):
                case = watch(revisions=(BASE, SALE._replace(expires=end)))
                self.assertEqual(
                    len(delivery.play(case, **kwargs).trace.receipts), int(end > 120)
                )

    def test_failures_and_checkout_share_four_reads(self):
        case = watch(
            revoke=2000,
            revisions=(BASE, SALE._replace(expires=2000)),
            service_down=(100, 401),
        )
        result = delivery.play(case, late=True)
        self.assertEqual(
            result.trace.queries, [(100, -1), (400, -1), (1300, 1), (1319, 1)]
        )
        self.assertEqual(result.trace.receipts, [(1320, 700, 1)])
        self.assertEqual(result.finals, 1)
        # A fourth failed read leaves no budget for the later hint or another checkout.
        blocked = case._replace(
            service_down=(1319, 1320),
            revisions=(
                BASE,
                BASE._replace(at=99),
                BASE._replace(at=399),
                SALE._replace(at=1299, expires=2000),
                SALE._replace(at=1400, expires=2000),
            ),
            packets=((99, 1, 100), (399, 2, 400), (1299, 3, 1300), (1400, 4, 1401)),
        )
        result = delivery.play(blocked, late=True)
        self.assertEqual(
            result.trace.queries, [(100, 1), (400, 2), (1300, 3), (1319, -1)]
        )
        self.assertEqual(result.trace.receipts, [])


class RefreshTests(unittest.TestCase):
    def test_refresh_recovers_the_new_price_after_a_stall(self):
        case = watch(revisions=(BASE, SALE, SALE._replace(at=134, price=600)))
        for stall, reads, shown in (
            (0, [(100, 1), (119, 1)], (120, 700, 1)),
            (14, [(100, 1), (119, 1), (134, 2)], (135, 650, 2)),
        ):
            run = delivery.play(case, late=True, stall=stall, refresh=True, fresh=True)
            self.assertEqual(run.trace.queries, reads)
            self.assertEqual(run.trace.receipts, [shown])
            self.assertEqual((run.wakes, run.refreshes), (1, int(stall > 0)))
            self.assertEqual(run.finals, len(reads) - 1)

    def test_second_stall_never_triggers_another_refresh(self):
        case = watch(revisions=(BASE, SALE, BASE._replace(at=140)))
        for fresh in (False, True):
            run = delivery.play(
                case, late=True, stall=14, refresh=True, repeat_stall=14, fresh=fresh
            )
            self.assertEqual(run.trace.queries, [(100, 1), (119, 1), (134, 1)])
            self.assertEqual((run.refreshes, run.stale), (1, int(fresh)))
            self.assertEqual(run.trace.receipts, [] if fresh else [(149, 700, 1)])
            score = field.grade(case, field.oracle(case), run.trace)
            self.assertEqual(score.invalid, int(not fresh))

    def test_refresh_cannot_spend_a_fifth_read(self):
        case = watch(
            revoke=2000,
            revisions=(BASE, SALE._replace(expires=2000)),
            service_down=(100, 401),
        )
        for fresh in (False, True):
            run = delivery.play(case, late=True, stall=14, refresh=True, fresh=fresh)
            self.assertEqual(
                run.trace.queries, [(100, -1), (400, -1), (1300, 1), (1319, 1)]
            )
            self.assertEqual((run.refreshes, run.stale), (0, int(fresh)))
            self.assertEqual(run.trace.receipts, [] if fresh else [(1334, 700, 1)])

    def test_revoke_at_refresh_and_expiry_at_rescheduled_display(self):
        for revoke, expiry, reads, shown in (
            (134, 500, 2, 0),
            (135, 500, 3, 0),
            (900, 135, 3, 0),
            (136, 136, 3, 1),
        ):
            with self.subTest(revoke=revoke, expiry=expiry):
                case = watch(
                    revoke=revoke,
                    revisions=(BASE, SALE, SALE._replace(at=130, expires=expiry)),
                )
                run = delivery.play(case, late=True, stall=14, refresh=True, fresh=True)
                self.assertEqual(len(run.trace.queries), reads)
                self.assertEqual(len(run.trace.receipts), shown)

    def check_panels(self, report, count, merchants):
        for panels, seeds in (
            (report["by_stall_percent"], report["seed_counts"]),
            (report["followup"]["by_repeat_percent"], report["followup"]["seeds"]),
        ):
            for panel in panels.values():
                early = panel["arms"]["early"]
                self.assertEqual(early["n"], count * merchants * len(seeds))
                for name, row in panel["arms"].items():
                    self.assertEqual(row["eligible"], early["eligible"])
                    self.assertEqual(row["callbacks"], early["callbacks"])
                    self.assertEqual(row["wakes"], row["arrivals"])
                    self.assertEqual(row["wakes"], row["abandoned"] + row["receipts"])
                    self.assertEqual(row["duplicates"] + row["unauthorized"], 0)
                    self.assertLessEqual(row["refreshes"], panel["stalled"])
                    self.assertEqual(
                        row["requests_and_device_messages"],
                        row["reads"] + row["callbacks"] + row["wakes"] + row["relays"],
                    )
                    if name == "early":
                        continue
                    paired = panel["vs_early"][name]
                    for key, gain, loss in (
                        ("hits", "gained", "lost"),
                        ("timely", "timely_gained", "timely_lost"),
                        ("invalid", "invalid_created", "invalid_prevented"),
                    ):
                        self.assertEqual(
                            row[key] - early[key], paired[gain] - paired[loss]
                        )

    def test_new_delivery_panels(self):
        self.check_panels(delivery.generate((73103,), count=50, merchants=2), 50, 2)

    def test_saved_panels_have_matched_counts_and_disjoint_seeds(self):
        report = json.loads(delivery.REPORT.read_text(encoding="utf-8"))
        self.check_panels(report, field.CASES, 18)
        seeds = (
            delivery.SEEDS
            + delivery.FOLLOWUP_SEEDS
            + delivery.scale.SEEDS
            + delivery.scale.RECOVERY_SEEDS
        )
        self.assertEqual(len(seeds), len(set(seeds)))
