"""Read an inbox repeatedly, then consume one still-valid review at handoff."""

import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

from tools.offerwatch_catch_inbox import client, handle, view
from tools.offerwatch_catch_preview import claim, peek, publish_table, read_table


def packet(*prices):
    return client.publish(
        "run", "Store", [(i, {"BOOK": n}) for i, n in enumerate(prices, 1)]
    )


class PriceTable(unittest.TestCase):
    def test_html_matches_public_history_including_unavailable_observations(self):
        entries = [
            (1, {"BOOK": 120000, "PEN": 450}),
            (2, {"BOOK": 99000}),
            (3, {"BOOK": 99000, "PEN": 550}),
        ]
        for tables in (
            entries[:1],
            entries,
            entries + [(4, {})],
            [(n, {"A": 999999999999}) for n in range(1, 9)],
            [(1, {f"SKU{i}": 1 for i in range(2000)})],
        ):
            with self.subTest(observed=tables[-1][0]):
                raw = publish_table("Shop", tables)
                self.assertEqual(
                    read_table("Shop", raw, tables[-1][0]),
                    client.publish("run", "Shop", tables),
                )
        raw = publish_table("Shop", entries)
        self.assertIn(b"<td>120,000</td><td>99,000</td><td>99,000</td>", raw)
        self.assertIn(b"<th>PEN</th><td></td><td></td><td>550</td>", raw)

    def test_only_canonical_table_with_current_time_and_series_is_accepted(self):
        raw = publish_table("Shop", [(1, {}), (2, {"A": 1010, "B": 20})])
        for body in (
            raw + b"\n",
            raw.replace(b"Shop", b"Other"),
            raw.replace(b"<th>1</th>", b"<th>2</th>"),
            raw.replace(b"<th>2</th>", b"<th>3</th>"),
            raw.replace(b"<th>B</th>", b"<th>a</th>"),
            raw.replace(b"1,010", b"1010"),
            raw.replace(b"1,010", b"0"),
            raw.replace(b"<td></td><td>20</td>", b"<td>20</td><td></td>"),
            raw.replace(b"<td>20</td>", b"<td>20</td><td>30</td>"),
            b"x" * (client.LIMIT + 1),
        ):
            with self.assertRaises(ValueError):
                read_table("Shop", body, 2)


class Preview(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "watch.db"
        self.ticket = view("review", observed=2, over_at=1, total=90)
        self.quote = {
            "sku": "BOOK",
            "stock": True,
            "currency": "KRW",
            "quantity": 1,
            "unit": 80,
            "fee": 10,
            "total": 90,
            "at": 2100,
            "end": 2200,
            "until": 14000,
        }

    def prepare(self, stop=20000):
        user = {
            "sku": "BOOK",
            "series": "Store",
            "mode": "run",
            "wait": True,
            "cap": 100,
            "stop": stop,
        }
        handle(self.path, "init", 1, 1, packet(120), user)
        self.assertEqual(peek(self.path, 1, 1), view("empty"))
        handle(self.path, "sync", 2, 2, packet(120, 90))
        self.assertEqual(peek(self.path, 2, 2), self.ticket)

    def request(self, **changes):
        args = {
            "ticket": self.ticket,
            "quote": self.quote,
            "series": "Store",
            "sku": "BOOK",
            "cap": 100,
            "observed": 2,
            "sale": 14000,
            "firm": 7000,
            "clock": lambda: 2250,
            "consent": True,
        }
        return claim(self.path, **(args | changes))

    def state(self):
        with closing(sqlite3.connect(self.path)) as db:
            return client.decode(db.execute("SELECT state FROM inbox").fetchone()[0])

    def test_many_peeks_and_one_claim_even_if_result_is_lost(self):
        self.prepare()
        barrier = Barrier(8, timeout=10)

        def attempt(_):
            candidate = peek(self.path, 2, 2)
            self.assertEqual(candidate, self.ticket)
            barrier.wait()
            return self.request(ticket=candidate)

        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertCountEqual(
                pool.map(attempt, range(8)), ["ready"] + ["empty"] * 7
            )
        self.assertEqual(
            handle(self.path, "sync", 2, 2, packet(120, 90)), view("replay")
        )
        self.assertEqual(self.request(), "empty")
        self.assertEqual(peek(self.path, 2, 2), view("empty"))
        self.assertEqual(handle(self.path, "take", 2, 2), view("empty"))

    def test_legacy_take_and_withdrawal_after_peek(self):
        self.prepare()
        self.assertEqual(handle(self.path, "take", 2, 2), self.ticket)
        self.assertEqual(self.request(), "empty")
        self.path = self.path.with_name("revoked.db")
        self.prepare()
        handle(self.path, "withdraw")
        self.assertEqual(self.request(), "withdrawn")
        self.assertEqual(peek(self.path, 2, 2), view("withdrawn"))

    def test_no_consent_closes_and_clears_personal_data(self):
        self.prepare()
        self.assertEqual(self.request(consent=False), "withdrawn")
        self.assertEqual(self.state(), {"closed": "withdrawn"})
        self.assertEqual(self.request(), "withdrawn")
        self.assertEqual(
            handle(self.path, "sync", 2, 2, packet(120, 90)), view("withdrawn")
        )

    def test_old_ticket_cannot_consume_identically_priced_new_drop(self):
        self.prepare()
        handle(self.path, "sync", 4, 4, packet(120, 90, 120, 90))
        current = self.ticket | {"observed": 4, "over_at": 3}
        params = {
            "clock": lambda: 4250,
            "quote": self.quote | {"at": 4100, "end": 4200},
            "observed": 4,
            "firm": 9000,
        }
        self.assertEqual(self.request(**params), "changed")
        self.assertEqual(peek(self.path, 4, 4), current)
        self.assertEqual(self.request(ticket=current, **params), "ready")

    def test_identity_and_exact_ticket(self):
        self.prepare()
        for change in (
            {"series": "Other"},
            {"sku": "PEN", "quote": self.quote | {"sku": "PEN"}},
            {"cap": 101},
            {"observed": 1},
            {"ticket": self.ticket | {"may_display": True}},
            {"ticket": self.ticket | {"total": 90.0}},
            {"ticket": self.ticket | {"sent": 0}},
        ):
            with self.subTest(change=change):
                self.assertEqual(self.request(**change), "changed")
                self.assertEqual(peek(self.path, 2, 2), self.ticket)
        self.assertEqual(self.request(), "ready")

    def test_invalid_inputs_neither_consume_nor_withdraw(self):
        self.prepare()
        for change in (
            {"clock": lambda: 2250.0},
            {"clock": lambda: 1999},
            {"cap": 100.0},
            {"consent": 0},
            {"consent": 1},
            {"firm": True},
            {"sale": 14000.0},
            {"observed": 2.0},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.request(**change)
        self.assertEqual(peek(self.path, 2, 2), self.ticket)
        self.assertEqual(self.request(), "ready")

    def test_cart_must_still_match_but_a_fresh_cart_can_recover(self):
        self.prepare()
        for quote in (
            None,
            self.quote | {"unit": 79, "total": 89},
            self.quote | {"fee": 21, "total": 101},
            self.quote | {"quantity": True},
            self.quote | {"stock": False},
            self.quote | {"extra": "BOOK"},
            self.quote | {"at": 1999},
            self.quote | {"end": 2251},
        ):
            with self.subTest(quote=quote):
                self.assertEqual(self.request(quote=quote), "cart")
                self.assertEqual(peek(self.path, 2, 2), self.ticket)
        self.assertEqual(self.request(firm=5880), "late")
        self.assertEqual(self.request(firm=5881), "ready")

    def test_clock_read_with_write_lock_and_stale_cart_retained(self):
        self.prepare()
        samples = []

        def now():
            with closing(sqlite3.connect(self.path, timeout=0)) as contender:
                with self.assertRaises(sqlite3.OperationalError) as busy:
                    contender.execute("BEGIN IMMEDIATE")
                self.assertEqual(busy.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
            samples.append(3700)
            return samples[-1]

        self.assertEqual(self.request(clock=now, firm=8000), "stale")
        self.assertTrue(samples)
        self.assertEqual(peek(self.path, 3, 2), self.ticket)
        self.assertEqual(
            self.request(
                clock=lambda: 3700,
                firm=8000,
                quote=self.quote | {"at": 3600, "end": 3699},
            ),
            "ready",
        )

    def test_stop_limits_display_and_expiry_scrubs_watch(self):
        self.prepare(stop=6)
        self.assertEqual(self.request(clock=lambda: 2370), "late")
        self.assertEqual(peek(self.path, 2, 2), self.ticket)
        self.assertEqual(self.request(clock=lambda: 6000), "expired")
        self.assertEqual(self.state(), {"closed": "expired"})
        self.assertEqual(peek(self.path, 6, 2), view("expired"))

    def test_preview_rejects_regression_and_discards_aged_evidence(self):
        self.prepare()
        self.assertEqual(peek(self.path, 3, 2), self.ticket)
        for now, at in ((2, 2), (3, 1), (3, 3), (3, True)):
            with self.subTest(now=now, at=at), self.assertRaises(ValueError):
                peek(self.path, now, at)
        self.assertEqual(peek(self.path, client.AGE + 1, 2), self.ticket)
        self.assertEqual(peek(self.path, client.AGE + 2, 2), view("empty"))
        self.assertIsNone(self.state()["pending"])

    def test_corrupt_or_public_database_cannot_issue_claim(self):
        self.prepare()
        self.path.chmod(0o644)
        for probe in (self.request, lambda: peek(self.path, 2, 2)):
            with self.assertRaises(ValueError):
                probe()
        self.path.chmod(0o600)
        malformed = self.state() | {"pending": self.ticket | {"scheduled": True}}
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE inbox SET state=?", (client.encode(malformed),))
        for probe in (self.request, lambda: peek(self.path, 2, 2)):
            with self.assertRaises(ValueError):
                probe()
