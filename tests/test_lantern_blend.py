"""Compare the two-plus-one reader with full enumeration and exercise one-shot I/O."""

import sqlite3
import sys
import unittest
from contextlib import closing
from dataclasses import replace
from itertools import permutations, product
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.lantern import blend as demo
from examples.lantern.board import NOW, PAGE, SALE, snapshot
from tools import lantern_blend as agent
from tools.lantern_cart import INVALID


def all_pairs(plan, offer, cap):
    """Evaluate every distinct ordered pair, even after seeing a match."""
    prices = {i: price for i, _, price, active in offer["items"] if active}
    pairs = []
    for i, j in permutations(range(len(plan.watches)), 2):
        a, b = plan.watches[i].item, plan.watches[j].item
        if a in prices and b in prices and offer["scope"] == "pool":
            charge = 2 * prices[a] + prices[b] - offer["discount"] * (2 if cap else 3)
            pairs.append(((i, j), charge))
    return pairs


class Enumeration(unittest.TestCase):
    def test_9900_pairs_and_only_the_last_is_affordable(self):
        ids = tuple(range(51, 151))
        plan = demo.grant("html", "first", order=ids[::-1]).plan
        offer = demo.terms("html", 0, ids=ids)
        pairs = all_pairs(plan, offer, 0)
        self.assertEqual(len(pairs), 9900)
        self.assertEqual(
            [row for row in pairs if row[1] <= 297700], [((99, 98), 297700)]
        )
        self.assertEqual(agent.best(plan, offer, 0), (99, 98))
        self.assertIsNone(agent.best(plan, offer, 2))
        self.assertEqual(
            agent.lines(plan, (99, 98)), ((51, "TEA-51", 2), (52, "TEA-52", 1))
        )

    def test_shuffled_orders_ties_subsets_boundaries_and_both_caps(self):
        rng = Random(147)
        for size, cap, shape in product(
            (2, 3, 5, 20, 100), (0, 2), ("ties", "sparse", "dense", "one", "same")
        ):
            ids = tuple(range(51, 51 + size))
            ordered = rng.sample(ids, size)
            members = ids
            if shape == "sparse":
                members = ids[::2]
            if shape == "one":
                members = ids[-1:]
            source = demo.terms(
                "html",
                cap,
                ids=ids,
                members=members,
                scope="same" if shape == "same" else "pool",
            )
            for row in source["items"]:
                row[2] = 110000 if shape == "ties" else rng.randrange(70000, 135000)
            initial = demo.grant("html", "first", order=ordered).plan
            pairs = all_pairs(initial, source, cap)
            cuts = {1, 500000}
            if pairs:
                for cost in (
                    min(v for _, v in pairs),
                    pairs[0][1],
                    pairs[len(pairs) // 2][1],
                ):
                    cuts.update((cost - 1, cost, cost + 1))
            for budget in cuts:
                with self.subTest(n=size, cap=cap, shape=shape, ceiling=budget):
                    plan = demo.grant(
                        "html", "first", order=ordered, ceiling=budget
                    ).plan
                    expected = next(
                        (rank for rank, charge in pairs if charge <= budget), None
                    )
                    self.assertEqual(agent.best(plan, source, cap), expected)

    def test_known_best_pair_beats_the_cheapest_partner_and_excludes_unapproved(self):
        grant = demo.grant("json", "first", order=(66, 54, 63, 52), ceiling=303300)
        offer = demo.terms("json", 0)
        self.assertEqual(agent.best(grant.plan, offer, 0), (0, 1))
        self.assertEqual(
            agent.lines(grant.plan, (0, 1)), ((54, "TEA-54", 1), (66, "TEA-66", 2))
        )
        offer = demo.terms("json", 0, members=(51, 52, 70))
        self.assertIsNone(agent.best(grant.plan, offer, 0))

    def test_partial_terms_cannot_certify_a_cap_change(self):
        for event, possible, certain in (
            ("first", (19, 18), None),
            ("better", (0, 6), (19, 18)),
        ):
            grant = demo.grant("scope", event)
            self.assertEqual(
                agent.bounds(grant, demo.terms("scope", 2)), (possible, certain)
            )
            for cap, expected in ((0, possible), (2, certain)):
                full = demo.grant("html", event)
                self.assertEqual(
                    agent.bounds(full, demo.terms("html", cap)), (expected, expected)
                )


class Trial:
    def __init__(self, test, mode="html", event="first", **kw):
        self.db = Path(test.enterContext(TemporaryDirectory())) / "grant.db"
        self.grant = demo.grant(mode, event, **kw)
        self.now = NOW
        self.allow = True
        self.guests = []
        self.reads = 0
        self.on_read = lambda: None
        self.on_guest = lambda: None
        self.quote = demo.quote
        self.show(2)

    def show(self, limit, **kw):
        self.limit = limit
        self.offer = demo.terms(self.grant.mode, limit, **kw)

    def fetch(self, path):
        assert path == PAGE.path()
        self.reads += 1
        answer = demo.page(self.grant.mode, self.offer)
        self.on_read()
        return answer

    def guest(self, lines, code):
        assert not self.guests and code == SALE.code.lower()
        self.guests.append(lines)
        cap = self.limit
        self.on_guest()
        return self.quote(lines, code, cap)

    def config(self):
        def consent(grant):
            assert grant == self.grant
            return self.allow

        return {"clock": lambda: self.now, "permitted": consent, "fetch": self.fetch}

    def register(self):
        with closing(sqlite3.connect(self.db)) as db:
            agent.enroll(db, self.grant, **self.config())
        self.now += 1000
        self.show(0)
        return self

    def wake(self, grant=None):
        with closing(sqlite3.connect(self.db, timeout=0)) as db:
            return agent.wake(
                db, grant or self.grant, read_cart=self.guest, **self.config()
            )

    def record(self):
        with closing(sqlite3.connect(self.db)) as db:
            [row] = db.execute("SELECT baseline, used, state FROM ranked")
            return row


class PrivateGrant(unittest.TestCase):
    def terminal(self, t, state, used=1):
        self.assertEqual(t.record(), (None, used, state))
        prior = t.reads, len(t.guests)
        self.assertEqual(t.wake(), (state, None))
        self.assertEqual(prior, (t.reads, len(t.guests)))

    def test_same_coupon_members_cap_mixing_and_combined_changes(self):
        # Each fixture first becomes affordable at exactly the owner's ceiling.
        cases = (
            ((51,), 0, "pool", (51, 52), 0, 297700),
            ((51,), 2, "pool", (51, 52), 2, 302700),
            (demo.IDS, 2, "pool", demo.IDS, 0, 297700),
            ((51,), 2, "pool", (51, 52), 0, 297700),
            (demo.IDS, 0, "same", demo.IDS, 0, 297700),
        )
        for mode, (old, cap, scope, new, current, total) in product(
            ("html", "json"), cases
        ):
            with self.subTest(mode=mode, old=old, cap=cap, new=new, current=current):
                t = Trial(self, mode, ceiling=total)
                t.show(cap, members=old, scope=scope)
                t.register()
                t.show(current, members=new)
                self.assertEqual(
                    t.wake(),
                    (
                        "ready",
                        {
                            "sku": "TEA-51×2 + TEA-52×1",
                            "coupon": SALE.code,
                            "krw": total,
                            "without": 312700,
                            "until": demo.END * 1000,
                        },
                    ),
                )
                self.assertEqual(t.guests, [((51, "TEA-51", 2), (52, "TEA-52", 1))])
                self.assertEqual(t.reads, 3)
                self.terminal(t, "spent")

    def test_higher_rank_at_equal_cost_or_after_membership_change(self):
        for members, cap, final, expected, amount in (
            (demo.IDS, 2, demo.IDS, "TEA-64×1 + TEA-70×2", 302700),
            ((51, 52), 0, demo.IDS, "TEA-64×1 + TEA-70×2", 302700),
            ((51, 52), 2, (51, 52, 70), "TEA-52×1 + TEA-70×2", 301500),
        ):
            t = Trial(self, event="better")
            t.show(cap, members=members)
            t.register()
            t.show(0, members=final)
            state, item = t.wake()
            self.assertEqual(
                (state, item["sku"], item["krw"]), ("ready", expected, amount)
            )
            self.terminal(t, "spent")

    def test_non_events_do_not_claim_a_guest(self):
        for event, initial, old_cap, final, new_cap, budget in (
            ("better", (51,), 2, demo.IDS, 0, 302700),
            ("first", demo.IDS, 2, demo.IDS, 0, 302700),
            ("better", demo.IDS, 0, (51, 52), 2, 302700),
            ("first", demo.IDS, 2, demo.IDS, 0, 297699),
            ("first", (51,), 2, (52,), 0, 302700),
        ):
            t = Trial(self, event=event, ceiling=budget, wakes=1)
            t.show(old_cap, members=initial)
            t.register()
            t.show(new_cap, members=final)
            self.assertEqual(t.wake(), ("unchanged", None))
            self.assertFalse(t.guests)
            self.terminal(t, "closed")

    def test_scope_optimism_in_a_new_list_never_authorizes_overspending(self):
        t = Trial(self, mode="scope")
        t.show(2, members=(51,))
        t.register()
        t.show(2)
        self.assertEqual(t.wake(), ("over_budget", None))
        self.assertEqual((t.reads, len(t.guests)), (2, 1))
        self.terminal(t, "closed")

    def test_pinned_terms_and_invalid_registration(self):
        for mode in ("html", "json"):
            t = Trial(self, mode, wakes=8)
            t.show(2, ids=demo.IDS[:-1])
            with self.assertRaises(INVALID):
                t.register()
            t.show(2)
            t.register()
            baseline = t.record()[0]
            for n, field, value in (
                (1, "code", "NEXT1234"),
                (2, "end", demo.END + 1),
                (3, "discount", 4999),
            ):
                t.show(0)
                t.offer[field] = value
                self.assertEqual(t.wake(), ("unverified", None))
                self.assertEqual(t.record(), (baseline, n, "active"))
            t.show(0)
            t.offer["items"][-1][2] += 1
            self.assertEqual(t.wake(), ("unverified", None))
            t.show(0)
            t.offer["items"][0][1] = "TEA-150"
            self.assertEqual(t.wake(), ("unverified", None))
            original = t.fetch
            t.fetch = Mock(return_value=snapshot("<p>공개 쿠폰 확인 보류</p>\n"))
            self.assertEqual(t.wake(), ("unverified", None))
            t.fetch = Mock(side_effect=TimeoutError)
            self.assertEqual(t.wake(), ("unverified", None))
            self.assertEqual(t.record(), (baseline, 7, "active"))
            self.assertFalse(t.guests)
            t.fetch = original
            t.show(0)
            self.assertEqual(t.wake()[0], "ready")
            self.terminal(t, "spent", 8)

    def test_wrong_price_in_both_cart_snapshots_or_untrusted_guest_is_terminal(self):
        for fault in ("price", "merchant", "reused", "refused", "timeout"):
            t = Trial(self).register()

            def wrong(*args, fault=fault):
                if fault == "timeout":
                    raise TimeoutError
                merchant, fresh, before, after = demo.quote(
                    *args, shift=-1 if fault == "price" else 0
                )
                if fault == "merchant":
                    merchant = "other"
                if fault == "reused":
                    fresh = False
                if fault == "refused":
                    after = None
                return merchant, fresh, before, after

            t.quote = wrong
            self.assertEqual(t.wake(), ("unverified", None))
            self.assertEqual(len(t.guests), 1)
            self.terminal(t, "closed")

    def test_final_read_must_agree_even_for_unselected_member(self):
        for limit, members in ((2, demo.IDS), (0, (51,)), (0, demo.IDS[:-1])):
            t = Trial(self).register()
            t.on_guest = lambda t=t, cap=limit, m=members: t.show(cap, members=m)
            self.assertEqual(t.wake(), ("changed", None))
            self.assertEqual((t.reads, len(t.guests)), (3, 1))
            self.terminal(t, "closed")

    def test_revoke_before_read_after_read_in_guest_and_after_final_read(self):
        for stage, reads, guests in (
            ("before", 1, 0),
            ("first", 2, 0),
            ("cart", 2, 1),
            ("last", 3, 1),
        ):
            t = Trial(self).register()

            def revoke(t=t):
                t.allow = False

            if stage == "before":
                revoke()
            elif stage == "first":
                t.on_read = revoke
            elif stage == "cart":
                t.on_guest = revoke
            else:
                t.on_guest = lambda t=t, cb=revoke: setattr(t, "on_read", cb)
            self.assertEqual(t.wake(), ("revoked", None))
            t.allow = True
            self.assertEqual((t.reads, len(t.guests)), (reads, guests))
            self.terminal(t, "revoked")

    def test_reentry_and_crash_cannot_reclaim_reserved_work(self):
        for stage, state in (
            ("read", "busy"),
            ("guest", "quoting"),
            ("last", "quoting"),
        ):
            t = Trial(self).register()

            def interrupt(t=t, s=state):
                self.terminal(t, s)
                raise RuntimeError("simulated interruption")

            if stage == "read":
                t.on_read = interrupt
            elif stage == "guest":
                t.on_guest = interrupt
            else:
                t.on_guest = lambda t=t, cb=interrupt: setattr(t, "on_read", cb)
            with self.assertRaisesRegex(RuntimeError, "simulated interruption"):
                t.wake()
            self.terminal(t, state)
            self.assertEqual(len(t.guests), int(stage != "read"))

    def test_expiry_rollback_and_final_deadline(self):
        end = demo.END * 1000
        for now, elapsed, ready, attempts in (
            (NOW - 1, 0, False, 0),
            (NOW, -1, False, 1),
            (NOW, 5000, True, 1),
            (NOW, 5001, False, 1),
            (end - 599, 0, False, 0),
            (end - 600, 0, True, 1),
            (end - 600, 1, False, 1),
        ):
            t = Trial(self, wakes=1).register()
            t.now = now
            t.on_guest = lambda t=t, d=elapsed: setattr(t, "now", t.now + d)
            self.assertEqual(t.wake()[0], "ready" if ready else "unverified")
            self.assertEqual(len(t.guests), attempts)
            self.terminal(t, "spent" if ready else "closed")
        t = Trial(self).register()

        def run_late():
            t.now = end - 599

        t.on_guest = lambda: setattr(t, "on_read", run_late)
        self.assertEqual(t.wake(), ("unverified", None))
        self.assertEqual(t.reads, 3)
        self.terminal(t, "closed")

    def test_duplicate_enrollment_binding_and_budget_tamper(self):
        t = Trial(self).register()
        baseline = t.record()
        with self.assertRaises(sqlite3.OperationalError):
            t.register()
        g = t.grant
        p = g.plan
        for changed in (
            replace(g, wakes=8),
            replace(g, event="better"),
            replace(g, mode="scope"),
            replace(g, plan=replace(p, watches=p.watches[::-1])),
            replace(
                g,
                plan=replace(
                    p,
                    watches=tuple(replace(w, ceiling=w.ceiling + 1) for w in p.watches),
                ),
            ),
            replace(g, plan=replace(p, page=replace(PAGE, page=43))),
        ):
            with self.assertRaises(INVALID):
                t.wake(changed)
        self.assertEqual(t.record(), baseline)
        with closing(sqlite3.connect(t.db)) as db:
            db.execute("BEGIN IMMEDIATE")
            with self.assertRaises(sqlite3.OperationalError):
                t.wake()
            db.execute("UPDATE ranked SET used=1")
            db.commit()
        with self.assertRaises(INVALID):
            t.wake()
        self.assertEqual((t.reads, t.guests), (1, []))

    def test_invalid_modes_limits_and_consent_before_enrollment(self):
        t = Trial(self)
        original = t.grant
        p = original.plan
        for bad in (
            replace(original, mode="brief"),
            replace(original, mode="json"),
            replace(original, event="targets"),
            replace(original, wakes=0),
            replace(original, wakes=True),
            replace(original, wakes=9),
            replace(original, plan=replace(p, carts=2)),
            replace(original, plan=replace(p, watches=p.watches[:1])),
            replace(
                original,
                plan=replace(
                    p, watches=(replace(p.watches[0], ceiling=1), *p.watches[1:])
                ),
            ),
            demo.grant("html", "first", order=tuple(range(51, 152))),
        ):
            t.grant = bad
            with self.assertRaises(INVALID):
                t.register()
        t.grant = original
        for bad in (False, None, 1, "yes"):
            t.allow = bad
            with self.assertRaises(INVALID):
                t.register()
        self.assertEqual(t.reads, 0)

    def test_offline_demo_reopens_without_duplicate_handoff(self):
        for mode, event in product(("scope", "html", "json"), ("first", "better")):
            result, reads, guests = demo.exercise(mode, event)
            self.assertEqual((reads, guests), (2, 0) if mode == "scope" else (3, 1))
            if result:
                self.assertEqual(result["krw"], demo.BUDGETS[event])


if __name__ == "__main__":
    unittest.main()
