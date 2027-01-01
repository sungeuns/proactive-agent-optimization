"""Merchant scope, timing and exactly one local candidate across reopens."""

import sqlite3
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from examples.lantern.channel import ITEM, LINK, NOW, RULE, exercise, guest
from tools import lantern_channel as c
from tools.lantern_channel_watch import enroll, wake


class Channel(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.cursor = NOW - 1000
        enroll(self.db, RULE, LINK, self.cursor)
        self.page = c.Page(RULE.merchant, c.path(self.cursor), True, 1, [ITEM])
        self.charge = Mock(side_effect=guest)

    def run_once(self, page=None, **kw):
        return wake(
            self.db,
            kw.pop("watch", RULE),
            clock=kw.pop("clock", lambda: NOW),
            permitted=kw.pop("permitted", lambda: True),
            read_cart=self.charge,
            fetch=kw.pop("fetch", lambda path: page or self.page),
            **kw,
        )

    def saved(self):
        return self.db.execute("SELECT last FROM channel").fetchone()[0]

    def test_reopen(self):
        observed = exercise()
        (s, ready), repeat = observed["afterReopen"]
        self.assertEqual(
            (s, ready["krw"], ready["coupon"], repeat, observed["checks"]),
            ("ready", 94200, "BEAM3172", ("repeat", None), 1),
        )
        self.assertEqual(observed["externalDeliveries"], 0)

    def test_after_floor_and_overlap(self):
        path = c.path(NOW + 999)
        self.assertEqual(path, c.path(NOW))
        self.assertTrue(
            path.endswith("&after=2028-07-30T02:59:59Z&date_column=modified")
        )
        for token in ("include=", "sku=", "04524", "BEAM", "94200", RULE.merchant):
            self.assertNotIn(token, path)
        for bad in (NOW / 1000, False, -1, 10**19):
            with self.assertRaises(ValueError):
                c.path(bad)

    def test_failures_preserve_cursor(self):
        p = self.page
        for a in (
            replace(p, fresh=False),
            replace(p, fresh=1),
            replace(p, merchant="alien"),
            replace(p, path=p.path + "&include=25"),
            replace(p, total=0),
            replace(p, total=True),
            replace(p, total=2, rows=[ITEM, ITEM]),
            replace(
                p,
                total=100,
                rows=[
                    dict(ITEM, id=i + 1, sku=str(i), permalink=str(i))
                    for i in range(100)
                ],
            ),
            replace(p, rows=[{}]),
            None,
        ):
            self.assertEqual(self.run_once(fetch=lambda _q, v=a: v), ("retry", None))
            self.assertEqual(self.saved(), self.cursor)
        self.assertEqual(
            self.run_once(fetch=Mock(side_effect=TimeoutError)), ("retry", None)
        )
        self.charge.assert_not_called()

    def test_wrong_item(self):
        for changes in (
            {"sku": "CUP-18"},
            {"id": True},
            {"type": "variable"},
            {"permalink": LINK + "/"},
            {"is_password_protected": True},
            {"is_password_protected": 0},
            {"short_description": "s" * 4097},
        ):
            self.assertEqual(
                self.run_once(replace(self.page, rows=[ITEM | changes])),
                ("retry", None),
            )
        for r in (
            dict(ITEM, id=66, sku="CUP-1"),
            dict(ITEM, id=33, permalink=LINK + "2"),
        ):
            self.assertEqual(
                self.run_once(replace(self.page, total=2, rows=[r, ITEM])),
                ("retry", None),
            )
        self.charge.assert_not_called()

    def test_limit_refresh_without_cart(self):
        for desc, status in (
            ("", "empty"),
            ("<p>no coupon</p>", "no_candidate"),
            (ITEM["short_description"].replace(" data-ow-code", ""), "no_candidate"),
        ):
            page = replace(
                self.page,
                path=c.path(self.saved()),
                rows=[dict(ITEM, short_description=desc)],
            )
            self.assertEqual(self.run_once(page), (status, None))
        self.assertEqual(
            self.run_once(c.Page(RULE.merchant, c.path(NOW), True, 0, [])),
            ("unchanged", None),
        )
        self.assertEqual(self.saved(), NOW)
        self.charge.assert_not_called()

    def test_clock_and_revocation(self):
        source = Mock(return_value=self.page)
        for t in (self.cursor - 1, RULE.until - 599, False):
            self.assertEqual(
                self.run_once(clock=lambda v=t: v, fetch=source), ("retry", None)
            )
        self.assertEqual(
            self.run_once(permitted=lambda: 1, fetch=source), ("retry", None)
        )
        source.assert_not_called()
        for reads in ([NOW, NOW - 1], [NOW, NOW + 5001]):
            self.assertEqual(self.run_once(clock=iter(reads).__next__), ("retry", None))
        self.assertEqual(
            self.run_once(permitted=iter([True, False]).__next__), ("retry", None)
        )
        self.charge.assert_not_called()
        self.assertEqual(self.saved(), self.cursor)

    def test_during_cart_and_later_retry(self):
        allowed = True

        def revoke(code):
            nonlocal allowed
            allowed = False
            return guest(code)

        self.charge.side_effect = revoke
        self.assertEqual(
            self.run_once(permitted=lambda: allowed), ("unconfirmed", None)
        )
        self.assertEqual(self.saved(), self.cursor)
        self.charge.side_effect = guest
        self.assertEqual(self.run_once()[0], "ready")
        self.assertEqual(self.saved(), NOW)

    def test_rebinding_requires_new_store(self):
        for delta in (
            {"merchant": "other"},
            {"item": 17},
            {"sku": "OTHER-10"},
            {"until": NOW + 50000},
        ):
            with self.assertRaises(ValueError):
                self.run_once(watch=replace(RULE, **delta))
        self.charge.assert_not_called()

    def test_window_includes_network(self):
        times = iter([NOW, NOW + 100, NOW + 100, NOW + 100, NOW + 100, NOW + 5001])
        self.assertEqual(self.run_once(clock=times.__next__), ("unconfirmed", None))
        self.assertEqual(self.saved(), self.cursor)


if __name__ == "__main__":
    unittest.main()
