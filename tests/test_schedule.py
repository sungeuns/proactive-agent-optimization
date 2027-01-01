"""Local scheduling with a real durable Agent and synthetic offers."""

import multiprocessing
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from pao.core import LIMIT, Agent, Grant, Merchant
from pao.demo import offer
from pao.schedule import Claim, Schedule, plan

KR = "KRW-KR-all-in"
US = "USD-US-all-in"


def compete(path, barrier, results):
    scheduler = Schedule(Agent(path, lambda: 120))
    barrier.wait(timeout=10)
    results.put(scheduler.claim())


class PlanTests(unittest.TestCase):
    def test_strict_clock_interval(self):
        self.assertEqual(plan(1, 2, 0, 2), 1)
        self.assertEqual(plan(10, 20, 9, 30, offset=9), 19)
        self.assertEqual(plan(LIMIT - 1, LIMIT, 0, LIMIT), LIMIT - 1)
        self.assertIsNone(plan(10, 20, 10, 30, offset=1))
        self.assertIsNone(plan(10, 20, 9, 30, offset=10))
        self.assertIsNone(plan(10, 20, 9, 19, offset=9))
        for i in range(5):
            for invalid in (True, False, None, 0.0, "10", -1, LIMIT + 1):
                inputs = [10, 20, 9, 20, 0]
                inputs[i] = invalid
                self.assertIsNone(plan(*inputs[:4], offset=inputs[4]))


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "agent.sqlite"
        self.now = 100
        self.restart()

    def restart(self):
        self.agent = Agent(self.path, lambda: self.now)
        self.scheduler = Schedule(self.agent)

    def watch(self, *, expires=200, active=True):
        baseline = offer(1, until=300)
        sid = self.agent.propose(
            baseline,
            "local",
            approved=True,
            kind="price",
            ceiling=700000,
            expires=expires,
        )
        if active:
            self.agent.decide(sid, baseline, 1, "setup", activate=True)
        return sid

    def arm(self, *, expires=200, offset=0):
        sid = self.watch(expires=expires)
        self.scheduler.approve(sid, approved=True, market=KR, offset=offset)
        return sid

    def suggest(self, sid, revision=1, start=120, end=150, *, sku="Q", market=KR):
        return self.scheduler.suggest(
            sid, revision=revision, start=start, end=end, sku=sku, market=market
        )

    def test_only_an_explicit_individual_approval_binds_a_scope(self):
        sid = self.watch()
        grouped, _ = self.agent.propose_group(
            offer(1, until=300), "local", 200, [Grant(700000, True)]
        )
        self.agent.decide(grouped, offer(1, until=300), 1, "setup", activate=True)
        for target, approved, market in (
            (sid, 1, KR),
            (sid, False, KR),
            (sid, True, US),
            (grouped, True, KR),
            (self.watch(active=False), True, KR),
            ("missing", True, KR),
        ):
            with self.assertRaises(ValueError):
                self.scheduler.approve(target, approved=approved, market=market)
            self.assertEqual(self.suggest(target), "ignored")
        self.scheduler.approve(sid, approved=True, market=KR)
        self.assertEqual(self.suggest(sid, 10, sku="S"), "ignored")
        self.assertEqual(self.suggest(sid, 10, market=US), "ignored")
        self.assertIsNone(self.scheduler.next_due())
        self.assertEqual(self.suggest(sid), "scheduled")

    def test_revisions_replace_quarantine_and_cancel_durably(self):
        sid = self.arm(offset=2)
        self.assertEqual(self.suggest(sid), "scheduled")
        self.assertEqual(self.suggest(sid, 2, 130), "scheduled")
        self.assertEqual(self.suggest(sid), "ignored")
        self.assertEqual(self.suggest(sid, 2, 130), "unchanged")
        self.assertEqual(self.scheduler.next_due(), 132)
        self.assertEqual(self.suggest(sid, 2, 130, 151), "quarantined")
        self.restart()
        self.assertEqual(self.suggest(sid, 2, 130), "quarantined")
        self.assertIsNone(self.scheduler.next_due())
        self.assertEqual(self.suggest(sid, 3), "scheduled")
        self.assertEqual(self.suggest(sid, 4, None, None), "cancelled")
        self.restart()
        self.assertEqual(self.suggest(sid, 3), "ignored")
        self.assertIsNone(self.scheduler.next_due())
        self.assertEqual(self.suggest(sid, 5), "scheduled")
        self.assertEqual(self.suggest(sid, 6, False, 150), "quarantined")
        self.assertIsNone(self.scheduler.next_due())
        self.assertEqual(self.suggest(sid, 7), "scheduled")
        self.assertEqual(self.suggest(sid, 8, 198, 230), "outside")
        self.assertIsNone(self.scheduler.next_due())

    def test_restart_late_claim_and_unfavorable_fresh_price(self):
        shop = Merchant(self.path.with_name("shop.sqlite"), lambda: self.now)
        shop.change(offer(1, until=300))
        sid = self.arm(offset=1)
        self.suggest(sid, revision=77)
        self.now = 120
        self.assertIsNone(self.scheduler.claim())
        self.restart()
        self.now = 149
        shop.change(offer(2, 710000, until=190))
        self.assertEqual(self.scheduler.next_due(), 121)
        ticket = self.scheduler.claim()
        self.assertEqual(ticket, Claim(sid, "Q", KR, 1, 121, 150))
        result = self.agent.decide(
            ticket.sid, shop.read(ticket.sku), ticket.minimum, "local:schedule"
        )
        self.assertEqual(result, "ineligible")
        self.assertEqual(self.agent.receipts(), [])
        self.restart()
        self.assertEqual(self.suggest(sid, 78, 160, 190), "ignored")
        with self.assertRaises(ValueError):
            self.scheduler.approve(sid, approved=True, market=KR)
        self.now = 165
        self.assertIsNone(self.scheduler.claim())

    def test_revocation_completion_and_exclusive_ends(self):
        revoked, withdrawn, completed, ended, expired = [
            self.arm() for _ in range(4)
        ] + [self.arm(expires=130)]
        for sid in (revoked, withdrawn, completed, expired):
            self.suggest(sid)
        self.suggest(ended, end=130)
        self.agent.revoke(revoked)
        self.scheduler.withdraw(withdrawn)
        self.assertEqual(
            self.agent.decide(completed, offer(2, 690000, until=200), 1, "early"),
            "recorded",
        )
        self.now = 130
        self.restart()
        self.assertIsNone(self.scheduler.next_due())
        self.assertIsNone(self.scheduler.claim())
        self.assertEqual(self.suggest(withdrawn, 2, 140), "ignored")
        self.assertEqual(self.suggest(revoked, 2, 140), "ignored")

    def test_clock_crosses_expiry_inside_claim(self):
        sid = self.arm()
        self.suggest(sid)
        self.agent.clock = Mock(side_effect=[149, 150])
        self.assertIsNone(self.scheduler.claim())

    def test_claim_binds_latest_timer_and_grant_end_atomically(self):
        sid = self.arm(expires=140)
        self.suggest(sid)
        self.assertEqual(self.scheduler.next_due(), 120)
        self.suggest(sid, 2, 130, 170)
        self.now = 135
        ticket = self.scheduler.claim()
        self.assertEqual((ticket.due, ticket.deadline), (130, 140))

    def test_recovery_permission_is_independent_in_both_directions(self):
        first = self.watch()
        self.agent.approve_recovery(first, approved=True)
        self.assertEqual(self.suggest(first), "ignored")
        second = self.arm()
        self.suggest(second)
        self.agent.approve_recovery(second, approved=True)
        self.agent.cancel_recovery(second)
        claimed, _ = self.agent.claim_recovery(10)
        self.assertEqual([r["id"] for r in claimed], [first])
        self.now = 120
        self.assertEqual(self.scheduler.claim().sid, second)
        self.agent.revoke(second)
        self.assertEqual(
            self.agent.decide(second, offer(2, 690000, until=190), 1, "local:schedule"),
            "inactive",
        )
        self.assertEqual(self.agent.receipts(), [])

    def test_positive_read_and_separate_recovery_budget(self):
        sid = self.arm()
        self.agent.approve_recovery(sid, approved=True)
        self.suggest(sid, revision=50)
        self.now = 120
        ticket = self.scheduler.claim()
        self.assertEqual(ticket.minimum, 1)
        other, _ = self.agent.claim_recovery(10)
        self.assertEqual([r["id"] for r in other], [sid])
        self.assertEqual(
            self.agent.decide(
                sid, offer(2, 700000, until=170), ticket.minimum, "local:schedule"
            ),
            "recorded",
        )
        self.assertEqual([r["total"] for r in self.agent.receipts()], [700000])

    def test_independent_processes_cannot_double_claim(self):
        sid = self.arm()
        self.suggest(sid)
        ctx = multiprocessing.get_context("spawn")
        gate, results = ctx.Barrier(3), ctx.Queue()
        self.addCleanup(results.close)
        workers = [
            ctx.Process(target=compete, args=(self.path, gate, results))
            for _ in range(3)
        ]
        for worker in workers:
            worker.start()
        try:
            claims = [results.get(timeout=15) for _ in workers]
        finally:
            for worker in workers:
                worker.join(timeout=2)
                if worker.is_alive():
                    worker.terminate()
                    worker.join()
        self.assertEqual([w.exitcode for w in workers], [0, 0, 0])
        self.assertCountEqual(claims, [Claim(sid, "Q", KR, 1, 120, 150), None, None])
        self.restart()
        self.now = 125
        self.assertIsNone(self.scheduler.next_due())
        self.assertIsNone(self.scheduler.claim())
