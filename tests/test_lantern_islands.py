"""One trusted, explicitly authorized shop. No network or notification sink."""

import sqlite3
import sys
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.lantern.board import NOW, PAGE, RULE, SALE, guest, snapshot
from examples.lantern.islands import exercise
from tools import lantern_board_digest as legacy
from tools import lantern_board_watch as agent
from tools.lantern_islands import WARNING, change, enroll, wake


def body(*offers):
    return legacy.Digest(offers).render(public=True)


OLD = replace(SALE, items=SALE.items[:1])
NEIGHBOR = replace(SALE, code="TEAS0001", items=((11, "TEA-2"),))
BEFORE = body(OLD, NEIGHBOR)
AFTER = body(SALE, NEIGHBOR)
PARTIAL = WARNING + body(SALE)
CANDIDATE = {"code": SALE.code, "end": SALE.end}
OPTS = {"marked": True, "permitted": True}


class Candidate(unittest.TestCase):
    def test_canonical_partial_return_only(self):
        self.assertEqual(WARNING, "<p>일부 쿠폰 확인 보류 · 신규 등록 중지</p>\n")
        for latest in (AFTER, PARTIAL):
            self.assertEqual(change(RULE, BEFORE, latest, NOW, **OPTS), CANDIDATE)
            self.assertIsNone(change(RULE, WARNING + BEFORE, latest, NOW, **OPTS))
            self.assertIsNone(change(RULE, AFTER, latest, NOW, **OPTS))
        self.assertIsNone(legacy.change(RULE, BEFORE, PARTIAL, NOW, **OPTS))
        with self.assertRaises(ValueError):
            legacy.parse(PARTIAL)

    def test_reject_similar_warnings_and_nonnormalized_markup(self):
        for malformed in (
            "",
            None,
            WARNING,
            WARNING + PARTIAL,
            PARTIAL.replace("·", "-"),
            PARTIAL.replace("</p>\n<h2>", "</p> <h2>"),
            PARTIAL.replace("\n", "\r\n"),
            PARTIAL.replace(" data-ow-code", ' data-ow-code=""'),
            " " + PARTIAL,
            PARTIAL + "\n",
            PARTIAL[:-1],
            PARTIAL.replace("상품 연결 2개", "상품 연결 1개"),
            PARTIAL + "<script></script>",
        ):
            with self.subTest(html=repr(malformed)[:70]):
                self.assertIsNone(change(RULE, BEFORE, malformed, NOW, **OPTS))
        self.assertIsNone(change(RULE, BEFORE + "\n", PARTIAL, NOW, **OPTS))

    def test_ambiguous_or_changed_identity(self):
        other = replace(SALE, code="TEAS0002")
        clash = replace(NEIGHBOR, items=((RULE.item, "TEA-2"),))
        wrong = replace(NEIGHBOR, items=((11, RULE.sku),))
        for baseline in (
            body(other, replace(other, code="TEAS0003")),
            body(clash),
            body(wrong),
        ):
            self.assertIsNone(change(RULE, baseline, PARTIAL, NOW, **OPTS))
        for response in (body(SALE, other), body(clash), body(wrong), body(NEIGHBOR)):
            self.assertIsNone(change(RULE, BEFORE, WARNING + response, NOW, **OPTS))

    def test_scope_and_deadlines(self):
        for key in ("marked", "permitted"):
            for value in (False, 1, None):
                self.assertIsNone(
                    change(RULE, BEFORE, PARTIAL, NOW, **(OPTS | {key: value}))
                )
        for now in (False, RULE.start - 1, NOW + 11401):
            self.assertIsNone(change(RULE, BEFORE, PARTIAL, now, **OPTS))
        self.assertEqual(change(RULE, BEFORE, PARTIAL, NOW + 11400, **OPTS), CANDIDATE)

    def test_product_and_character_limits_include_the_warning(self):
        extra = tuple((100 + i, f"SKU-{i}") for i in range(441))
        almost = replace(NEIGHBOR, items=extra[:440])
        overflow = replace(NEIGHBOR, items=extra)
        self.assertEqual(
            change(RULE, BEFORE, WARNING + body(SALE, almost), NOW, **OPTS), CANDIDATE
        )
        self.assertIsNone(
            change(RULE, BEFORE, WARNING + body(SALE, overflow), NOW, **OPTS)
        )
        # A complete page may fit even when the same page with a warning cannot.
        offers = [SALE]
        long = tuple((100 + j, f"ABCDEFGHIJKLMNO-{j:08d}") for j in range(3))
        for i in range(150):
            prefix = "AB" if i < 28 else "TEA"
            items = ((400 + i, f"{prefix}-{400 + i}"),) if i < 45 else long
            offers.append(replace(NEIGHBOR, code=f"TEAS{i:04d}", items=items))
        exact = WARNING + body(*offers)
        self.assertEqual(len(exact), 32768)
        self.assertEqual(change(RULE, BEFORE, exact, NOW, **OPTS), CANDIDATE)
        full = body(*offers).replace("AB-400", "ABC-400")
        self.assertEqual(len(WARNING + full), 32769)
        self.assertEqual(change(RULE, BEFORE, full, NOW, **OPTS), CANDIDATE)
        self.assertIsNone(change(RULE, BEFORE, WARNING + full, NOW, **OPTS))


class IslandsWatch(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / "watch.db"
        self.consent = Mock(return_value=True)
        self.fetch = Mock(return_value=snapshot(PARTIAL))
        self.cart = Mock(side_effect=guest)
        self.options = {
            "clock": lambda: NOW,
            "marked": True,
            "digest": True,
            "permitted": self.consent,
        }

    def register(self, baseline=BEFORE, fn=enroll, **kwargs):
        opts = self.options | {"fetch": lambda _: snapshot(baseline)} | kwargs
        with closing(sqlite3.connect(self.file)) as db:
            fn(db, RULE, PAGE, **opts)

    def check(self, page=PAGE, watch=RULE, fn=wake, **kwargs):
        opts = self.options | {"fetch": self.fetch, "read_cart": self.cart} | kwargs
        with closing(sqlite3.connect(self.file)) as db:
            return fn(db, watch, page, **opts)

    def state(self):
        with closing(sqlite3.connect(self.file)) as db:
            return db.execute("SELECT baseline, state FROM board").fetchone()

    def test_offline_reopen(self):
        doc = exercise()
        self.assertEqual(
            [s for s, _ in doc["afterReopen"]], ["no_candidate", "ready", "spent"]
        )
        self.assertEqual(doc["afterReopen"][1][1]["krw"], 94200)
        self.assertEqual(doc["publicReadsIncludingEnrollment"], [PAGE.path()] * 3)
        self.assertEqual((doc["guestChecks"], doc["externalDeliveries"]), (1, 0))

    def test_no_registration_from_incomplete_or_ambiguous_list(self):
        for html in (
            "",
            WARNING + BEFORE,
            PARTIAL,
            BEFORE[:-1],
            body(SALE, replace(SALE, code="NEXT1234")),
        ):
            with self.assertRaises(ValueError):
                self.register(html)
        self.register()
        self.assertEqual(self.state(), (None, "watching"))

    def test_partial_mode_consent_for_every_stage(self):
        for grant in (1, False, None):
            with self.assertRaises(ValueError):
                self.register(permitted=Mock(return_value=grant), fetch=self.fetch)
        self.fetch.assert_not_called()
        for option in (False, 1):
            with self.assertRaises(ValueError):
                self.register(digest=option)
        self.register()
        self.assertTrue(self.consent.called)
        self.assertEqual(self.check()[0], "ready")
        self.assertEqual(self.check(), ("spent", None))
        self.assertTrue(
            all(
                c == call(True, digest=True, partial=True)
                for c in self.consent.call_args_list
            )
        )
        self.fetch.assert_called_once_with(PAGE.path())
        self.cart.assert_called_once_with(SALE.code.lower())

    def test_old_registration_cannot_authorize_partial_reads(self):
        self.register(fn=agent.enroll)
        with self.assertRaises(ValueError):
            self.check()
        self.fetch.assert_not_called()
        self.assertEqual(self.check(fn=agent.wake), ("retry", None))
        self.cart.assert_not_called()

    def test_new_registration_cannot_downgrade_or_change_binding(self):
        self.register()
        for opts in (
            {"fn": agent.wake},
            {"marked": False},
            {"digest": False},
            {"page": replace(PAGE, link=PAGE.link + "2")},
            {"watch": replace(RULE, ceiling=RULE.ceiling + 1)},
        ):
            with self.assertRaises(ValueError):
                self.check(**opts)
        self.fetch.assert_not_called()
        self.cart.assert_not_called()

    def test_baseline_remains_intact_across_withholding_and_repair(self):
        self.register(AFTER)
        self.fetch.return_value = snapshot(WARNING + body(NEIGHBOR))
        self.assertEqual(self.check(), ("no_candidate", None))
        self.fetch.return_value = snapshot("")
        self.assertEqual(self.check(), ("retry", None))
        self.assertEqual(self.state(), (SALE.code, "watching"))
        for html in (PARTIAL, AFTER):
            self.fetch.return_value = snapshot(html)
            self.assertEqual(self.check(), ("existing", None))
        self.cart.assert_not_called()

    def test_lost_baseline_stops_before_fetch(self):
        self.register(AFTER)
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("UPDATE board SET baseline=NULL")
        with self.assertRaises(ValueError):
            self.check()
        self.fetch.assert_not_called()

    def test_wrong_origin_stale_or_unusable_response(self):
        self.register()
        merchant, path, fresh, data = snapshot(PARTIAL)
        for response in (
            ("other", path, fresh, data),
            (merchant, path + "&other", fresh, data),
            (merchant, path, False, data),
            (merchant, path, fresh, dict(data, slug="other")),
            (merchant, path, fresh, dict(data, link=PAGE.link + "2")),
            snapshot(WARNING),
            snapshot(PARTIAL + " "),
            snapshot(NEIGHBOR.render(public=True)),
        ):
            self.fetch.return_value = response
            self.assertEqual(self.check(), ("retry", None))
        self.cart.assert_not_called()
        self.fetch.return_value = snapshot(AFTER)
        self.assertEqual(self.check()[0], "ready")

    def test_denied_or_failing_cart_does_not_advance_registration(self):
        self.register()
        for callback in (
            Mock(side_effect=TimeoutError),
            lambda code: guest(code, shipping=1),
        ):
            self.assertEqual(self.check(read_cart=callback), ("retry", None))
        self.assertEqual(self.state(), (None, "watching"))
        self.assertEqual(self.check()[0], "ready")

    def test_consent_withdrawn_during_cart(self):
        self.register()
        grant = lambda marked, *, digest, partial: not self.cart.called
        self.assertEqual(self.check(permitted=grant), ("revoked", None))
        self.assertEqual(self.check(), ("revoked", None))
        self.fetch.assert_called_once()
        self.cart.assert_called_once()

    def test_plain_mode_requires_its_own_consent_and_page(self):
        self.register(body(replace(OLD, marked=False)), marked=False)
        self.assertEqual(self.check(marked=False), ("retry", None))
        self.cart.assert_not_called()
        self.fetch.return_value = snapshot(WARNING + body(replace(SALE, marked=False)))
        self.assertEqual(self.check(marked=False)[0], "ready")
        self.assertTrue(
            all(
                c == call(False, digest=True, partial=True)
                for c in self.consent.call_args_list
            )
        )


if __name__ == "__main__":
    unittest.main()
