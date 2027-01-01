"""Real local calendar bindings and cart handoffs with a controlled clock."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier, Event
from unittest.mock import Mock, patch

from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_time as timed

BASE = int(datetime(2026, 4, 1, tzinfo=UTC).timestamp()) * 1000
FIRST = "2026-04-01T00:00:"
SERIES = "Bakery"
ITEMS = ("A", "B", "C", "D", "E")
ENDS = {"A": BASE + 20000, "B": BASE + 6000, "C": None, "D": None, "E": None}


def snapshot(second, *, dated=True):
    """A and B active, C undated, D ended, E not yet started."""
    rows = [
        "id,price,sale_price,sale_price_effective_date,shipping,availability,observed_at,title"
    ]
    dates = {
        "A": "2026-04-01T09:00:00+09:00/2026-04-01T09:00:20+09:00",
        "B": FIRST + "01Z/" + FIRST + "06Z",
        "C": "",
        "D": FIRST + "00Z/" + FIRST + "01Z",
        "E": FIRST + "15Z/" + FIRST + "30Z",
    }
    for sku in ITEMS:
        price, sale, period = 101000, "", ""
        if second:
            price = 101000 if sku in ("A", "B", "C") else 95000
            sale = "95000 KRW" if price == 101000 else "92000 KRW"
            period = dates[sku] if dated else ""
        rows.append(
            f'{sku},{price} KRW,{sale},{period},KR:::4000 KRW,in_stock,{FIRST}{second:02d}Z,"Private, description"'
        )
    return ("\ufeff" + "\r\n".join(rows) + "\r\n").encode()


class TimedVisit(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.shop = root / "shop.sqlite"
        self.device = root / "watch.sqlite"
        first = p.publish(self.shop, SERIES, snapshot(0))
        p.enroll(self.device, SERIES, dict.fromkeys(ITEMS, 100000), first, 1)
        self.raw = snapshot(2)
        self.publish(self.raw, 2)
        self.clock = self.enterContext(
            patch.object(timed.f, "now", return_value=BASE + 3000)
        )
        self.emit = Mock(return_value=True)
        self.allowed = Mock(return_value=True)
        self.carts = Mock(side_effect=self.quotes)

    def publish(self, raw, through):
        patch_doc = p.publish(self.shop, SERIES, raw)
        result = p.sync(self.device, patch_doc, through)
        self.assertEqual(set(result["pending"]), set(ITEMS))
        self.doc = timed.notice(self.shop, raw)
        self.stamp = p.digest(self.doc)

    def quotes(self, keys):
        now = self.clock.return_value
        return {
            k: {
                "sku": k,
                "currency": "KRW",
                "unit": 95000,
                "stock": True,
                "quantity": 1,
                "fee": 4000,
                "total": 99000,
                "at": now,
                "end": now,
                "until": ENDS[k],
            }
            for k in keys
        }

    def visit(self, **overrides):
        options = {
            "stamp": self.stamp,
            "allowed": self.allowed,
            "carts": self.carts,
            "emit": self.emit,
        }
        doc = overrides.pop("doc", self.doc)
        return timed.visit(self.device, doc, **(options | overrides))

    def test_calendar_is_bound_to_the_exact_last_export(self):
        self.assertEqual(
            self.doc,
            {
                "v": 1,
                "series": SERIES,
                "head": p.fetch(self.shop, 0)["head"],
                "ends": ENDS,
            },
        )
        self.assertNotIn(b"Private", p.encode(self.doc))
        for raw in (
            snapshot(0),
            self.raw.replace(b"Private", b"Other"),
            self.raw.replace(b"06Z", b"07Z"),
            self.raw.replace(b"\r\n", b"\n"),
        ):
            with self.assertRaises(ValueError):
                timed.notice(self.shop, raw)
        self.publish(snapshot(3), 3)
        with self.assertRaises(ValueError):
            timed.notice(self.shop, self.raw)

    def test_stamp_revision_and_deadline_shape_precede_cart_calls(self):
        changed = self.doc | {"ends": ENDS | {"A": BASE + 30000}}
        with self.assertRaises(ValueError):
            self.visit(doc=changed)
        with self.assertRaises(ValueError):
            self.visit(stamp="0" * 64)
        for delta in (
            {"series": "Other"},
            {"v": True},
            {"head": [2, BASE + 2000, "bad"]},
            {"ends": {"A": ENDS["A"]}},
            {"ends": ENDS | {"X": None}},
            *(
                {"ends": ENDS | {"B": v}}
                for v in (True, BASE + 2000, BASE + 2001, 253402300800000)
            ),
        ):
            doc = self.doc | delta
            with self.assertRaises(ValueError):
                self.visit(doc=doc, stamp=p.digest(doc))
        self.carts.assert_not_called()
        self.assertEqual(timed.cursor(self.device), {"through": 2, "reserved": 0})
        self.assertEqual(self.visit(capacity=1)["status"], "accepted")
        with self.assertRaises(ValueError):
            self.visit(doc=changed, stamp=p.digest(changed), page=2)
        self.carts.assert_called_once_with(("B",))

    def test_undated_prices_and_inactive_periods_never_trigger_carts(self):
        self.publish(snapshot(3, dated=False), 3)
        self.assertEqual(self.visit()["status"], "undated")
        self.carts.assert_not_called()
        self.emit.assert_not_called()

    def test_one_ended_sibling_does_not_cancel_the_other(self):
        self.clock.return_value = BASE + 6001
        self.assertEqual(self.visit()["cards"], [["A", 99000, 2]])
        self.carts.assert_called_once_with(("A",))
        self.assertEqual(self.visit(page=2)["status"], "expired")
        self.emit.assert_called_once_with((("A", 99000),), BASE + 7601)

    def test_at_exact_margin_the_earlier_sku_is_excluded(self):
        self.clock.return_value = BASE + 5300
        self.assertEqual(self.visit()["status"], "accepted")
        self.carts.assert_called_once_with(("A",))
        self.clock.return_value = BASE + 19300
        self.assertEqual(self.visit(page=2)["status"], "expired")
        self.carts.assert_called_once()

    def test_extension_during_quote_cannot_revive_a_short_sale(self):
        self.clock.return_value = BASE + 5100

        def extend(keys):
            evidence = self.quotes(keys)
            evidence["B"]["until"] = BASE + 16000
            self.clock.return_value = BASE + 6100
            return evidence

        self.carts.side_effect = extend
        self.assertEqual(self.visit()["cards"], [["A", 99000, 2]])
        self.carts.assert_called_once_with(("B", "A"))
        self.emit.assert_called_once_with((("A", 99000),), BASE + 6700)

    def test_more_recent_shorter_end_is_honored_per_product(self):
        evidence = self.quotes(("A", "B"))
        evidence["A"]["until"] = BASE + 3700
        evidence["B"]["until"] = BASE + 4100
        self.carts.side_effect = lambda _: evidence
        self.assertEqual(self.visit()["cards"], [["B", 99000, 2]])
        self.emit.assert_called_once_with((("B", 99000),), BASE + 3400)

    def test_wrong_unrequested_future_or_preexisting_proof_is_rejected(self):
        proof = self.quotes(("B",))["B"]
        for page, bad in enumerate(
            (
                {"C": proof},
                {"B": proof | {"sku": "A"}},
                {"B": proof | {"at": BASE + 2999}},
                {"B": proof | {"end": BASE + 3001}},
                {"B": proof | {"total": 99001}},
                {"B": proof | {"until": False}},
            ),
            1,
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.visit(carts=Mock(return_value=bad), page=page)
            self.assertEqual(timed.cursor(self.device)["reserved"], page)
        self.emit.assert_not_called()
        self.assertEqual(self.visit(page=1)["status"], "replayed")
        self.carts.assert_not_called()

    def test_stale_cart_after_slow_request_is_held(self):
        def slow(keys):
            answers = self.quotes(keys)
            self.clock.return_value += 1600
            return answers

        self.assertEqual(self.visit(carts=slow)["status"], "stale")
        self.emit.assert_not_called()
        self.assertEqual(self.visit(page=2)["status"], "accepted")

    def test_bounded_pages_retry_after_stockout_and_skip_already_attempted_skus(self):
        for page, capacity in ((True, 1), (0, 1), (2, 1), (1, 0), (1, True), (1, 2001)):
            with self.assertRaises(ValueError):
                self.visit(page=page, capacity=capacity)
        self.carts.assert_not_called()

        def stockout(keys):
            proof = self.quotes(keys)
            proof["B"].update(stock=False, quantity=0, total=None, fee=None)
            return proof

        self.carts.side_effect = stockout
        self.assertEqual(self.visit(capacity=1)["status"], "held")
        self.carts.assert_called_once_with(("B",))
        self.assertEqual(self.visit(capacity=1)["status"], "replayed")
        self.carts.assert_called_once()
        self.carts.side_effect = self.quotes
        self.assertEqual(self.visit(page=2, capacity=1)["cards"], [["A", 99000, 2]])
        self.carts.assert_called_with(("A",))
        self.assertEqual(self.visit(page=3, capacity=1)["cards"], [["B", 99000, 2]])
        self.assertEqual(self.visit(page=4)["status"], "undated")
        self.assertEqual(self.carts.call_count, 3)

    def test_same_page_in_parallel_has_one_cart_request_and_one_handoff(self):
        barrier = Barrier(8, timeout=5)

        def attempt(_):
            barrier.wait()
            return self.visit()["status"]

        with ThreadPoolExecutor(8) as pool:
            outcomes = list(pool.map(attempt, range(8)))
        self.assertCountEqual(outcomes, ["accepted"] + ["replayed"] * 7)
        self.carts.assert_called_once_with(("B", "A"))
        self.emit.assert_called_once()

    def test_denial_before_reservation_before_cart_and_at_release(self):
        self.allowed.side_effect = [False, True, False, True, True, False]
        self.assertEqual(self.visit()["status"], "denied")
        self.assertEqual(timed.cursor(self.device)["reserved"], 0)
        self.assertEqual(self.visit()["status"], "denied")
        self.assertEqual(timed.cursor(self.device)["reserved"], 1)
        self.carts.assert_not_called()
        self.assertEqual(self.visit(page=2)["status"], "denied")
        self.carts.assert_called_once()
        self.emit.assert_not_called()

    def test_next_page_is_busy_while_the_first_cart_is_open(self):
        entered, release = Event(), Event()

        def wait_for_cart(keys):
            entered.set()
            self.assertTrue(release.wait(5))
            return self.quotes(keys)

        self.carts.side_effect = wait_for_cart
        with ThreadPoolExecutor(1) as pool:
            first = pool.submit(self.visit, capacity=1)
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual(self.visit(page=2)["status"], "busy")
                self.assertEqual(timed.cursor(self.device)["reserved"], 1)
                self.carts.assert_called_once_with(("B",))
                self.emit.assert_not_called()
            finally:
                release.set()
            self.assertEqual(first.result(timeout=5)["cards"], [["B", 99000, 2]])
        self.assertEqual(self.visit(page=2)["cards"], [["A", 99000, 2]])
        self.assertEqual(self.carts.call_count, 2)

    def test_exception_keeps_the_page_reserved_but_releases_busy(self):
        with self.assertRaises(TimeoutError):
            self.visit(carts=Mock(side_effect=TimeoutError), capacity=1)
        self.assertEqual(self.visit()["status"], "replayed")
        self.carts.assert_not_called()
        self.assertEqual(self.visit(page=2, capacity=1)["cards"], [["A", 99000, 2]])
        self.carts.assert_called_once_with(("A",))

    def test_withdrawal_inside_second_permission_check_prevents_cart(self):
        def withdraw():
            if self.allowed.call_count == 2:
                p.withdraw(self.device)
            return True

        self.allowed.side_effect = withdraw
        self.assertEqual(self.visit()["status"], "withdrawn")
        self.assertEqual(self.allowed.call_count, 2)
        self.assertEqual(timed.cursor(self.device)["reserved"], None)
        self.carts.assert_not_called()
        self.emit.assert_not_called()

    def test_recheck_end_after_permission_before_cart(self):
        def delay():
            if self.allowed.call_count == 2:
                self.clock.return_value = BASE + 6000
            return True

        self.allowed.side_effect = delay
        self.assertEqual(self.visit()["cards"], [["A", 99000, 2]])
        self.carts.assert_called_once_with(("A",))

    def test_withdrawal_during_quote_erases_state_and_blocks_release(self):
        def cancel(keys):
            p.withdraw(self.device)
            return self.quotes(keys)

        self.assertEqual(self.visit(carts=cancel)["status"], "withdrawn")
        self.assertEqual(timed.cursor(self.device), {"through": 2, "reserved": None})
        self.assertEqual(self.visit()["status"], "withdrawn")
        self.carts.assert_not_called()
        self.emit.assert_not_called()

    def test_publication_during_quote_supersedes_request_and_resets_page(self):
        prior, stamp = self.doc, self.stamp

        def advance(keys):
            self.publish(snapshot(3), 3)
            return self.quotes(keys)

        self.assertEqual(self.visit(carts=advance)["status"], "superseded")
        self.emit.assert_not_called()
        self.assertEqual(timed.cursor(self.device), {"through": 3, "reserved": 0})
        with self.assertRaises(ValueError):
            self.visit(doc=prior, stamp=stamp)
        self.assertEqual(self.visit()["status"], "accepted")
        self.carts.assert_called_once()
