"""Small independent seller and persistent-device fixtures for all three representations."""

import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_window_overlap_run as client

MODES = ("html", "json", "run")
HIGH, CAP, LOW = 100001, 100000, 99000
USER = {
    "sku": "BOOK",
    "series": "Trial",
    "cap": CAP,
    "stop": 30000,
    "wait": True,
    "mode": "run",
}


def reply(status, **details):
    return {
        "status": status,
        "may_display": False,
        "sent": False,
        "scheduled": False,
        **details,
    }


def review(at, high, price=LOW):
    return reply("review", observed=at, over_at=high, total=price)


def sheets(*prices):
    return [
        (i * 100, {} if price is None else {"BOOK": price})
        for i, price in enumerate(prices, 1)
    ]


class Device(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()

    def device(self, mode="run", label="a"):
        return self.folder / f"{mode}-{label}.db"

    def visit(self, path, mode, tables, *, user=None, now=None):
        at = tables[-1][0]
        payload = client.publish(mode, "Trial", tables)
        return client.handle(
            path,
            "init" if user is not None else "sync",
            at if now is None else now,
            at,
            payload,
            user,
        )

    def start(self, path, mode, tables, **options):
        return self.visit(path, mode, tables, user=USER | {"mode": mode} | options)

    def test_only_the_current_contiguous_run_is_disclosed(self):
        tables = [
            (100, {"PEN": 110, "BOOK": 120, "GONE": 300}),
            (200, {"PEN": 90}),
            (300, {"PEN": 100, "BOOK": 92}),
            (400, {"PEN": 100, "BOOK": 91, "NEW": 103}),
        ]
        self.assertEqual(
            client.publish("run", "Trial", tables),
            b'["OfferWatch-Run-1","Trial",[100,200,300,400],[["BOOK",[92,91]],["NEW",[103]],["PEN",[110,90,100,100]]]]',
        )
        self.assertEqual(
            client.publish("json", "Trial", tables),
            b'["OfferWatch-Now-1","Trial",400,[["BOOK",91],["NEW",103],["PEN",100]]]',
        )
        for mode in ("html", "json"):
            self.assertEqual(
                client.publish(mode, "Trial", tables),
                client.publish(mode, "Trial", tables[-1:]),
            )

    def test_unsafe_identifiers_and_nonpositive_or_ambiguous_inputs(self):
        for tables in (
            [],
            sheets(*([LOW] * 9)),
            [(100, {}), (100, {})],
            [(200, {}), (100, {})],
            [(True, {})],
            [(100, {"BOOK": False})],
            [(100, {"BOOK": 1.0})],
            [(100, {"BOOK": 0})],
            [(100, {"<BOOK>": 1})],
            [(100, {"BOOK": 10**12})],
            [(100, {"book": 1}), (200, {"BOOK": 1})],
            [(100, {str(i): 1 for i in range(2001)})],
        ):
            for mode in MODES:
                with self.assertRaises(ValueError):
                    client.publish(mode, "Trial", tables)

    def test_untrusted_suffix_lengths_aliases_and_clock_forks(self):
        path = self.device()
        tables = sheets(HIGH, HIGH, LOW)
        self.start(path, "run", tables[:2])
        for times, rows in (
            ([100, 200, 300], [["BOOK", []]]),
            ([100, 200, 300], [["BOOK", [HIGH, HIGH, HIGH, LOW]]]),
            ([100, 200, 300], [["BOOK", [LOW]]]),
            (
                [100, 200, 300],
                [["BOOK", [HIGH, HIGH, LOW]], ["book", [HIGH, HIGH, LOW]]],
            ),
            (
                [100, 200, 300],
                [["BOOK", [HIGH, HIGH, LOW]], ["BOOK", [HIGH, HIGH, LOW]]],
            ),
            ([100, 210, 300], [["BOOK", [HIGH, HIGH, LOW]]]),
            ([100, 300], [["BOOK", [HIGH, LOW]]]),
            ([100, 100, 300], [["BOOK", [HIGH, HIGH, LOW]]]),
            ([100, 200, 300], [["BOOK", [HIGH, HIGH, False]]]),
            ([100, 200, 300], [["BOOK", [HIGH, HIGH, 99000.0]]]),
        ):
            raw = json.dumps(
                ["OfferWatch-Run-1", "Trial", times, rows], separators=(",", ":")
            ).encode("ascii")
            with self.subTest(times=times, rows=rows), self.assertRaises(ValueError):
                client.handle(path, "sync", 300, 300, raw)
        self.assertEqual(self.visit(path, "run", tables), review(300, 200))

    def test_disjoint_packet_and_declared_missing_prior_beat_backfill(self):
        path = self.device()
        self.start(path, "run", sheets(None))
        with self.assertRaises(ValueError):
            self.visit(path, "run", sheets(HIGH, LOW))
        self.assertEqual(self.visit(path, "run", sheets(None, HIGH)), reply("started"))
        tables = sheets(None, HIGH, HIGH, LOW, HIGH, LOW)
        self.assertEqual(self.visit(path, "run", tables[2:4]), reply("resumed"))
        self.assertEqual(self.visit(path, "run", tables[2:]), review(600, 500))

    def test_age_exactly_three_hours_and_one_second_after(self):
        for mode in MODES:
            for now in (10900, 10901):
                path = self.device(mode, str(now))
                self.start(path, mode, sheets(HIGH))
                self.assertEqual(
                    self.visit(path, mode, sheets(HIGH, LOW), now=now),
                    review(200, 100) if now == 10900 else reply("empty"),
                )

    def test_cannot_backdate_a_delayed_first_enrollment(self):
        for mode in MODES:
            path = self.device(mode)
            self.start(path, mode, sheets(None))
            self.assertEqual(
                self.visit(path, mode, sheets(None, HIGH), now=201), reply("started")
            )
            self.assertEqual(
                self.visit(path, mode, sheets(None, HIGH, LOW)), reply("empty")
            )

    def test_replay_cannot_move_device_clock_backwards(self):
        for mode in MODES:
            path = self.device(mode)
            self.start(path, mode, sheets(HIGH))
            self.assertEqual(
                self.visit(path, mode, sheets(HIGH), now=250), reply("replay")
            )
            with self.assertRaises(ValueError):
                self.visit(path, mode, sheets(HIGH, LOW), now=240)
            self.assertEqual(
                self.visit(path, mode, sheets(HIGH, LOW), now=250), review(200, 100)
            )

    def test_private_database_cannot_be_replaced_or_followed_by_alias(self):
        path = self.device()
        first = sheets(HIGH)
        self.start(path, "run", first)
        with self.assertRaises((FileExistsError, ValueError)):
            self.start(path, "run", sheets(LOW))
        alias = path.with_name("alias.db")
        alias.symlink_to(path)
        with self.assertRaises(ValueError):
            client.handle(alias, "withdraw")
        path.chmod(0o640)
        with self.assertRaises(ValueError):
            client.handle(path, "withdraw")
        path.chmod(0o600)
        self.assertEqual(self.visit(path, "run", sheets(HIGH, LOW)), review(200, 100))
        os.link(path, path.with_name("second.db"))
        with self.assertRaises(ValueError):
            client.handle(path, "withdraw")

    def test_current_price_equivalence_and_latest_strict_high(self):
        tables = sheets(LOW, HIGH, LOW, 105000, 101000, CAP, CAP)
        for mode in MODES:
            path = self.device(mode)
            self.assertEqual(self.start(path, mode, tables[:1]), reply("started"))
            expected = review(600, 500, CAP) if mode == "run" else reply("empty")
            self.assertEqual(self.visit(path, mode, tables[:6]), expected)
            self.assertEqual(self.visit(path, mode, tables[:6]), reply("replay"))
            self.assertEqual(self.visit(path, mode, tables), reply("empty"))

    def test_hidden_gap_suppresses_old_evidence_but_not_new_high(self):
        for mode in MODES:
            for high_after in (False, True):
                path = self.device(mode, str(high_after))
                tables = sheets(HIGH, None, HIGH if high_after else CAP, LOW)
                self.start(path, mode, tables[:1])
                # A current-only reader has no observation between visits.
                expected = (
                    review(400, 100)
                    if mode != "run"
                    else review(400, 300)
                    if high_after
                    else reply("empty")
                )
                self.assertEqual(self.visit(path, mode, tables), expected)

    def test_missing_seen_by_agent_requires_new_baseline(self):
        for mode in MODES:
            path = self.device(mode)
            tables = sheets(HIGH, None, HIGH, LOW, HIGH, CAP)
            self.start(path, mode, tables[:1])
            self.assertEqual(self.visit(path, mode, tables[:2]), reply("missing"))
            self.assertEqual(self.visit(path, mode, tables[:4]), reply("resumed"))
            self.assertEqual(self.visit(path, mode, tables[:5]), reply("empty"))
            self.assertEqual(self.visit(path, mode, tables), review(600, 500, CAP))

    def test_delayed_first_price_and_explicit_waiting_policy(self):
        tables = sheets(None, None, HIGH, LOW, HIGH, LOW)
        for mode in MODES:
            for wait in (True, False):
                path = self.device(mode, str(wait))
                initial = reply("waiting" if wait else "missed")
                self.assertEqual(self.start(path, mode, tables[:1], wait=wait), initial)
                self.assertEqual(self.visit(path, mode, tables[:2]), initial)
                self.assertEqual(
                    self.visit(path, mode, tables[:4]),
                    reply("started") if wait else initial,
                )
                self.assertEqual(
                    self.visit(path, mode, tables[:5]),
                    reply("empty") if wait else initial,
                )
                self.assertEqual(
                    self.visit(path, mode, tables),
                    review(600, 500) if wait else initial,
                )

    def test_public_rows_do_not_depend_on_private_cap(self):
        tables = sheets(110000, 105000, LOW)
        for mode in MODES:
            for cap in (98000, 100000, 105000, 110000):
                path = self.device(mode, str(cap))
                self.start(path, mode, tables[:1], cap=cap)
                self.assertEqual(
                    self.visit(path, mode, tables[:2]),
                    review(200, 100, 105000) if cap == 105000 else reply("empty"),
                )
                self.assertEqual(
                    self.visit(path, mode, tables),
                    review(300, 200) if cap == 100000 else reply("empty"),
                )

    def test_same_product_only_and_rolling_window(self):
        tables = sheets(*([LOW] * 9))
        tables[7][1]["PEN"] = HIGH
        for mode in MODES:
            path = self.device(mode)
            self.start(path, mode, tables[:7])
            self.assertEqual(self.visit(path, mode, tables[-8:]), reply("empty"))

    def test_withdrawal_and_expiry_dominate_activation(self):
        for mode in MODES:
            for waiting in (True, False):
                for withdraw in (True, False):
                    path = self.device(mode, f"{waiting}-{withdraw}")
                    tables = sheets(None if waiting else HIGH, LOW, HIGH, LOW)
                    self.start(path, mode, tables[:1], stop=200)
                    terminal = reply("withdrawn" if withdraw else "expired")
                    if withdraw:
                        self.assertEqual(client.handle(path, "withdraw"), terminal)
                    self.assertEqual(self.visit(path, mode, tables[:2]), terminal)
                    self.assertEqual(self.visit(path, mode, tables), terminal)

    def test_invalid_watch_cannot_leave_a_database(self):
        path = self.device()
        for changes in (
            {"wait": "yes"},
            {"wait": 1},
            {"stop": 100},
            {"stop": True},
            {"cap": 0},
            {"cap": True},
            {"sku": ""},
            {"series": "Other"},
            {"mode": "unknown"},
            {"extra": False},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.visit(path, "run", sheets(None), user=USER | changes)
            self.assertFalse(path.exists())

    def test_invalid_or_cross_mode_packets_cannot_advance_clock(self):
        for mode in MODES:
            path = self.device(mode)
            tables = sheets(HIGH, LOW)
            self.start(path, mode, tables[:1])
            packet = client.publish(mode, "Trial", tables)
            wrong_modes = [
                client.publish(other, "Trial", tables)
                for other in MODES
                if other != mode
            ]
            for raw in (
                b"",
                packet[:-1],
                packet + b" ",
                b"\xff",
                client.publish(mode, "Other", tables),
                *wrong_modes,
            ):
                with self.subTest(mode=mode, raw=raw), self.assertRaises(ValueError):
                    client.handle(path, "sync", 400, 200, raw)
            for now, at in ((100, 200), (200, 199), (True, 200)):
                with self.assertRaises(ValueError):
                    client.handle(path, "sync", now, at, packet)
            self.assertEqual(self.visit(path, mode, tables), review(200, 100))

    def test_clock_reversal_and_same_time_fork(self):
        for mode in MODES:
            path = self.device(mode)
            tables = sheets(LOW, HIGH, LOW)
            self.start(path, mode, tables[:2])
            for wrong in (
                tables[:1],
                sheets(LOW, CAP),
                [tables[0], (200, {"BOOK": HIGH, "PEN": HIGH})],
            ):
                with self.assertRaises(ValueError):
                    self.visit(path, mode, wrong, now=300)
            self.assertEqual(self.visit(path, mode, tables), review(300, 200))
            with self.assertRaises(ValueError):
                self.visit(path, mode, tables[:2], now=500)
            self.assertEqual(self.visit(path, mode, tables), reply("replay"))

    def test_cannot_revise_overlapping_price_to_create_evidence(self):
        path = self.device()
        self.start(path, "run", sheets(LOW, LOW))
        with self.assertRaises(ValueError):
            self.visit(path, "run", sheets(LOW, HIGH, LOW))
        self.assertEqual(self.visit(path, "run", sheets(LOW, LOW, LOW)), reply("empty"))

    def test_failed_commit_can_be_retried_without_losing_review(self):
        path = self.device()
        self.start(path, "run", sheets(HIGH))
        connect = sqlite3.connect

        def deny_commit(*args, **kwargs):
            db = connect(*args, **kwargs)
            db.set_authorizer(
                lambda op, name, *_: (
                    sqlite3.SQLITE_DENY
                    if op == sqlite3.SQLITE_TRANSACTION and name == "COMMIT"
                    else sqlite3.SQLITE_OK
                )
            )
            return db

        with (
            patch.object(sqlite3, "connect", deny_commit),
            self.assertRaises(sqlite3.Error),
        ):
            self.visit(path, "run", sheets(HIGH, LOW))
        self.assertEqual(self.visit(path, "run", sheets(HIGH, LOW)), review(200, 100))
        self.assertEqual(self.visit(path, "run", sheets(HIGH, LOW)), reply("replay"))

    def test_simultaneous_readers_consume_one_candidate(self):
        with ThreadPoolExecutor(4) as pool:
            for mode in MODES:
                path = self.device(mode)
                self.start(path, mode, sheets(HIGH))
                futures = [
                    pool.submit(self.visit, path, mode, sheets(HIGH, LOW))
                    for _ in range(8)
                ]
                self.assertCountEqual(
                    [future.result() for future in futures],
                    [review(200, 100)] + [reply("replay")] * 7,
                )
