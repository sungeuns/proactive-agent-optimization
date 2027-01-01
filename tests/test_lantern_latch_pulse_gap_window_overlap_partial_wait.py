"""Deferred enrollment starts on first receipt, never on backfilled prices."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tests.test_lantern_latch_pulse_gap_window_overlap_partial import (
    BOOK,
    LEDGER,
    PEN,
    sheet,
    status,
)
from tools import lantern_latch_pulse_gap_window_overlap_partial as partial
from tools import lantern_latch_pulse_gap_window_overlap_partial_wait as wait
from tools.lantern_latch_pulse_gap_window_overlap_watch import view


class Deferred(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name).resolve() / "deferred.db"

    def init(self, users, omit=("BOOK",)):
        return wait.handle(self.db, "init", 200, 200, sheet(2, omit), users)

    def sync(self, index, omit=(), *, now=None, **kwargs):
        at = index * 100
        return wait.handle(self.db, "sync", now or at, at, sheet(index, omit, **kwargs))

    def take(self, index, keys=None, now=None):
        at = index * 100
        return wait.handle(self.db, "take", now or at, at, keys=keys)

    def test_first_low_establishes_baseline_and_sibling_keeps_working(self):
        got = self.init({"book": BOOK, "pen": PEN})
        self.assertEqual(
            got, {"book": status("waiting", 2), "pen": view("started", through=200)}
        )
        self.assertEqual(self.sync(2, {"BOOK"})["book"], status("waiting", 2))
        self.assertEqual(self.take(2), {"book": view("waiting"), "pen": view("empty")})
        # Never count the 120 -> 99 crossing that appears in the first receipt.
        self.assertEqual(self.sync(3)["book"], status("started", 3))
        self.assertEqual(self.sync(3)["book"], status("replay", 3))
        self.assertEqual(self.take(3)["book"], view("empty"))
        ledger = LEDGER | {"BOOK": [99, 120, 99, 99, 99, 105, 99]}
        self.assertEqual(self.sync(4, ledger=ledger)["book"], status("advanced", 4))
        self.assertEqual(
            self.take(4),
            {
                "book": view("empty"),
                "pen": view("review", observed=400, over_at=300, total=99),
            },
        )
        self.sync(7, ledger=ledger)
        self.assertEqual(
            self.take(7)["book"], view("review", observed=700, over_at=600, total=99)
        )

    def test_multiple_limits_start_with_exact_sku_and_first_fresh_high_counts(self):
        users = {"one": BOOK, "wide": BOOK | {"cap": 101}}
        self.assertEqual(self.init(users), dict.fromkeys(users, status("waiting", 2)))
        # An unrelated spelling cannot satisfy a private watch.
        other = LEDGER | {"book": LEDGER["BOOK"]}
        self.assertEqual(
            self.sync(3, {"BOOK"}, ledger=other),
            dict.fromkeys(users, status("waiting", 3)),
        )
        self.assertEqual(self.take(3), dict.fromkeys(users, view("waiting")))
        self.assertEqual(self.sync(4), dict.fromkeys(users, status("started", 4)))
        self.sync(5)
        self.assertEqual(
            self.take(5),
            {
                "one": view("review", observed=500, over_at=400, total=99),
                "wide": view("empty"),
            },
        )
        self.assertEqual(self.take(5), dict.fromkeys(users, view("empty")))

    def test_late_first_receipt_cannot_backdate_enrollment_to_observation(self):
        self.init({"book": BOOK})
        self.assertEqual(self.sync(4, now=450)["book"], status("started", 4))
        self.assertEqual(self.sync(5)["book"], status("advanced", 5))
        self.assertEqual(self.take(5)["book"], view("empty"))
        self.assertEqual(self.sync(7)["book"], status("advanced", 7, True))
        self.assertEqual(self.take(7)["book"]["over_at"], 600)

    def test_started_then_missing_cancels_pending_and_returns_as_resumed(self):
        self.init({"book": BOOK})
        self.sync(4)
        self.assertEqual(self.sync(5)["book"], status("advanced", 5, True))
        self.assertEqual(self.sync(6, {"BOOK"})["book"], status("missing", 6))
        self.assertEqual(self.take(6)["book"], view("missing"))
        self.assertEqual(self.sync(7)["book"], status("resumed", 7))
        self.assertEqual(self.take(7)["book"], view("empty"))
        self.assertEqual(self.sync(9)["book"], status("advanced", 9, True))

    def test_gap_closes_started_watches_only_and_never_registers_them_again(self):
        users = {"book": BOOK, "pen": PEN, "tea": BOOK | {"sku": "TEA"}}
        self.init(users, {"BOOK", "TEA"})
        # An entirely new time range. BOOK can enroll now, TEA later.
        got = self.sync(4, {"TEA"}, start=3)
        self.assertEqual(
            got,
            {
                "book": status("started", 4),
                "pen": view("gap"),
                "tea": status("waiting", 4),
            },
        )
        got = self.sync(5, start=3)
        self.assertEqual(got["tea"], status("started", 5))
        self.assertEqual(got["book"], status("advanced", 5, True))
        self.assertEqual(got["pen"], view("gap"))
        self.sync(6, {"BOOK"}, start=4)
        self.assertEqual(self.sync(8, start=7), dict.fromkeys(users, view("gap")))
        self.assertEqual(self.sync(9, start=7), dict.fromkeys(users, view("gap")))
        self.assertEqual(self.take(9), dict.fromkeys(users, view("gap")))

    def test_expiration_on_take_or_first_appearance_and_withdrawal_are_terminal(self):
        users = {
            "early": BOOK | {"stop": 250},
            "on_time": BOOK | {"stop": 300},
            "off": BOOK,
            "later": BOOK,
            "pen": PEN | {"stop": 400},
        }
        self.init(users)
        self.assertEqual(self.take(2, ["early"], now=250), {"early": view("expired")})
        self.assertEqual(
            wait.handle(self.db, "withdraw", keys=["off"]), {"off": view("withdrawn")}
        )
        got = self.sync(3)
        self.assertEqual(got["on_time"], view("expired"))
        self.assertEqual(got["later"], status("started", 3))
        self.sync(5)
        wait.handle(self.db, "withdraw", keys=["later"])
        result = {
            k: view("expired" if k in ("early", "on_time", "pen") else "withdrawn")
            for k in users
        }
        self.assertEqual(self.sync(7), result)
        self.assertEqual(self.take(7), result)

    def test_all_waiting_still_enforce_clock_packet_and_series(self):
        self.init({"book": BOOK})
        self.sync(3, {"BOOK"})
        absent = sheet(4, {"BOOK"})
        for at, raw in (
            (300, sheet(3)),
            (200, sheet(2)),
            (400, b""),
            (400, absent + b" "),
            (400, sheet(4, LEDGER)),
            (400, absent.replace(b"Coast", b"Other")),
            (400, absent.replace(b"300", b"310")),
            (400, sheet(3)),
        ):
            with self.subTest(at=at, raw=raw), self.assertRaises(ValueError):
                wait.handle(self.db, "sync", 500, at, raw)
        with self.assertRaises(ValueError):
            self.take(2, now=300)
        self.assertEqual(self.take(3, now=450), {"book": view("waiting")})
        with self.assertRaises(ValueError):
            self.sync(4)
        self.assertEqual(self.sync(4, now=450)["book"], status("started", 4))

    def test_sibling_fork_does_not_activate_a_waiting_watch(self):
        self.init({"book": BOOK, "pen": PEN})
        self.sync(3, {"BOOK"})
        changed = LEDGER | {"PEN": [99, 99, 109, 99]}
        with self.assertRaises(ValueError):
            self.sync(4, ledger=changed)
        self.assertEqual(self.take(3)["book"], view("waiting"))
        self.assertEqual(self.sync(4)["book"], status("started", 4))
        # The newly enrolled watch also becomes responsible for its own history.
        with self.assertRaises(ValueError):
            self.sync(5, ledger=LEDGER | {"BOOK": [99, 120, 99, 102, 99]})
        self.assertEqual(self.take(4)["pen"]["status"], "review")

    def test_deferred_enrollment_rejects_invalid_users_before_publication(self):
        for fields in (
            {"sku": ""},
            {"sku": "bad sku"},
            {"sku": "x" * 51},
            {"sku": 1},
            {"series": "Other"},
            {"stop": 200},
            {"stop": False},
            {"cap": 0},
            {"cap": True},
            {"cap": 10**12},
            {"other": "extra"},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.init({"present": PEN, "invalid": BOOK | fields})
            self.assertFalse(self.db.exists())
        for users in (
            None,
            {},
            {"": BOOK},
            {"bad key": BOOK},
            {"x": {}},
            {str(i): BOOK for i in range(2001)},
        ):
            with self.assertRaises(ValueError):
                self.init(users)
            self.assertFalse(self.db.exists())

    def test_existing_databases_are_neither_replaced_nor_interchangeable(self):
        self.init({"book": BOOK})
        with self.assertRaises((FileExistsError, ValueError)):
            self.init({"pen": PEN})
        with self.assertRaises(ValueError):
            wait.handle(
                self.db, "join", 200, 200, sheet(2, {"BOOK"}), users={"pen": PEN}
            )
        with self.assertRaises((ValueError, sqlite3.Error)):
            partial.handle(self.db, "take", 200, 200)
        self.assertEqual(self.take(2), {"book": view("waiting")})
        other = self.db.with_name("partial.db")
        partial.handle(other, "init", 200, 200, sheet(2), users={"book": BOOK})
        with self.assertRaises((ValueError, sqlite3.Error)):
            wait.handle(other, "sync", 300, 300, sheet(3))
        self.assertEqual(
            partial.handle(other, "take", 200, 200), {"book": view("empty")}
        )

    def test_cli_duplicate_tag_or_duplicate_limit_cannot_silently_replace_consent(self):
        settings = self.db.with_name("watches.json")

        def init(raw):
            settings.write_text(raw, encoding="utf-8")
            return subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    wait.__name__,
                    "init",
                    str(self.db),
                    str(settings),
                    "200",
                    "200",
                ],
                input=sheet(2, {"BOOK"}),
                capture_output=True,
                check=False,
                cwd=Path(__file__).resolve().parents[1],
                timeout=10,
            )

        user = json.dumps(BOOK)
        for raw in (
            '{"a":' + user + ',"a":' + json.dumps(PEN) + "}",
            '{"a":{"cap":1,' + user[1:] + "}",
        ):
            result = init(raw)
            self.assertEqual(
                (result.returncode, result.stdout, result.stderr), (2, b"", b"hold\n")
            )
            self.assertFalse(self.db.exists())
        result = init(json.dumps({"a": BOOK}))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), {"a": status("waiting", 2)})

    def test_bad_selection_does_not_withdraw_or_consume_any_ticket(self):
        self.init({"book": BOOK, "pen": PEN}, {"PEN"})
        self.sync(3, {"PEN"})
        for keys in (
            [],
            ["book", "book"],
            ["pen", "pen"],
            ["pen", "unknown"],
            ["book", "unknown"],
            "book",
        ):
            with self.assertRaises(ValueError):
                self.take(3, keys)
            with self.assertRaises(ValueError):
                wait.handle(self.db, "withdraw", keys=keys)
        self.assertEqual(
            self.take(3),
            {
                "book": view("review", observed=300, over_at=200, total=99),
                "pen": view("waiting"),
            },
        )

    def test_failed_commit_rolls_back_first_enrollment_and_clock(self):
        self.init({"book": BOOK})
        connect = sqlite3.connect

        def fail(*args, **kwargs):
            db = connect(*args, **kwargs)
            db.set_authorizer(
                lambda action, name, *_: (
                    sqlite3.SQLITE_DENY
                    if action == sqlite3.SQLITE_TRANSACTION and name == "COMMIT"
                    else sqlite3.SQLITE_OK
                )
            )
            return db

        with patch.object(sqlite3, "connect", fail), self.assertRaises(sqlite3.Error):
            self.sync(3)
        self.assertEqual(self.take(2), {"book": view("waiting")})
        self.assertEqual(self.sync(3)["book"], status("started", 3))

    def test_concurrent_first_appearance_starts_once_and_one_review_survives(self):
        self.init({"book": BOOK})
        with ThreadPoolExecutor(4) as pool:
            got = list(pool.map(self.sync, [4] * 4))
            self.assertCountEqual(
                [row["book"]["status"] for row in got], ["started"] + ["replay"] * 3
            )
            self.sync(5)
            got = list(pool.map(self.take, [5] * 4))
        self.assertCountEqual(
            [row["book"]["status"] for row in got], ["review"] + ["empty"] * 3
        )
