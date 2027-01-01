"""An omitted SKU can suspend its own watch without manufacturing a crossing."""

import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_window_overlap_batch as strict
from tools import lantern_latch_pulse_gap_window_overlap_partial as p
from tools import lantern_latch_pulse_gap_window_overlap_watch as w

BOOK = {"series": "Coast", "sku": "BOOK", "cap": 100, "stop": 20000}
PEN = BOOK | {"sku": "PEN"}
LEDGER = {
    "BOOK": [99, 120, 99, 101, 99, 105, 99, 111, 99, 97],
    "PEN": [99, 99, 110, 99, 99, 99, 99, 99, 99, 99],
    "TEA": [90] * 10,
}


def sheet(end, omit=(), start=1, ledger=LEDGER):
    """Build visible suffix records directly from the uncompressed observations."""
    times = [100 * t for t in range(start, end + 1)]
    rows = []
    for sku, values in sorted(ledger.items()):
        if sku in omit:
            continue
        prices = values[start - 1 : end]
        points = [
            [i, v] for i, v in enumerate(prices) if all(a < v for a in prices[i + 1 :])
        ]
        rows.append([sku, points])
    return w.encode(["OfferWatch-Trail-1", "Coast", times, rows])


def status(name, index, pending=False):
    return w.view(name, through=index * 100, pending=pending)


class Partial(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name).resolve() / "private.db"

    def initial(self, users=None, index=2):
        users = users or {"book": BOOK, "pen": PEN}
        t = index * 100
        got = p.handle(self.db, "init", t, t, sheet(index), users=users)
        self.assertEqual(got, dict.fromkeys(users, w.view("started", through=t)))

    def sync(self, index, omit=(), **kwargs):
        t = index * 100
        return p.handle(self.db, "sync", t, t, sheet(index, omit, **kwargs))

    def take(self, index, keys=None):
        return p.handle(self.db, "take", index * 100, index * 100, keys=keys)

    def test_missing_cancels_pending_without_losing_sibling_or_reissuing(self):
        self.initial()
        self.assertEqual(self.sync(3)["book"], status("advanced", 3, True))
        for action in ("advanced", "replay"):
            self.assertEqual(
                self.sync(4, {"BOOK"}),
                {"book": status("missing", 4), "pen": status(action, 4, True)},
            )
        with self.assertRaises(ValueError):
            p.handle(self.db, "take", 400, 300, keys=["book"])
        self.assertEqual(
            self.take(4),
            {
                "book": w.view("missing"),
                "pen": w.view("review", observed=400, over_at=300, total=99),
            },
        )
        self.assertEqual(
            self.take(4), {"book": w.view("missing"), "pen": w.view("empty")}
        )
        # The returning packet backfills a high at the omitted instant. It cannot
        # reactivate either the pending t=300 review or a phantom t=400 crossing.
        self.assertEqual(self.sync(5)["book"], status("resumed", 5))
        self.assertEqual(self.sync(5)["book"], status("replay", 5))
        self.assertEqual(self.take(5), dict.fromkeys(("book", "pen"), w.view("empty")))
        self.assertEqual(self.sync(7)["book"], status("advanced", 7, True))
        self.assertEqual(
            self.take(7, ["book"]),
            {"book": w.view("review", observed=700, over_at=600, total=99)},
        )
        self.assertEqual(self.sync(7)["book"], status("replay", 7))
        self.assertEqual(self.take(7)["book"], w.view("empty"))

    def test_no_second_ticket_from_consumed_sale_or_backfill_after_omission(self):
        self.initial({"book": BOOK})
        self.sync(3)
        self.assertEqual(self.take(3)["book"]["status"], "review")
        self.sync(4, {"BOOK"})
        # t=600 is later than the omission but still before the first fresh baseline.
        self.assertEqual(self.sync(7)["book"], status("resumed", 7))
        self.assertEqual(self.take(7)["book"], w.view("empty"))
        prices = LEDGER | {"BOOK": [*LEDGER["BOOK"][:7], 99, 111, 97]}
        self.assertEqual(self.sync(8, ledger=prices)["book"], status("advanced", 8))
        self.assertEqual(self.take(8)["book"], w.view("empty"))
        self.sync(10, ledger=prices)
        self.assertEqual(
            self.take(10)["book"],
            w.view("review", observed=1000, over_at=900, total=97),
        )

    def test_rolling_omission_rebaselines_even_when_last_valid_stamp_rolled_out(self):
        self.initial({"book": BOOK, "wide": BOOK | {"cap": 105}, "pen": PEN}, index=3)
        # A missing source row at t=400 invalidates every 3-sheet window with t=400.
        for index in (4, 5, 6):
            got = self.sync(index, {"BOOK"}, start=index - 2)
            self.assertEqual(got["book"], got["wide"])
            self.assertEqual(got["book"], status("missing", index))
            self.assertEqual(self.take(index, ["wide"])["wide"], w.view("missing"))
        self.assertEqual(
            self.take(6, ["pen"])["pen"],
            w.view("review", observed=600, over_at=300, total=99),
        )
        prices = LEDGER | {"BOOK": [*LEDGER["BOOK"][:6], 105, 100, 100, 99]}
        got = self.sync(7, start=5, ledger=prices)
        for tag in ("book", "wide"):
            self.assertEqual(got[tag], status("resumed", 7))
            self.assertEqual(self.take(7, [tag])[tag], w.view("empty"))
        self.sync(8, start=6, ledger=prices)
        got = self.take(8)
        self.assertEqual(
            got["book"], w.view("review", observed=800, over_at=700, total=100)
        )
        self.assertEqual(got["wide"], w.view("empty"))

    def test_expiry_withdrawal_and_missing_have_distinct_lifetimes(self):
        self.initial(
            {
                "short": BOOK | {"stop": 300},
                "later": BOOK | {"stop": 400},
                "off": BOOK,
                "active": BOOK,
            }
        )
        got = self.sync(3, {"BOOK"})
        self.assertEqual(got["short"], w.view("expired"))
        self.assertEqual(got["later"], status("missing", 3))
        self.assertEqual(
            p.handle(self.db, "withdraw", keys=["off"]), {"off": w.view("withdrawn")}
        )
        got = self.sync(4, {"BOOK"})
        self.assertEqual(got["later"], w.view("expired"))
        self.assertEqual(got["off"], w.view("withdrawn"))
        self.assertEqual(self.sync(5)["active"], status("resumed", 5))
        self.sync(7)
        got = self.take(7)
        self.assertEqual(
            [got[k]["status"] for k in ("short", "later", "off", "active")],
            ["expired", "expired", "withdrawn", "review"],
        )

    def test_time_fork_and_invalid_packets_rejected_even_if_all_watches_absent(self):
        self.initial()
        omitted = {"BOOK", "PEN"}
        absent = sheet(3, omitted)
        self.assertEqual(
            self.sync(3, omitted), dict.fromkeys(("book", "pen"), status("missing", 3))
        )
        for at, body in (
            (400, sheet(4, omitted).replace(b"300", b"310")),
            (400, sheet(4, omitted).replace(b"200,", b"")),
            (400, sheet(4, LEDGER)),
            (400, sheet(4, omitted).replace(b"Coast", b"Other")),
            (400, sheet(4, omitted) + b" "),
            (400, sheet(4, omitted).replace(b"90", b"false")),
            (300, sheet(3)),
            (300, absent.replace(b"90", b"91")),
            (200, sheet(2)),
            (400, absent),
        ):
            with self.subTest(at=at, body=body), self.assertRaises(ValueError):
                p.handle(self.db, "sync", 500, at, body)
        self.assertEqual(self.sync(3, omitted)["book"], status("missing", 3))
        self.assertEqual(self.sync(4)["pen"], status("resumed", 4))

    def test_returning_sku_must_match_last_visible_peak_if_still_covered(self):
        self.initial()
        self.sync(3, {"BOOK"})
        # This is internally canonical and extends the common clock but rewrites
        # t=200, a still-visible high from before BOOK disappeared.
        changed = LEDGER | {"BOOK": [99, 119, *LEDGER["BOOK"][2:]]}
        with self.assertRaises(ValueError):
            self.sync(4, ledger=changed)
        self.assertEqual(self.take(3)["book"], w.view("missing"))
        self.assertEqual(self.sync(4)["book"], status("resumed", 4))
        self.assertEqual(
            self.take(4)["pen"], w.view("review", observed=400, over_at=300, total=99)
        )

    def test_dominating_peak_on_return_and_exact_sku_matching(self):
        self.initial()
        # The public reader permits this spelling in a packet without BOOK,
        # but a private watch must not silently change the identity it follows.
        # Keep canonical row order after changing case.
        doc = w.merchant.parse(sheet(3))
        doc[-1][0][0] = "book"
        doc[-1].sort()
        different = w.encode(doc)
        got = p.handle(self.db, "sync", 300, 300, different)
        self.assertEqual(got["book"], status("missing", 3))
        # A new peak tied with t=200 removes that old peak. The visible
        # intersection must permit the supersession and rebaseline at t=400.
        prices = LEDGER | {"BOOK": [99, 120, 99, 120, 99]}
        self.assertEqual(self.sync(4, ledger=prices)["book"], status("resumed", 4))
        self.assertEqual(self.take(4, ["book"])["book"], w.view("empty"))
        self.sync(5, ledger=prices)
        self.assertEqual(
            self.take(5, ["book"])["book"],
            w.view("review", observed=500, over_at=400, total=99),
        )

    def test_missing_cannot_override_visible_fork_on_another_watch(self):
        self.initial()
        self.sync(3)
        changed = LEDGER | {"PEN": [99, 99, 105, 99]}
        with self.assertRaises(ValueError):
            self.sync(4, {"BOOK"}, ledger=changed)
        self.assertEqual(
            self.take(3, ["book"])["book"],
            w.view("review", observed=300, over_at=200, total=99),
        )
        self.assertEqual(self.sync(4, {"BOOK"})["book"], status("missing", 4))

    def test_global_gap_closes_both_present_and_missing_watches(self):
        self.initial()
        self.sync(3, {"BOOK"})
        self.assertEqual(
            self.sync(6, {"PEN"}, start=4),
            dict.fromkeys(("book", "pen"), w.view("gap")),
        )
        self.assertEqual(
            self.sync(7, start=4), dict.fromkeys(("book", "pen"), w.view("gap"))
        )
        self.assertEqual(self.take(7), dict.fromkeys(("book", "pen"), w.view("gap")))

    def test_partial_reads_do_not_relax_registration_or_migrate_existing_db(self):
        with self.assertRaises(ValueError):
            p.handle(
                self.db,
                "init",
                200,
                200,
                sheet(2, {"BOOK"}),
                users={"a": BOOK, "p": PEN},
            )
        self.assertFalse(self.db.exists())
        self.initial()
        self.sync(3, {"BOOK"})
        with self.assertRaises(ValueError):
            p.handle(
                self.db,
                "join",
                300,
                300,
                sheet(3, {"BOOK"}),
                users={"late": BOOK, "ok": PEN},
            )
        self.assertEqual(
            p.handle(self.db, "join", 300, 300, sheet(3, {"BOOK"}), users={"ok": PEN}),
            {"ok": w.view("started", through=300)},
        )
        other = self.db.with_name("strict.db")
        strict.handle(other, "init", 200, 200, sheet(2), users={"a": BOOK})
        with self.assertRaises((ValueError, sqlite3.Error)):
            p.handle(other, "sync", 300, 300, sheet(3))
        with self.assertRaises((ValueError, sqlite3.Error)):
            strict.handle(self.db, "take", 300, 300)
        self.assertEqual(
            strict.handle(other, "sync", 300, 300, sheet(3))["a"],
            status("advanced", 3, True),
        )

    def test_failed_commit_preserves_old_pending_and_refuses_partial_advance(self):
        self.initial()
        self.sync(3)
        connect = sqlite3.connect
        rejected = []

        def authorizer(action, name, *_):
            if action == sqlite3.SQLITE_TRANSACTION and name == "COMMIT":
                rejected.append(name)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        def fail(*args, **kwargs):
            db = connect(*args, **kwargs)
            db.set_authorizer(authorizer)
            return db

        with (
            patch.object(sqlite3, "connect", fail),
            self.assertRaises((sqlite3.Error, ValueError)),
        ):
            self.sync(4, {"BOOK"})
        self.assertEqual(rejected, ["COMMIT"])
        # Rollback restored both the prior clock and the unsent review.
        self.assertEqual(
            self.take(3),
            {
                "book": w.view("review", observed=300, over_at=200, total=99),
                "pen": w.view("empty"),
            },
        )
        self.assertEqual(self.sync(4, {"BOOK"})["pen"], status("advanced", 4, True))

    def test_concurrent_take_preserves_omission_and_consumes_sibling_once(self):
        self.initial()
        self.sync(3)
        self.sync(4, {"BOOK"})
        with ThreadPoolExecutor(4) as pool:
            got = list(pool.map(self.take, [4] * 8))
        self.assertTrue(all(row["book"] == w.view("missing") for row in got))
        self.assertEqual(
            sorted(row["pen"]["status"] for row in got), ["empty"] * 7 + ["review"]
        )
