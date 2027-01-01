"""Offline checks of bounded coupon returns and one irrevocable guest quote."""

import sqlite3
import sys
import unittest
from contextlib import closing
from dataclasses import replace
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.lantern import duet as shop
from examples.lantern import turn as demo
from examples.lantern.board import NOW, PAGE, SALE, snapshot
from tools import lantern_duet as duet
from tools import lantern_turn as agent
from tools.lantern_cart import INVALID

MODES = ("html", "json")
EVENTS = ("first", "better", "targets")
RULES = (("same", 2), ("same", 0), ("pool", 2), ("pool", 0))
# Best affordable ranking index for each RULES entry, independent of estimates().
CASES = (
    (demo.MIX, (None, None, 0, 0)),
    (demo.THREE, (None, 0, None, 0)),
    (demo.PREFER, (1, 1, 1, 0)),
    ((duet.Basket((1, 1), 198400), duet.Basket((0, 2), 198400)), (1, 1, 0, 0)),
)


def notice(mode, **overrides):
    audit = shop.audit("pool", 2, True) | overrides
    return snapshot(duet.render(duet.terms(audit, mode), mode, public=True))


class Trial:
    """Reopen the same private grant file for each callback and simulated restart."""

    def __init__(self, test, mode="html", event="first", choices=demo.MIX, wakes=3):
        self.db = Path(test.enterContext(TemporaryDirectory())) / "turn.db"
        self.mode = mode
        self.grant = agent.Grant(shop.request(mode, choices), event, wakes)
        self.now = NOW
        self.allow = True
        self.reads = []
        self.guests = []
        self.on_read = lambda: None
        self.on_cart = lambda: None
        self.quote = shop.quote
        self.show("same", 2)

    def show(self, scope="pool", limit=2, expanded=True):
        self.rule = scope, limit
        self.public = shop.page(self.mode, scope, limit, expanded)

    def fetch(self, path):
        assert path == PAGE.path()
        self.reads.append(path)
        self.on_read()
        return self.public

    def guest(self, lines, code):
        assert code == SALE.code.lower() and not self.guests
        self.guests.append(lines)
        rule = self.rule
        self.on_cart()
        return self.quote(lines, code, *rule)

    def config(self):
        def permitted(grant):
            assert grant == self.grant
            return self.allow

        return {"clock": lambda: self.now, "permitted": permitted, "fetch": self.fetch}

    def register(self):
        with closing(sqlite3.connect(self.db)) as db:
            agent.enroll(db, self.grant, **self.config())
        self.now += 1000
        self.show()
        return self

    def wake(self, grant=None):
        with closing(sqlite3.connect(self.db, timeout=0)) as db:
            return agent.wake(
                db, grant or self.grant, read_cart=self.guest, **self.config()
            )

    def record(self):
        with closing(sqlite3.connect(self.db, timeout=0)) as db:
            [row] = db.execute("SELECT baseline,used,state FROM ranked")
            return row


class Returns(unittest.TestCase):
    def terminal(self, trial, state, count):
        self.assertEqual(trial.record(), (None, count, state))
        calls = len(trial.reads), len(trial.guests)
        self.assertEqual(trial.wake(), (state, None))
        self.assertEqual(calls, (len(trial.reads), len(trial.guests)))

    def test_all_rule_pairs_rankings_and_permissions(self):
        for mode, event, (choices, ranks), a, b in product(
            MODES, EVENTS, CASES, range(4), range(4)
        ):
            with self.subTest(mode=mode, event=event, choices=choices, old=a, new=b):
                t = Trial(self, mode, event, choices, wakes=1)
                t.show(*RULES[a])
                t.register()
                t.show(*RULES[b])
                old, new = ranks[a], ranks[b]
                eligible = new is not None and (
                    (event == "first" and old is None)
                    or (event == "better" and old is not None and new < old)
                )
                if not eligible:
                    self.assertEqual(t.wake(), ("unchanged", None))
                    self.assertEqual((len(t.reads), t.guests), (2, []))
                    self.terminal(t, "closed", 1)
                    continue
                lines = choices[new].lines(t.grant.request.plan)
                two = sum(choices[new].counts) == 2
                result = {
                    "sku": " + ".join(f"{sku}×{n}" for _, sku, n in lines),
                    "coupon": SALE.code,
                    "without": 208400 if two else 312600,
                    "krw": 198400 if two else 297600,
                    "until": shop.END * 1000,
                }
                self.assertEqual(t.wake(), ("ready", result))
                self.assertEqual((len(t.reads), t.guests), (3, [lines]))
                self.terminal(t, "spent", 1)

    def test_ten_predeclared_transitions_with_one_quiet_return(self):
        # The current top choice is listed first. Row indices refer to RULES above.
        cases = (
            (0, 2, (("AB", 200000),), 198400),
            (0, 2, (("ABB", 303000),), 302600),
            (2, 3, (("AAA", 300000),), 297600),
            (0, 1, (("BBBB", 396800),), 396800),
            (0, 3, (("AAB", 300000),), 297600),
            (0, 3, (("ABBB", 396800),), 396800),
            (1, 3, (("AB", 200000), ("AA", 200000)), 198400),
            (0, 2, (("ABB", 303000), ("BBB", 303000)), 302600),
            (0, 1, (("AAA", 300000), ("BBB", 303000)), 297600),
            (2, 3, (("ABBB", 396800), ("AAAA", 406800)), 396800),
        )
        for mode, (old, new, table, total) in product(MODES, cases):
            with self.subTest(mode=mode, choices=table):
                choices = tuple(
                    duet.Basket((s.count("A"), s.count("B")), ceiling)
                    for s, ceiling in table
                )
                event = "first" if len(choices) == 1 else "better"
                t = Trial(self, mode, event, choices, wakes=2)
                request = t.grant.request
                watches = tuple(replace(w, ceiling=406800) for w in shop.OPTIONS)
                plan = replace(request.plan, watches=watches)
                t.grant = replace(t.grant, request=replace(request, plan=plan))
                t.show(*RULES[old])
                t.register()
                t.show(*RULES[old])
                hold = table == (("ABBB", 396800),)
                if hold:
                    t.public = snapshot("<p>공개 쿠폰 확인 보류</p>\n")
                self.assertEqual(
                    t.wake(), ("unverified" if hold else "unchanged", None)
                )
                self.assertFalse(t.guests)
                t.show(*RULES[new])
                status, item = t.wake()
                self.assertEqual(status, "ready")
                self.assertEqual(item["krw"], total)
                self.assertEqual(item["without"], len(table[0][0]) * 104200)
                self.assertEqual(t.guests, [choices[0].lines(plan)])
                self.terminal(t, "spent", 2)

    def test_new_membership_only_for_explicit_control(self):
        for mode, event in product(MODES, EVENTS):
            t = Trial(self, mode, event, wakes=1)
            t.show("pool", 2, False)
            t.register()
            if event == "targets":
                state, candidate = t.wake()
                self.assertEqual((state, candidate["krw"]), ("ready", 198400))
                self.terminal(t, "spent", 1)
            else:
                self.assertEqual(t.wake(), ("unverified", None))
                self.assertFalse(t.guests)
                self.terminal(t, "closed", 1)

    def test_changed_identity_is_never_a_rule_transition(self):
        items = shop.audit("pool", 2, True)["items"]
        changes = (
            {"code": "XXXX0198"},
            {"end": shop.END + 1},
            {"discount": 4999},
            {"items": [items[0], [51, "TEA-51", 104199], items[2]]},
            {"items": [[1, "TEA-0", 104200], *items[1:]]},
        )
        for mode, event in product(MODES, EVENTS):
            t = Trial(self, mode, event, wakes=len(changes)).register()
            for change in changes:
                t.public = notice(mode, **change)
                self.assertEqual(t.wake(), ("unverified", None))
            self.assertFalse(t.guests)
            self.terminal(t, "closed", len(changes))

    def test_waits_and_faults_preserve_registration_until_last_wake(self):
        for mode in MODES:
            t = Trial(self, mode, wakes=8).register()
            baseline = t.record()[0]
            for used, bad in enumerate(
                (
                    None,
                    snapshot("<p>공개 쿠폰 확인 보류</p>\n"),
                    shop.page("scope", "same", 2, True),
                ),
                1,
            ):
                t.public = bad
                self.assertEqual(t.wake(), ("unverified", None))
                self.assertEqual(t.record(), (baseline, used, "active"))
            t.on_read = Mock(side_effect=TimeoutError)
            self.assertEqual(t.wake(), ("unverified", None))
            t.on_read = lambda: None
            for used in range(5, 8):
                t.show("same", 0)
                self.assertEqual(t.wake(), ("unchanged", None))
                self.assertEqual(t.record(), (baseline, used, "active"))
                self.assertFalse(t.guests)
            t.show()
            self.assertEqual(t.wake()[0], "ready")
            self.assertEqual(len(t.guests), 1)
            self.terminal(t, "spent", 8)

    def test_loss_then_regain_does_not_reset_original_rank(self):
        for event in EVENTS:
            t = Trial(self, event=event, wakes=2)
            t.show()
            t.register()
            t.show("same")
            self.assertEqual(t.wake(), ("unchanged", None))
            t.show()
            self.assertEqual(t.wake(), ("unchanged", None))
            self.assertFalse(t.guests)
            self.terminal(t, "closed", 2)

    def test_revocation_at_each_callback(self):
        for stage, reads, guests in (
            ("before", 1, 0),
            ("read", 2, 0),
            ("cart", 2, 1),
            ("final", 3, 1),
        ):
            t = Trial(self).register()

            def revoke(t=t):
                t.allow = False

            if stage == "before":
                revoke()
            elif stage == "read":
                t.on_read = revoke
            elif stage == "cart":
                t.on_cart = revoke
            else:
                t.on_cart = lambda t=t, cb=revoke: setattr(t, "on_read", cb)
            self.assertEqual(t.wake(), ("revoked", None))
            self.assertEqual((len(t.reads), len(t.guests)), (reads, guests))
            t.allow = True
            self.terminal(t, "revoked", 1)

    def test_no_second_quote_after_failure_or_changed_rule(self):
        for mode in MODES:
            for fault in (OSError, TimeoutError, ValueError, RecursionError):
                t = Trial(self, mode).register()
                t.quote = Mock(side_effect=fault)
                self.assertEqual(t.wake(), ("unverified", None))
                self.assertEqual(len(t.guests), 1)
                self.terminal(t, "closed", 1)
            for new in (
                {"scope": "same"},
                {"limit": 0},
                {"members": [1]},
                {"code": "CODE8888"},
            ):
                t = Trial(self, mode).register()
                updated = notice(mode, **new)
                t.on_cart = lambda t=t, p=updated: setattr(t, "public", p)
                self.assertEqual(t.wake(), ("changed", None))
                self.assertEqual((len(t.reads), len(t.guests)), (3, 1))
                self.terminal(t, "closed", 1)

    def test_guest_identity_freshness_coupon_and_totals(self):
        for fault in ("foreign", "cached", "refused", "total"):
            t = Trial(self).register()

            def quote(*args, fault=fault):
                merchant, fresh, before, after = shop.quote(*args)
                if fault == "foreign":
                    merchant = "elsewhere"
                elif fault == "cached":
                    fresh = 1
                elif fault == "refused":
                    after = None
                else:
                    after["totals"]["total_price"] = "1"
                return merchant, fresh, before, after

            t.quote = quote
            self.assertEqual(t.wake(), ("unverified", None))
            self.terminal(t, "closed", 1)

    def test_deadline_reserve_clock_rollback_and_cart_latency(self):
        for now, elapsed, ok, attempts in (
            (NOW - 1, 0, False, 0),
            (NOW, -1, False, 1),
            (NOW, 5000, True, 1),
            (NOW, 5001, False, 1),
            (shop.END * 1000 - 599, 0, False, 0),
            (shop.END * 1000 - 600, 0, True, 1),
            (shop.END * 1000 - 600, 1, False, 1),
        ):
            with self.subTest(now=now, elapsed=elapsed):
                t = Trial(self, wakes=1).register()
                t.now = now
                t.on_cart = lambda t=t, d=elapsed: setattr(t, "now", t.now + d)
                self.assertEqual(t.wake()[0], "ready" if ok else "unverified")
                self.assertEqual(len(t.guests), attempts)
                self.terminal(t, "spent" if ok else "closed", 1)

    def test_reentry_and_crash_leave_committed_claims(self):
        for stage, state in (
            ("read", "busy"),
            ("cart", "quoting"),
            ("final", "quoting"),
        ):
            t = Trial(self).register()

            def crash(t=t, state=state):
                self.terminal(t, state, 1)
                raise RuntimeError("interrupted callback")

            if stage == "read":
                t.on_read = crash
            elif stage == "cart":
                t.on_cart = crash
            else:
                t.on_cart = lambda t=t, cb=crash: setattr(t, "on_read", cb)
            with self.assertRaisesRegex(RuntimeError, "interrupted callback"):
                t.wake()
            self.terminal(t, state, 1)
            self.assertEqual(len(t.guests), int(stage != "read"))

    def test_bad_grant_or_ambiguous_baseline_does_not_enroll(self):
        t = Trial(self)
        original = t.grant
        for change in (
            *({"wakes": n} for n in (0, -1, True, 1.0, 9)),
            {"event": "cheaper"},
            {"request": shop.request("brief")},
            {"request": shop.request("scope")},
        ):
            t.grant = replace(original, **change)
            with self.assertRaises(INVALID):
                t.register()
        t.grant = original
        for permission in (False, None, 1, "yes"):
            t.allow = permission
            with self.assertRaises(INVALID):
                t.register()
        self.assertFalse(t.reads)
        t.allow = True
        body = t.public[-1]["content"]["rendered"]
        for bad in (
            snapshot(body * 2),
            snapshot(body.replace("TEA-51", "TEA-52")),
            snapshot(body.replace("<ul>", "<p>대상끼리 혼합 가능</p>\n<ul>")),
            shop.page("scope", "pool", 2, True),
            shop.page("json", "pool", 2, True),
            notice("html", end=NOW // 1000),
        ):
            t.public = bad
            with self.assertRaises(INVALID):
                t.register()
        t.show("same")
        t.register()
        self.assertEqual(t.wake()[0], "ready")

    def test_bound_event_budget_order_format_and_page_cannot_change(self):
        t = Trial(self, choices=demo.PREFER).register()
        grant = t.grant
        r = grant.request
        for changed in (
            replace(grant, event="better"),
            replace(grant, wakes=8),
            replace(grant, request=replace(r, choices=r.choices[::-1])),
            replace(grant, request=shop.request("json", r.choices)),
            replace(
                grant,
                request=replace(r, plan=replace(r.plan, page=replace(PAGE, page=43))),
            ),
        ):
            with self.assertRaises(INVALID):
                t.wake(changed)
        self.assertEqual((len(t.reads), len(t.guests)), (1, 0))
        self.assertEqual(t.record()[1:], (0, "active"))

    def test_locked_or_corrupted_record_fails_before_fetch(self):
        t = Trial(self).register()
        with closing(sqlite3.connect(t.db)) as db:
            db.execute("BEGIN IMMEDIATE")
            with self.assertRaises(sqlite3.OperationalError):
                t.wake()
            db.execute("UPDATE ranked SET used=1")
            db.commit()
        with self.assertRaises(INVALID):
            t.wake()
        self.assertEqual((len(t.reads), t.guests), (1, []))

    def test_offline_demo(self):
        for mode in MODES:
            self.assertEqual(demo.exercise(mode, "targets", demo.MIX), (None, 2, 0))
            for event, choices, expected in (
                ("first", demo.MIX, 198400),
                ("first", demo.THREE, 297600),
                ("better", demo.PREFER, 297600),
            ):
                candidate, reads, guests = demo.exercise(mode, event, choices)
                self.assertEqual((candidate["krw"], reads, guests), (expected, 3, 1))


if __name__ == "__main__":
    unittest.main()
