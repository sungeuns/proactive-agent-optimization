"""Synthetic cooperating clients, no live endpoints or wall-clock sleeps."""

import sqlite3
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.lantern.wave import NOW, PAGE, exercise, reply, shop
from tools import lantern_wave as wave


def cap(get):
    body = PAGE.body(*get(PAGE.path()))
    return shop.duet.parse(body, "json")["limit"]


class PublicReads(unittest.TestCase):
    def setUp(self):
        self.ok = reply(NOW, 2)
        self.load = Mock(return_value=self.ok)
        self.config = {
            "clock": lambda: NOW,
            "load": self.load,
            "permitted": lambda p: p == PAGE,
        }

    def test_coalesce_once_then_refresh_even_in_same_second(self):
        self.load.side_effect = [self.ok, reply(NOW, 0), self.ok]
        for expected in (2, 0, 2):
            self.assertEqual(
                wave.collect(PAGE, (cap,) * 3, **self.config), (expected,) * 3
            )
        self.assertEqual(self.load.call_count, 3)

    def test_private_headers_scope_and_anonymous_flag(self):
        bad = [replace(self.ok, anonymous=x) for x in (False, 1, None)]
        bad += [replace(self.ok, merchant="other"), replace(self.ok, path="/other")]
        bad += [
            replace(self.ok, data=self.ok.data | {key: value})
            for key, value in (
                ("slug", "other"),
                ("link", "https://other.invalid/"),
                ("id", 1),
                ("status", "draft"),
                ("cookie", "private"),
                ("content", {"protected": True, "rendered": "private"}),
            )
        ]
        hs = self.ok.headers
        for headers in (
            hs[:-1],
            hs[:2] + hs[3:],
            hs + (hs[2],),
            hs + (("vary", "*"),),
            hs[:1] + (("cache-control", "private, no-store, max-age=0"),) + hs[2:],
            hs[:2] + (("x-offerwatch-public", "other"),) + hs[3:],
            *(
                hs + ((name, "x"),)
                for name in (
                    "cookie",
                    "cart-token",
                    "set-cookie",
                    "nonce",
                    "authorization",
                    "age",
                )
            ),
        ):
            bad.append(replace(self.ok, headers=headers))
        for response in bad:
            self.load.return_value = response
            with self.assertRaises(ValueError):
                wave.fresh(PAGE, **self.config)

    def test_reject_non_json_and_unapproved_content(self):
        html = shop.duet.render(shop.terms("html", 2), "html", public=True)
        for content in (
            html + "\n",
            "<p>공개 쿠폰 확인 보류</p>\n",
            self.ok.data["content"]["rendered"][:-1],
        ):
            self.ok.data["content"]["rendered"] = content
            with self.assertRaises(ValueError):
                wave.fresh(PAGE, **self.config)

    def test_group_shape_and_grant_are_checked_before_io(self):
        for jobs in ((), [cap], (1,), (cap,) * 101):
            with self.assertRaises(ValueError):
                wave.collect(PAGE, jobs, **self.config)
        for duration in (True, 0, 5001):
            with self.assertRaises(ValueError):
                wave.collect(PAGE, (cap,), wait_ms=duration, **self.config)
        for answer in (False, 1, None):
            self.config["permitted"] = Mock(return_value=answer)
            with self.assertRaises(ValueError):
                wave.collect(PAGE, (cap, cap), **self.config)
        self.load.assert_not_called()

    def test_revoke_while_loading_and_failure_do_not_retry_for_peers(self):
        def guarded(get):
            try:
                return cap(get)
            except (ValueError, OSError):
                return None

        self.config["permitted"] = Mock(side_effect=[True, False, False])
        self.assertEqual(
            wave.collect(PAGE, (guarded, guarded), **self.config), (None, None)
        )
        self.load.assert_called_once_with(PAGE.path())
        self.load.reset_mock()
        self.load.side_effect = TimeoutError
        self.config["permitted"] = lambda p: True
        self.assertEqual(wave.collect(PAGE, (guarded,) * 3, **self.config), (None,) * 3)
        self.load.assert_called_once_with(PAGE.path())

    def test_bad_dates_expiry_and_clock_rollback(self):
        for now in (NOW - 1000, NOW + 1000):
            self.load.return_value = reply(now, 2)
            with self.assertRaises(ValueError):
                wave.fresh(PAGE, **self.config)
        self.load.return_value = self.ok
        for ticks in ((NOW, NOW - 1), (NOW, NOW, NOW - 1), (NOW, NOW, NOW + 5000)):
            self.config["clock"] = Mock(side_effect=ticks)
            with self.assertRaises(ValueError):
                wave.fresh(PAGE, **self.config)
        self.config["clock"] = lambda: NOW
        with (
            patch.object(wave.time, "monotonic_ns", side_effect=[1, 5_000_000_001]),
            self.assertRaises(ValueError),
        ):
            wave.fresh(PAGE, **self.config)
        end = shop.END * 1000
        for gap in (600, 599):
            self.load.return_value = reply(end - gap, 2)
            self.config["clock"] = Mock(return_value=end - gap)
            if gap == 600:
                self.assertEqual(cap(lambda _: wave.fresh(PAGE, **self.config)), 2)
            else:
                with self.assertRaises(ValueError):
                    wave.fresh(PAGE, **self.config)

    def test_deep_copy_and_submission_order(self):
        def change(get):
            data = get(PAGE.path())[3]
            data["content"]["rendered"] = "local"
            return data

        def clean(get):
            return get(PAGE.path())[3]

        jobs = (clean, change, lambda _: "cancelled", clean)
        first, edited, third, last = wave.collect(PAGE, jobs, **self.config)
        self.assertEqual(third, "cancelled")
        self.assertEqual(first, last)
        self.assertIsNot(first["content"], last["content"])
        self.assertNotEqual(first, edited)
        self.assertEqual(self.ok, reply(NOW, 2))
        self.load.assert_called_once_with(PAGE.path())

    def test_callback_is_bounded_and_tied_to_worker(self):
        def task(get):
            with self.assertRaises(ValueError):
                get("/other")
            with ThreadPoolExecutor(1) as worker, self.assertRaises(ValueError):
                worker.submit(get, PAGE.path()).result()
            self.assertEqual((cap(get), cap(get)), (2, 0))
            with self.assertRaises(ValueError):
                cap(get)
            return get

        self.load.side_effect = [self.ok, reply(NOW, 0)]
        [closed] = wave.collect(PAGE, (task,), **self.config)
        with self.assertRaises(ValueError):
            cap(closed)
        self.assertEqual(self.load.call_count, 2)


class Buyers(unittest.TestCase):
    def test_isolated_private_choices_and_public_read_counts(self):
        for k in (1, 6):
            items, reads, carts = exercise(k)
            self.assertEqual((reads, carts), (2 + k, k))
            self.assertEqual(items[k:], (None,) * (100 - k))
            self.assertEqual(
                [item["krw"] for item in items[:k]],
                [297700 + 100 * i for i in range(k)],
            )
            self.assertEqual(
                [item["sku"] for item in items[:k]],
                [f"TEA-51×2 + TEA-{52 + i}×1" for i in range(k)],
            )

    def test_personal_consent_and_fresh_check_after_cart(self):
        def run(variant):
            grant = shop.grant("json", "first", wakes=1)
            clock = Mock(return_value=NOW)
            permit = Mock(return_value=True)
            calls = []

            def quote(lines, code):
                calls.append(lines)
                return shop.quote(lines, code, 0)

            def task(get):
                with closing(sqlite3.connect(":memory:")) as db:
                    shop.blend.enroll(
                        db,
                        grant,
                        clock=clock,
                        permitted=lambda g: g == grant,
                        fetch=lambda _: wave.fresh(
                            PAGE,
                            clock=clock,
                            permitted=permit,
                            load=lambda _: reply(NOW, 2),
                        ),
                    )
                    return shop.blend.wake(
                        db,
                        grant,
                        clock=clock,
                        read_cart=quote,
                        fetch=get,
                        permitted=lambda g: (
                            g == grant
                            and variant != "withdraw"
                            and not (calls and variant == "during")
                        ),
                    )

            load = Mock(
                side_effect=[
                    reply(NOW, 0),
                    reply(NOW, 2 if variant == "restore" else 0),
                ]
            )
            [(status, item)] = wave.collect(
                PAGE, (task,), clock=clock, permitted=permit, load=load
            )
            return status, item is not None, len(calls), load.call_count

        self.assertEqual(run("withdraw"), ("revoked", False, 0, 0))
        self.assertEqual(run("during"), ("revoked", False, 1, 1))
        self.assertEqual(run("restore"), ("changed", False, 1, 2))
        self.assertEqual(run("ok"), ("ready", True, 1, 2))


if __name__ == "__main__":
    unittest.main()
