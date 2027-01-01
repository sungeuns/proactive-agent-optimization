"""Reopen, rebind, cancel and time out single and multi-offer watches."""

import sqlite3
import sys
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.lantern.board import (
    NOW,
    PAGE,
    RULE,
    SALE,
    digest_snapshots,
    exercise,
    exercise_digest,
    guest,
    snapshot,
)
from tools.lantern_board_digest import Digest
from tools.lantern_board_digest import change as changed_offer
from tools.lantern_board_watch import enroll, wake

HTML = SALE.render(public=True)
PLAIN = replace(SALE, marked=False).render(public=True)
OTHER_ITEM = replace(SALE, items=SALE.items[:1])
OTHER_CODE = replace(SALE, code="BEAM1111")
MULTI = {"digest": True, "permitted": lambda marked, *, digest: marked and digest}


def notices(*offers):
    return Digest(offers).render(public=True)


class BoardWatch(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "watch.db"
        self.fetch = Mock(return_value=snapshot(HTML))
        self.cart = Mock(side_effect=guest)

    def step(self, *, initial=None, watch=RULE, page=PAGE, **kw):
        options = {
            "marked": True,
            "clock": lambda: NOW,
            "permitted": lambda marked: marked is True,
            "fetch": self.fetch,
            "read_cart": self.cart,
        }
        with closing(sqlite3.connect(self.file)) as db:
            if initial is not None:
                del options["read_cart"]
                options["fetch"] = lambda _: snapshot(initial)
                return enroll(db, watch, page, **(options | kw))
            return wake(db, watch, page, **(options | kw))

    def test_demo_and_minimal_state(self):
        result = exercise()
        self.assertEqual(result["guestChecks"], 1)
        self.assertEqual(result["externalDeliveries"], 0)
        self.assertEqual(result["publicReadsIncludingEnrollment"], [PAGE.path()] * 2)
        (state, offer), again = result["afterReopen"]
        self.assertEqual((state, again), ("ready", ("spent", None)))
        self.assertEqual(
            offer,
            {
                "sku": "BEAM-17",
                "coupon": "BEAM3172",
                "krw": 94200,
                "until": NOW + 12000,
            },
        )
        self.step(initial="")
        self.assertEqual(self.step(), ("ready", offer))
        self.assertEqual(self.step(), ("spent", None))
        self.fetch.assert_called_once_with(PAGE.path())
        self.cart.assert_called_once_with(SALE.code.lower())
        with closing(sqlite3.connect(self.file)) as db:
            [(pin, baseline, last, state)] = db.execute("SELECT * FROM board")
            self.assertEqual(
                (len(pin), baseline, last, state), (32, None, NOW, "spent")
            )
        for raw in (PAGE.link, RULE.sku, RULE.postcode, SALE.code, HTML):
            self.assertNotIn(raw.encode(), self.file.read_bytes())

    def test_existing_code_stays_excluded_after_empty_and_extension(self):
        self.step(initial=HTML)
        self.assertEqual(self.step(), ("existing", None))
        self.fetch.return_value = snapshot("")
        self.assertEqual(self.step(), ("empty", None))
        self.fetch.return_value = snapshot(
            replace(SALE, end=SALE.end + 5).render(public=True)
        )
        self.assertEqual(self.step(), ("existing", None))
        self.cart.assert_not_called()
        with self.assertRaises(sqlite3.OperationalError):
            self.step(initial="")
        self.assertEqual(self.step(), ("existing", None))

    def test_new_code_replaces_existing(self):
        self.step(initial=replace(SALE, code="BEAM1111").render(public=True))
        self.assertEqual(self.step()[0], "ready")

    def test_bad_baseline_rolls_back(self):
        for bad in (" ", HTML[:-1], PLAIN):
            with self.assertRaises(ValueError):
                self.step(initial=bad)
        for options in (
            {"fetch": lambda _: ("other", *snapshot("")[1:])},
            {"permitted": lambda _: False},
            {"clock": iter((NOW, NOW + 5001)).__next__},
        ):
            with self.assertRaises(ValueError):
                self.step(initial="", **options)
        self.step(initial="")
        self.assertEqual(self.step()[0], "ready")

    def test_pin_precedes_either_read(self):
        self.step(initial="")
        for change in (
            {"sku": "BEAM-18"},
            {"item": 88},
            {"merchant": "other"},
            {"ceiling": RULE.ceiling + 1},
            {"postcode": "04525"},
            {"until": RULE.until + 1},
            {"start": RULE.start + 1},
        ):
            with self.assertRaises(ValueError):
                self.step(watch=replace(RULE, **change))
        for change in ({"link": PAGE.link + "2"}, {"page": 43}, {"slug": "archive"}):
            with self.assertRaises(ValueError):
                self.step(page=replace(PAGE, **change))
        for mode in (False, 1):
            with self.assertRaises(ValueError):
                self.step(marked=mode)
        self.fetch.assert_not_called()
        self.cart.assert_not_called()

    def test_plain_requires_plain_permission_and_source(self):
        grant = Mock(side_effect=lambda marked: marked is False)
        opts = {"marked": False, "permitted": grant}
        self.step(initial="", **opts)
        self.assertEqual(self.step(**opts), ("no_candidate", None))
        self.cart.assert_not_called()
        self.fetch.return_value = snapshot(PLAIN)
        self.assertEqual(self.step(**opts)[0], "ready")
        self.assertTrue(all(call.args == (False,) for call in grant.call_args_list))

    def test_bad_page_never_opens_a_cart(self):
        self.step(initial="")
        merchant, path, fresh, body = snapshot(HTML)
        for response in (
            None,
            ("other", path, fresh, body),
            (merchant, path + "&x=1", fresh, body),
            (merchant, path, False, body),
            (merchant, path, 1, body),
            (merchant, path, fresh, dict(body, id=PAGE.page + 1)),
            (merchant, path, fresh, dict(body, status="draft")),
            (
                merchant,
                path,
                fresh,
                dict(body, content={"protected": True, "rendered": HTML}),
            ),
        ):
            self.fetch.return_value = response
            self.assertEqual(self.step(), ("retry", None))
        for html in (
            PLAIN,
            HTML[:-2],
            HTML.replace("25 BEAM-17", "26 BEAM-17"),
            HTML.replace("BEAM-17", "TEA-8"),
        ):
            self.fetch.return_value = snapshot(html)
            self.assertEqual(self.step(), ("no_candidate", None))
        self.cart.assert_not_called()

    def test_cart_evidence_and_retry(self):
        self.step(initial="")
        merchant, fresh, cart = guest(SALE.code.lower())
        for response in (
            None,
            ("other", fresh, cart),
            (merchant, 1, cart),
            (merchant, False, cart),
            guest(SALE.code.lower(), 1),
            (merchant, fresh, dict(cart, has_calculated_shipping=False)),
            (merchant, fresh, dict(cart, coupons=[])),
            (merchant, fresh, dict(cart, shipping_address={})),
            *(
                (merchant, fresh, dict(cart, items=[cart["items"][0] | change]))
                for change in ({"id": 26}, {"sku": "TEA-2"}, {"type": "variation"})
            ),
        ):
            self.assertEqual(
                self.step(read_cart=lambda _, r=response: r), ("retry", None)
            )
        self.assertEqual(
            self.step(read_cart=Mock(side_effect=TimeoutError)), ("retry", None)
        )
        self.assertEqual(self.step()[0], "ready")

    def test_revocation_before_read_is_terminal(self):
        self.step(initial="")
        self.assertEqual(self.step(permitted=lambda _: 1), ("retry", None))
        self.assertEqual(self.step(permitted=lambda _: False), ("revoked", None))
        self.assertEqual(self.step(), ("revoked", None))
        self.fetch.assert_not_called()
        self.cart.assert_not_called()

    def test_revocation_before_cart(self):
        self.step(initial="")
        self.assertEqual(
            self.step(permitted=lambda _: not self.fetch.called), ("revoked", None)
        )
        self.cart.assert_not_called()

    def test_revocation_during_cart(self):
        self.step(initial="")
        self.assertEqual(
            self.step(permitted=lambda _: not self.cart.called), ("revoked", None)
        )
        self.assertEqual(self.step(), ("revoked", None))
        self.cart.assert_called_once()

    def test_rollback_and_elapsed_limit_across_reads(self):
        self.step(initial="")
        for t in (False, NOW - 1):
            self.assertEqual(self.step(clock=lambda v=t: v), ("retry", None))
        self.fetch.assert_not_called()
        times = iter((NOW, NOW + 2000, NOW + 2000, NOW + 5001))
        self.assertEqual(self.step(clock=times.__next__), ("retry", None))
        self.assertEqual(self.step(), ("retry", None))
        self.fetch.assert_called_once()
        times = iter((NOW + 6000, NOW + 6000, NOW + 6002, NOW + 6001))
        self.assertEqual(self.step(clock=times.__next__), ("retry", None))
        self.assertEqual(self.step(clock=lambda: NOW + 11400)[0], "ready")

    def test_sale_expires_during_cart(self):
        self.step(initial="")
        clock = lambda: NOW + 11400 + self.cart.call_count
        self.assertEqual(self.step(clock=clock), ("retry", None))
        self.assertEqual(self.step(clock=clock), ("no_candidate", None))
        self.cart.assert_called_once()

    def test_watch_end_caps_candidate(self):
        watch = replace(RULE, until=NOW + 900)
        self.step(initial="", watch=watch)
        self.assertEqual(self.step(watch=watch)[1]["until"], watch.until)

    def test_expired_watch_avoids_read(self):
        self.step(initial="")
        self.assertEqual(self.step(clock=lambda: RULE.until - 599), ("retry", None))
        self.fetch.assert_not_called()
        self.cart.assert_not_called()

    def test_last_offer_gains_the_watched_product(self):
        before, after = digest_snapshots()
        self.assertEqual(before.offers[:-1], after.offers[:-1])
        self.assertEqual((before.offers[-1], after.offers[-1]), (OTHER_ITEM, SALE))
        result = exercise_digest()
        self.assertEqual(
            [
                result[k]
                for k in ("offers", "linksBefore", "linksAfter", "existingCodePosition")
            ],
            [151, 449, 450, 151],
        )
        self.assertEqual(result["publicReadsIncludingEnrollment"], [PAGE.path()] * 2)
        self.assertEqual((result["guestChecks"], result["externalDeliveries"]), (1, 0))
        (state, offer), repeated = result["afterReopen"]
        self.assertEqual(
            (state, offer["krw"], repeated), ("ready", 94200, ("spent", None))
        )
        pair = changed_offer(
            RULE,
            before.render(public=True),
            after.render(public=True),
            NOW,
            marked=True,
            permitted=True,
        )
        self.assertEqual(
            (offer["coupon"], offer["until"]), (pair["code"], pair["end"] * 1000)
        )

    def test_only_target_code_is_retained(self):
        self.step(initial=notices(OTHER_CODE, OTHER_ITEM), **MULTI)
        with closing(sqlite3.connect(self.file)) as db:
            self.assertEqual(
                db.execute("SELECT baseline FROM board").fetchone(), (OTHER_CODE.code,)
            )
        self.assertNotIn(OTHER_ITEM.code.encode(), self.file.read_bytes())
        self.fetch.return_value = snapshot(notices(OTHER_ITEM))
        self.assertEqual(self.step(**MULTI), ("no_candidate", None))
        self.fetch.return_value = snapshot(
            notices(replace(OTHER_CODE, end=SALE.end + 1))
        )
        self.assertEqual(self.step(**MULTI), ("existing", None))
        self.cart.assert_not_called()
        self.fetch.return_value = snapshot(notices(SALE))
        self.assertEqual(self.step(**MULTI)[0], "ready")
        self.assertEqual(self.step(**MULTI), ("spent", None))
        self.cart.assert_called_once_with(SALE.code.lower())

    def test_digest_requires_complete_unambiguous_registration(self):
        valid = notices(OTHER_ITEM)
        for bad in (
            "",
            HTML,
            valid[:-1],
            valid.replace("연결 1개", "연결 2개"),
            notices(SALE, OTHER_CODE),
            notices(replace(SALE, items=((RULE.item, "TEA-8"),))),
            notices(replace(SALE, items=((100, RULE.sku),))),
            notices(replace(SALE, marked=False)),
        ):
            with self.assertRaises(ValueError):
                self.step(initial=bad, **MULTI)
        self.step(initial=valid, **MULTI)
        self.cart.assert_not_called()

    def test_digest_rejects_stale_ambiguous_or_truncated_snapshots(self):
        self.step(initial=notices(OTHER_ITEM), **MULTI)
        valid = notices(SALE)
        for bad in (
            "",
            HTML,
            valid[:-1],
            valid.replace("쿠폰 1건", "쿠폰 2건"),
            notices(replace(SALE, items=((RULE.item, "TEA-8"),))),
            notices(replace(SALE, items=((100, RULE.sku),))),
            notices(replace(SALE, marked=False)),
        ):
            self.fetch.return_value = snapshot(bad)
            self.assertEqual(self.step(**MULTI), ("retry", None))
        merchant, path, _, data = snapshot(valid)
        for response in (
            (merchant, path, False, data),
            (merchant, path + "/2", True, data),
            ("other", path, True, data),
        ):
            self.fetch.return_value = response
            self.assertEqual(self.step(**MULTI), ("retry", None))
        self.fetch.return_value = snapshot(notices(SALE, OTHER_CODE))
        self.assertEqual(self.step(**MULTI), ("no_candidate", None))
        self.cart.assert_not_called()
        self.fetch.return_value = snapshot(valid)
        self.assertEqual(self.step(**MULTI)[0], "ready")

    def test_digest_permission_and_mode_pin(self):
        grant = Mock(return_value=True)
        opts = dict(MULTI, permitted=grant)
        self.step(initial=notices(OTHER_ITEM), **opts)
        for changed in ({"digest": False}, {"digest": 1}, {"marked": False}):
            with self.assertRaises(ValueError):
                self.step(**(opts | changed))
        self.fetch.assert_not_called()
        self.fetch.return_value = snapshot(notices(SALE))
        self.assertEqual(self.step(**opts)[0], "ready")
        self.assertTrue(
            all(
                call.args == (True,) and call.kwargs == {"digest": True}
                for call in grant.call_args_list
            )
        )

    def test_no_automatic_digest_upgrade(self):
        self.step(initial="")
        with self.assertRaises(ValueError):
            self.step(**MULTI)
        self.fetch.assert_not_called()
        self.fetch.return_value = snapshot(notices(SALE))
        self.assertEqual(self.step(), ("no_candidate", None))
        self.cart.assert_not_called()

    def test_explicit_plain_digest_and_late_revocation(self):
        opts = {
            "digest": True,
            "marked": False,
            "permitted": lambda marked, *, digest: (
                digest and not marked and not self.cart.called
            ),
        }
        self.step(initial=notices(replace(OTHER_ITEM, marked=False)), **opts)
        self.fetch.return_value = snapshot(notices(replace(SALE, marked=False)))
        self.assertEqual(self.step(**opts), ("revoked", None))
        self.assertEqual(self.step(**opts), ("revoked", None))
        self.cart.assert_called_once_with(SALE.code.lower())

    def test_digest_cart_failure_can_retry_before_expiry(self):
        self.step(initial=notices(replace(OTHER_ITEM, code="BEAM1111")), **MULTI)
        self.fetch.return_value = snapshot(notices(SALE))
        self.assertEqual(
            self.step(read_cart=lambda code: guest(code, 15000), **MULTI),
            ("retry", None),
        )
        self.assertEqual(self.step(clock=lambda: NOW + 11400, **MULTI)[0], "ready")


if __name__ == "__main__":
    unittest.main()
