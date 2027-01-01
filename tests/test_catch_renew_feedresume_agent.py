"""Functional tests on isolated subscriptions and synthetic, valid guest quotes."""

import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier

from tools import offerwatch_renew_feedresume as agent

START = 1798690000000
HIGH = 289000
LOW = 279400
CAP = 280000


def quote(row, at=None, *, shop="Lab", first="A", series="Lab1", amount=None):
    at = row["at"] if at is None else at
    amount = row["amount"] if amount is None else amount
    return {
        "article": agent.wire.article(row).decode("ascii"),
        "quote": {
            "at": at,
            "until": at + 60000,
            "series": series,
            "rev": 1,
            "terms": agent.qp.TERMS,
            "quote": {
                "shop": shop,
                "day": datetime.fromtimestamp(at // 1000, UTC).date().isoformat(),
                "skus": [first, "B"],
                "price_minor": [96000, 97000],
                "lines": [[first, 2, amount - 97000], ["B", 1, 97000]],
                "basket_minor": amount,
            },
        },
    }


def history(*amounts, depth=32, start=START):
    feed = agent.wire.History("Demo", depth)
    return [feed.record(start + i, amount) for i, amount in enumerate(amounts)]


def registration(row, cap=CAP):
    return {"channel": "Demo", "cap": cap, **quote(row)}


class AgentTest(unittest.TestCase):
    def setUp(self):
        self.path = (
            Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
            / "local.db"
        )

    def apply(self, op, event, now=START + 100, **kwargs):
        return agent.apply(self.path, op, event, clock=lambda: now, **kwargs)

    def register(self, high, cap=CAP):
        self.assertEqual(
            self.apply("enroll", registration(high, cap)), {"status": "registered"}
        )

    def test_enrollment_and_reentry_with_identical_amount(self):
        _, low, inside, high, again = history(HIGH, LOW, 271720, HIGH, LOW)
        self.register(low)
        for row in (low, inside):
            self.assertEqual(self.apply("check", quote(row)), {"status": "enrolled"})
        self.assertEqual(self.apply("check", quote(high)), {"status": "high"})
        result = self.apply("check", quote(again))
        self.assertEqual(result["ticket"]["entry"], 5)
        self.assertEqual(result["amount"], LOW)
        self.assertEqual(self.apply("seen", result["ticket"]), {"status": "seen"})
        self.assertEqual(self.apply("check", quote(again)), {"status": "settled"})

    def test_renewed_quote_and_earlier_ack(self):
        high, low, lower, stop, again = history(HIGH, LOW, 271720, HIGH, LOW)
        self.register(high, LOW)
        first = self.apply("check", quote(low))["ticket"]
        fresh = self.apply("check", quote(low, START + 2))["ticket"]
        self.assertEqual(first["entry"], fresh["entry"])
        with self.assertRaises(ValueError):
            self.apply("seen", first)
        revised = self.apply("check", quote(lower))
        self.assertEqual(
            (revised["amount"], revised["ticket"]["entry"], revised["ticket"]["rev"]),
            (271720, 2, 3),
        )
        with self.assertRaises(ValueError):
            self.apply("seen", fresh)
        self.assertEqual(self.apply("check", quote(stop))["status"], "high")
        with self.assertRaises(ValueError):
            self.apply("seen", revised["ticket"])
        self.assertEqual(self.apply("check", quote(again))["ticket"]["entry"], 5)

    def test_expiry_is_exclusive_and_needs_fresh_quote(self):
        high, low = history(HIGH, LOW)
        self.register(high)
        first = self.apply("check", quote(low))["ticket"]
        t = first["until"]
        with self.assertRaises(ValueError):
            self.apply("seen", first, t)
        with self.assertRaises(ValueError):
            self.apply("check", quote(low), t)
        fresh = self.apply("check", quote(low, t), t)["ticket"]
        self.assertEqual(fresh["entry"], first["entry"])
        self.assertEqual(
            self.apply("seen", fresh, fresh["until"] - 1)["status"], "seen"
        )

    def test_different_guest_cart_or_store_and_old_samples(self):
        high, low, lower = history(HIGH, LOW, 271720)
        self.register(high)
        for event in (
            quote(low, shop="Branch"),
            quote(low, series="Different"),
            quote(low, first="C"),
            quote(low, amount=271720),
        ):
            agent.qp.inspect(event["quote"])
            with self.assertRaises(ValueError):
                self.apply("check", event)
        fresh = self.apply("check", quote(lower, START + 50))["ticket"]
        for event in (quote(lower), quote(low, START + 60)):
            with self.assertRaises(ValueError):
                self.apply("check", event)
        self.assertEqual(self.apply("seen", fresh)["status"], "seen")

    def test_peak_limit_and_later_recovery(self):
        high, *_, low, stop, again = history(HIGH, *range(LOW, LOW - 34, -1), HIGH, LOW)
        self.register(high)
        self.assertEqual(len(low["peaks"]), 32)
        self.assertEqual(self.apply("check", quote(low)), {"status": "unproven"})
        self.assertEqual(
            self.apply("check", quote(again))["ticket"]["entry"], stop["rev"] + 1
        )
        for depth in (0, 1, 32, 64):
            seq = history(HIGH, *range(LOW, LOW - 65, -1), depth=depth)
            for i, row in enumerate(seq[1:], 1):
                self.assertEqual(agent.episode(row, CAP), 2 if i <= depth else None)

    def race(self, operations):
        barrier = Barrier(len(operations), timeout=5)

        def worker(job):
            barrier.wait()
            try:
                return self.apply(*job)
            except ValueError:
                return {"status": "hold"}

        with ThreadPoolExecutor(max_workers=len(operations)) as pool:
            return list(pool.map(worker, operations))

    def test_concurrent_checks_share_ticket_one_ack_wins(self):
        high, low = history(HIGH, LOW)
        self.register(high)
        results = self.race([("check", quote(low))] * 6)
        self.assertEqual(results, [results[0]] * 6)
        ticket = results[0]["ticket"]
        attempts = self.race([("seen", ticket)] * 6 + [("check", quote(low))])
        self.assertCountEqual(
            [v["status"] for v in attempts[:-1]], ["seen"] + ["hold"] * 5
        )
        self.assertIn(attempts[-1]["status"], ("settled", "pending"))
        self.assertEqual(self.apply("check", quote(low)), {"status": "settled"})

    def test_concurrent_return_and_retirement(self):
        high, low, _, again = history(HIGH, LOW, HIGH, LOW)
        self.register(high)
        first = self.apply("check", quote(low))["ticket"]
        result, old = self.race([("check", quote(again)), ("seen", first)])
        self.assertIn(old["status"], ("seen", "hold"))
        self.assertEqual(result["ticket"]["entry"], 4)
        ticket = result["ticket"]
        retired, *_ = self.race(
            [("retire", {}), ("seen", ticket), ("check", quote(again))]
        )
        self.assertEqual(retired, {"status": "retired"})
        for op, event in (("check", quote(again)), ("seen", ticket)):
            with self.assertRaises(ValueError):
                self.apply(op, event)

    def test_commit_boundaries_survive_reopen(self):
        high, low = history(HIGH, LOW)
        self.register(high)
        ticket = self.apply("check", quote(low))["ticket"]
        for cut, expected in (("staged", "pending"), ("saved", "settled")):

            def stop(stage, cut=cut):
                if stage == cut:
                    raise InterruptedError

            with self.assertRaises(InterruptedError):
                self.apply("seen", ticket, mark=stop)
            self.assertEqual(self.apply("check", quote(low))["status"], expected)

    def test_cli_subscription_across_processes(self):
        def run(op, event, code=0):
            proc = subprocess.run(
                [sys.executable, "-B", "-S", "-m", agent.__name__, op, str(self.path)],
                input=json.dumps(event).encode(),
                capture_output=True,
                timeout=10,
                cwd=Path(__file__).resolve().parents[1],
                check=False,
            )
            self.assertEqual(proc.returncode, code, proc.stderr)
            if code:
                self.assertEqual((proc.stdout, proc.stderr), (b"", b"hold\n"))
            else:
                self.assertEqual(proc.stderr, b"")
                return json.loads(proc.stdout)

        high, low = history(HIGH, LOW, start=agent.stamp() - 1000)
        run("enroll", registration(high))
        t = run("check", quote(low))["ticket"]
        self.assertEqual(run("check", quote(low))["ticket"], t)
        self.assertEqual(run("seen", t), {"status": "seen"})
        self.assertEqual(run("retire", {}), {"status": "retired"})
        run("check", quote(low), 2)

    def test_expired_enrollment_recover_on_unused_path(self):
        feed = agent.wire.History("Demo")
        high = feed.record(START, HIGH)
        now = START + 60000
        with self.assertRaises(ValueError):
            self.apply("enroll", registration(high), now)
        self.path = self.path.with_name("fresh.db")
        terms = {"channel": "Demo", "cap": CAP, **quote(high, now)}
        low = feed.record(now + 1, LOW)
        self.assertEqual(self.apply("enroll", terms, now)["status"], "registered")
        self.assertEqual(
            self.apply("check", quote(low, now + 1), now + 1)["status"], "pending"
        )
