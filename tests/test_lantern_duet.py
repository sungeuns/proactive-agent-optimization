"""Exercise all predeclared Duet decisions offline with synthetic Woo responses."""

import json
import sqlite3
import sys
import unittest
from contextlib import closing
from copy import deepcopy
from dataclasses import replace
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.lantern import duet as demo
from examples.lantern.board import NOW, PAGE, SALE, snapshot
from tests.test_lantern_duet_cart import cart
from tools import lantern_duet as agent
from tools.lantern_cart import INVALID

# Expected first eligible combinations in order same/uncapped, same/capped,
# pool/uncapped and pool/capped. Kept independent of the reader's estimates.
RULES = (("same", 0), ("same", 2), ("pool", 0), ("pool", 2))
GROUPS = (
    ((("AB", 200000), ("AA", 200000), ("BB", 200000)), ("AA", "AA", "AB", "AB")),
    ((("ABB", 303000), ("BBB", 303000), ("AAA", 303000)), ("BBB", "BBB", "ABB", "ABB")),
    ((("AAA", 300000), ("BBB", 303000)), ("AAA", "BBB", "AAA", "BBB")),
    ((("AAB", 300000), ("AAA", 303000), ("BBB", 303000)), ("AAA", "AAA", "AAB", "AAA")),
)


def choices(group):
    return tuple(
        agent.Basket((code.count("A"), code.count("B")), limit) for code, limit in group
    )


def lines(code):
    return tuple(
        (pid, f"TEA-{pid}", code.count(label))
        for label, pid in zip("AB", (51, 52), strict=True)
        if label in code
    )


def expected(combo, cap):
    n = len(combo)
    return {
        "sku": " + ".join(f"{sku}×{count}" for _, sku, count in lines(combo)),
        "coupon": SALE.code,
        "without": 104200 * n,
        "krw": 104200 * n - 5000 * min(n, cap or n),
        "until": demo.END * 1000,
    }


class Trial:
    """Reopen a private file at each boundary, with a single injectable guest."""

    def __init__(self, test, mode="html", scope="pool", cap=0, group=GROUPS[0][0]):
        self.file = Path(test.enterContext(TemporaryDirectory())) / "grant.db"
        self.request = demo.request(mode, choices(group))
        self.before = demo.page(mode, scope, cap, False)
        self.current = demo.page(mode, scope, cap, True)
        self.now = NOW
        self.allow = True
        self.reads = []
        self.guests = []
        self.quote = lambda items, code: demo.quote(items, code, scope, cap)
        self.hook = lambda: None

    def fetch(self, path):
        assert path == PAGE.path()
        self.reads.append(path)
        return self.before if len(self.reads) == 1 else self.current

    def guest(self, items, code):
        assert not self.guests and code == SALE.code.lower()
        self.guests.append(items)
        self.hook()
        return self.quote(items, code)

    def config(self):
        return {
            "permitted": lambda r: self.allow if r == self.request else False,
            "clock": lambda: self.now,
            "fetch": self.fetch,
        }

    def register(self):
        with closing(sqlite3.connect(self.file)) as db:
            agent.enroll(db, self.request, **self.config())
        self.now += 1000
        return self

    def wake(self, request=None):
        with closing(sqlite3.connect(self.file, timeout=0)) as db:
            return agent.wake(
                db, request or self.request, read_cart=self.guest, **self.config()
            )


class BasketDecisions(unittest.TestCase):
    def verify(self, trial, state, candidate=None, attempt=None):
        self.assertEqual(trial.wake(), (state, candidate))
        self.assertEqual(trial.guests, [lines(attempt)] if attempt else [])
        terminal = {"ready": "spent", "revoked": "revoked"}.get(state, "closed")
        with closing(sqlite3.connect(trial.file)) as db:
            self.assertEqual(
                db.execute("SELECT baseline, used, state FROM ranked").fetchall(),
                [(None, int(bool(attempt)), terminal)],
            )
        counts = len(trial.reads), len(trial.guests)
        self.assertEqual(trial.wake(), (terminal, None))
        self.assertEqual(counts, (len(trial.reads), len(trial.guests)))

    def test_64_paired_cases_and_restart(self):
        hits = dict.fromkeys(agent.MODES, 0)
        for mode, (group, winners), (idx, (scope, cap)) in product(
            agent.MODES, GROUPS, enumerate(RULES)
        ):
            with self.subTest(mode=mode, group=group, scope=scope, cap=cap):
                trial = Trial(self, mode, scope, cap, group).register()
                # Missing facts permit only a best-case screening decision.
                attempt = winners[
                    2 if mode == "brief" else idx - idx % 2 if mode == "scope" else idx
                ]
                if attempt == winners[idx]:
                    self.verify(trial, "ready", expected(attempt, cap), attempt)
                    hits[mode] += 1
                    self.assertEqual(len(trial.reads), 3)
                else:
                    reason = (
                        "unverified"
                        if scope == "same" and len(set(attempt)) > 1
                        else "over_budget"
                    )
                    self.verify(trial, reason, attempt=attempt)
                    self.assertEqual(len(trial.reads), 2)
        self.assertEqual(hits, {"brief": 7, "scope": 13, "html": 16, "json": 16})

    def test_all_one_to_four_unit_combinations(self):
        for scope, cap in RULES:
            for count in range(1, 5):
                for qty in range(count + 1):
                    combo = "A" * qty + "B" * (count - qty)
                    with self.subTest(scope=scope, cap=cap, combo=combo):
                        obj = agent.terms(demo.audit(scope, cap, True), "html")
                        actual = agent.estimates(obj, lines(combo))
                        supported = count >= 2 and (
                            qty in (0, count) or scope == "pool"
                        )
                        if supported:
                            item = expected(combo, cap)
                            self.assertEqual(actual, {(item["without"], item["krw"])})
                        else:
                            self.assertFalse(actual)

    def test_eight_controls_per_mode(self):
        for mode in agent.MODES:
            with self.subTest(mode=mode):
                single = Trial(self, mode, group=(("A", 110000),)).register()
                self.verify(single, "no_candidate")
                mixed = Trial(self, mode, "same", 0, (("AB", 200000),)).register()
                if mode == "brief":
                    self.verify(mixed, "unverified", attempt="AB")
                else:
                    self.verify(mixed, "no_candidate")
                cap = Trial(
                    self, mode, "pool", 2, (("AAA", 300000), ("BBB", 300000))
                ).register()
                if mode in ("brief", "scope"):
                    self.verify(cap, "over_budget", attempt="AAA")
                else:
                    self.verify(cap, "no_candidate")
                unchanged = Trial(self, mode).register()
                unchanged.current = unchanged.before
                self.verify(unchanged, "no_candidate")
                existing = Trial(self, mode, cap=2)
                existing.before = existing.current
                self.verify(existing.register(), "no_candidate")
                revoked = Trial(self, mode).register()
                revoked.allow = False
                self.verify(revoked, "revoked")
                self.assertEqual(len(revoked.reads), 1)
                during = Trial(self, mode, cap=2).register()
                during.hook = lambda t=during: setattr(t, "allow", False)
                self.verify(during, "revoked", attempt="AB")
                race = Trial(self, mode).register()
                changed = demo.page(mode, "same", 0, True)
                race.hook = lambda t=race, p=changed: setattr(t, "current", p)
                if mode == "brief":
                    # The incomplete control cannot see the change to same-SKU only.
                    self.verify(race, "ready", expected("AB", 0), "AB")
                else:
                    self.verify(race, "changed", attempt="AB")
                self.assertEqual(len(race.reads), 3)

    def test_visible_product_and_coupon_changes_after_guest(self):
        for field, value in (
            ("code", "NEXT1223"),
            ("end", demo.END + 1),
            ("discount", 4999),
            ("limit", 2),
            ("scope", "same"),
            ("members", [1]),
        ):
            t = Trial(self).register()
            source = demo.audit("pool", 0, True) | {field: value}
            other = snapshot(
                agent.render(agent.terms(source, "html"), "html", public=True)
            )
            t.hook = lambda t=t, p=other: setattr(t, "current", p)
            self.verify(t, "changed", attempt="AB")

    def test_reject_invalid_discount_allocations_and_foreign_guest(self):
        for cuts in ((7500, 7500), (15000, 0), (5000, 5000), (0, 0)):
            t = Trial(self, group=GROUPS[3][0]).register()

            def wrong(items, code, cuts=cuts):
                w = demo.OPTIONS[0].watch(code, demo.END)
                return PAGE.merchant, True, cart(w, items, (0, 0)), cart(w, items, cuts)

            t.quote = wrong
            self.verify(t, "unverified", attempt="AAB")
        for merchant, fresh in (
            ("elsewhere", True),
            (PAGE.merchant, False),
            (PAGE.merchant, 1),
        ):
            t = Trial(self).register()
            quote = t.quote
            t.quote = lambda a, b, m=merchant, f=fresh, q=quote: (m, f, *q(a, b)[2:])
            self.verify(t, "unverified", attempt="AB")

    def test_cart_and_snapshot_failures_consume_the_return(self):
        for fault in (TimeoutError(), ValueError(), OSError(), RecursionError()):
            t = Trial(self).register()
            t.quote = Mock(side_effect=fault)
            self.verify(t, "unverified", attempt="AB")
        for value in (None, False, ("other", "/wrong", True, {}), snapshot("wrong")):
            t = Trial(self).register()
            t.current = value
            self.verify(t, "unverified")

    def test_registration_and_restore_require_exact_permission(self):
        for permission in (False, 1, None, "yes"):
            t = Trial(self)
            t.allow = permission
            with self.assertRaises(INVALID):
                t.register()
            self.assertFalse(t.reads)
            t.allow = True
            t.register()
            t.allow = permission
            self.verify(t, "revoked" if permission is False else "unverified")
            self.assertEqual(len(t.reads), 1)

    def test_permission_withdrawal_during_final_read(self):
        t = Trial(self).register()
        fetch = t.fetch

        def revoke(path):
            result = fetch(path)
            if len(t.reads) == 3:
                t.allow = False
            return result

        t.fetch = revoke
        self.verify(t, "revoked", attempt="AB")
        self.assertEqual(len(t.reads), 3)

    def test_changed_binding_in_the_final_read_abstains(self):
        for key, value in (
            ("id", 43),
            ("slug", "other"),
            ("status", "draft"),
            ("link", "other"),
        ):
            t = Trial(self).register()
            data = t.current[-1]
            t.hook = lambda k=key, v=value, record=data: record.update({k: v})
            self.verify(t, "unverified", attempt="AB")
            self.assertEqual(len(t.reads), 3)

    def test_grant_binds_preferences_page_ceilings_and_layout(self):
        t = Trial(self).register()
        r = t.request
        for other in (
            replace(r, choices=r.choices[::-1]),
            replace(r, mode="brief"),
            replace(r, plan=replace(r.plan, page=replace(PAGE, page=43))),
            replace(r, choices=(replace(r.choices[0], ceiling=199999), *r.choices[1:])),
        ):
            with self.assertRaises(INVALID):
                t.wake(other)
        self.assertEqual(len(t.reads), 1)
        self.verify(t, "ready", expected("AB", 0), "AB")

    def test_busy_commit_prevents_reentry_and_crash_retry(self):
        t = Trial(self).register()

        def crash():
            self.assertEqual(t.wake(), ("busy", None))
            raise RuntimeError("simulated interruption")

        t.hook = crash
        with self.assertRaises(RuntimeError):
            t.wake()
        self.assertEqual(t.wake(), ("busy", None))
        self.assertEqual((len(t.reads), len(t.guests)), (2, 1))

    def test_tampered_or_locked_database_fails_before_traffic(self):
        t = Trial(self).register()
        with closing(sqlite3.connect(t.file)) as db:
            db.execute("BEGIN IMMEDIATE")
            with self.assertRaises(sqlite3.OperationalError):
                t.wake()
            db.execute("UPDATE ranked SET used=1")
            db.commit()
        with self.assertRaises(INVALID):
            t.wake()
        self.assertEqual((len(t.reads), len(t.guests)), (1, 0))

    def test_deadlines_and_rollback(self):
        for shift in (-1, 5000, 5001):
            t = Trial(self).register()
            t.hook = lambda t=t, d=shift: setattr(t, "now", t.now + d)
            if shift == 5000:
                self.verify(t, "ready", expected("AB", 0), "AB")
            else:
                self.verify(t, "unverified", attempt="AB")
        for reserve in (599, 600):
            t = Trial(self).register()
            t.now = demo.END * 1000 - reserve
            if reserve == 600:
                self.verify(t, "ready", expected("AB", 0), "AB")
            else:
                self.verify(t, "unverified")
        t = Trial(self).register()
        t.now = NOW - 1
        self.verify(t, "unverified")
        self.assertEqual(len(t.reads), 1)


class PublicTerms(unittest.TestCase):
    def test_exact_formats_and_private_data_exclusion(self):
        data = demo.audit("pool", 2, True)
        data.update(
            email="customer@example.invalid", ceiling=300000, preferences="AAA BBB"
        )
        original = deepcopy(data)
        for mode in agent.MODES:
            obj = agent.terms(data, mode)
            html = agent.render(obj, mode, public=True)
            self.assertEqual(agent.parse(html, mode), obj)
            self.assertEqual("scope" in obj, mode != "brief")
            self.assertEqual("limit" in obj, mode in ("html", "json"))
            self.assertEqual("<pre>" in html, mode == "json")
            for value in ("customer@example.invalid", "300000", "AAA BBB"):
                self.assertNotIn(value, html)
            for wrong in set(agent.MODES) - {mode}:
                with self.assertRaises(INVALID):
                    agent.parse(html, wrong)
            for public in (False, 1, "true", None):
                with self.assertRaises(INVALID):
                    agent.render(obj, mode, public=public)
        self.assertEqual(data, original)

    def test_malformed_or_ambiguous_posts_rejected(self):
        for mode in agent.MODES:
            source = demo.page(mode, "pool", 2, True)[-1]["content"]["rendered"]
            for text in (
                source + "\n",
                source * 2,
                source[:20],
                source.replace("TEA-51", "TEA-52"),
                source.replace("104200", "0104200", 1),
                source.replace("5000", "0", 1),
                source.replace(SALE.code, SALE.code.lower()),
                "X" * 32769,
            ):
                with self.subTest(mode=mode), self.assertRaises(INVALID):
                    agent.parse(text, mode)
        html = demo.page("html", "pool", 2, True)[-1]["content"]["rendered"]
        for text in (
            html.replace("최대 2개", "최대 3개"),
            html.replace("최소 2개", "최소 1개"),
            html.replace("<ul>", "<p>한 종류만 허용</p>\n<ul>"),
            html.replace("한국 무료배송", "일본 무료배송"),
        ):
            with self.assertRaises(INVALID):
                agent.parse(text, "html")
        obj = agent.terms(demo.audit("pool", 2, True), "json")
        body = json.dumps(obj, separators=(",", ":"), sort_keys=True)
        for patch in ('"scope":"same",', '"discount":5000,', '"extra":1,'):
            with self.assertRaises(INVALID):
                agent.parse(agent.HEAD + "<pre>{" + patch + body[1:] + "</pre>", "json")

    def test_public_scope_ids_and_integer_types(self):
        data = demo.audit("same", 2, True)
        for members in ([], [1, 1], [51, 1], [1, True], [1, 90], (1,)):
            with self.assertRaises(INVALID):
                agent.terms(data | {"members": members}, "html")
        obj = agent.terms(data, "json")
        for field, value in (
            ("scope", "mixed"),
            ("profile", "other"),
            ("country", "JP"),
            ("shipping", False),
            ("minimum", 2.0),
            ("discount", True),
            ("discount", 104201),
            ("limit", True),
            ("limit", 3),
            ("items", obj["items"][::-1]),
            ("items", []),
        ):
            with self.subTest(field=field), self.assertRaises(INVALID):
                agent.render(obj | {field: value}, "json", public=True)
        for target, value in enumerate((True, "TEA-1", 0, 1)):
            invalid = deepcopy(obj)
            invalid["items"][1][target] = value
            with self.assertRaises(INVALID):
                agent.render(invalid, "json", public=True)

    def test_basket_request_never_changes_total_quantity_or_grant(self):
        r = demo.request("html")
        a, b = r.plan.watches
        for malformed in (
            (),
            list(r.choices),
            r.choices * 2,
            (agent.Basket((0, 0), 1),),
            (agent.Basket((1, True), 1),),
            (agent.Basket((1.0, 1), 1),),
            (agent.Basket((1, 4), 1),),
            (agent.Basket((1, 1), 1), agent.Basket((1, 0), 1)),
            (agent.Basket((2, 0), True),),
            (agent.Basket((1, 1), 303001),),
            (agent.Basket((2, 0), 1), agent.Basket((2, 0), 2)),
        ):
            with self.assertRaises(INVALID):
                replace(r, choices=malformed).validate()
        for plan in (
            replace(r.plan, marked=True),
            replace(r.plan, carts=2),
            replace(r.plan, watches=(b, a)),
            replace(r.plan, watches=(a,)),
            replace(r.plan, watches=(a, replace(b, item=a.item))),
            replace(r.plan, watches=(a, replace(b, postcode="04525"))),
            replace(
                r.plan,
                watches=tuple(
                    replace(w, country="JP", region="JP13", postcode="1000001")
                    for w in (a, b)
                ),
            ),
        ):
            with self.assertRaises(INVALID):
                replace(r, plan=plan).validate()

    def test_unknown_granted_product_and_malformed_baseline_roll_back(self):
        for mode in agent.MODES:
            t = Trial(self, mode)
            data = demo.audit("pool", 0, False)
            data["items"].pop()
            t.before = snapshot(
                agent.render(agent.terms(data, mode), mode, public=True)
            )
            with self.assertRaises(INVALID):
                t.register()
            with closing(sqlite3.connect(t.file)) as db:
                self.assertEqual(
                    db.execute("SELECT count(*) FROM sqlite_master").fetchone(), (0,)
                )

    def test_offline_example_reopens_and_checks_one_cart(self):
        for mode, scope in product(agent.MODES, ("same", "pool")):
            _, state, candidate, reads = demo.exercise(mode, scope)
            self.assertEqual(reads, 1 + int(bool(candidate)))
            self.assertEqual(state == "ready", candidate is not None)


if __name__ == "__main__":
    unittest.main()
