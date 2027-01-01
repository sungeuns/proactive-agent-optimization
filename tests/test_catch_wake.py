import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import product
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from optional.catch_kit import finish_app, wake_app
from tools import offerwatch_catch_wake as wake
from tools import offerwatch_catch_wake_client as wire

f = wake.device


def raw(prices, first=100, series="Store"):
    rows = [
        [first + i, {"BOOK": p} if p else {"PEN": 2000}] for i, p in enumerate(prices)
    ]
    return b"".join(
        f.ring.pages.publish(series, rows[max(0, i - 1) : i + 1]) + b"\n"
        for i in range(len(rows))
    )


def sample(*prices):
    return wake.Snapshot("Store", 99 + len(prices), raw(prices))


class Wake(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = self.root / "device.db"
        self.file = self.root / "public.jsonl"
        self.watch = {"series": "Store", "sku": "BOOK", "cap": 100000, "stop": 99999}
        f.handle(self.db, ["arm", 99999], self.watch)

    def consume(self, *prices, now=None):
        clock = (99 + len(prices)) * 1000 + 78 if now is None else now
        return wake.consume(self.db, sample(*prices), lambda: clock)["status"]

    def state(self):
        with closing(sqlite3.connect(self.db)) as db:
            return json.loads(db.execute("SELECT state FROM device").fetchone()[0])

    def test_reconnect_restores_crossing_for_existing_watch_only(self):
        self.assertEqual(self.consume(99000), "waiting")
        self.assertEqual(self.consume(99000, 120000, 99000), "fetch")
        self.assertEqual(self.consume(99000, 120000, 99000), "claimed")
        late = self.root / "late.db"
        f.handle(late, ["arm", 101050], self.watch)
        self.assertEqual(
            wake.consume(late, sample(99000, 120000, 99000), lambda: 102078),
            f.view("waiting"),
        )

    def test_delayed_first_listing_and_missing_paths(self):
        self.assertEqual(self.consume(None), "waiting")
        self.assertEqual(self.consume(None, 120000, 99000), "fetch")
        late = f.step(None, ["arm", 101001], self.watch)[0]
        self.assertEqual(
            wake.advance(late, sample(None, 120000, 99000), 102001)[1],
            f.view("waiting"),
        )
        enrolled = f.step(None, ["arm", 99999], self.watch)[0]
        for prices in product((None, 120000, 100000), repeat=5):
            high = max((i for i, p in enumerate(prices) if p == 120000), default=-1)
            ready = 0 <= high < 4 and all(p == 100000 for p in prices[high + 1 :])
            snapshot = sample(*prices)
            for cut in (0, 1, 3, 4):
                state = enrolled
                if cut:
                    state, _ = wake.advance(
                        enrolled, sample(*prices[:cut]), (99 + cut) * 1000 + 100
                    )
                    f.pack(state)
                state, result = wake.advance(state, snapshot, 104100)
                f.pack(state)
                self.assertEqual(
                    result, f.view("ready" if ready else "waiting"), (prices, cut)
                )

    def test_earlier_drop_cannot_wake_on_later_high_or_missing(self):
        self.assertEqual(self.consume(120000, 99000, 130000), "waiting")
        self.assertEqual(self.consume(120000, 99000, 130000, None, 99000), "waiting")
        self.assertEqual(
            self.consume(120000, 99000, 130000, None, 99000, 120000, 100000), "fetch"
        )

    def test_preexisting_over_cap_never_counts_backwards(self):
        self.assertEqual(self.consume(90000), "waiting")
        late = self.root / "other.db"
        f.handle(late, ["arm", 100100], self.watch)
        self.assertEqual(
            wake.consume(late, sample(120000, 99000), lambda: 101070), f.view("waiting")
        )

    def test_millisecond_deadline_saves_quota(self):
        self.assertEqual(self.consume(120000, 99000, now=102370), "too_late")
        self.assertIsNone(self.state()["active"]["claimed"])
        self.assertEqual(self.consume(120000, 99000, 98000, now=103369), "fetch")

    def test_stale_evidence_and_expiry(self):
        self.assertEqual(self.consume(120000, 99000, now=11000000), "waiting")
        self.assertEqual(self.consume(120000, 99000, now=99999000), "expired")

    def test_changed_prefix_is_terminal_across_server_restart(self):
        self.assertEqual(self.consume(120000, 115000), "waiting")
        self.assertEqual(self.consume(120001, 115000, 99000), "conflict")
        self.assertEqual(self.state(), {"closed": "conflict"})
        self.assertEqual(self.consume(120000, 115000, 99000), "conflict")

    def test_shortened_prefix_is_terminal(self):
        self.assertEqual(self.consume(110000, 120000), "waiting")
        self.assertEqual(self.consume(110000, now=102000), "conflict")

    def test_wrong_series_rollback_and_partial_input_do_not_spend(self):
        self.consume(120000)
        original = self.state()
        for action in (
            lambda: self.consume(120000, 99000, now=100001),
            lambda: wake.consume(
                self.db,
                wake.Snapshot("Other", 101, raw([120000, 99000], series="Other")),
                lambda: 101010,
            ),
            lambda: wake.Snapshot("Store", 100, raw([120000])[:-1]),
        ):
            with self.assertRaises(ValueError):
                action()
        self.assertEqual(self.state(), original)

    def test_single_use_under_simultaneous_recovery(self):
        self.consume(99000)
        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses = list(
                pool.map(lambda _: self.consume(99000, 120000, 99000), range(16))
            )
        self.assertEqual(statuses.count("fetch"), 1)
        self.assertEqual(statuses.count("claimed"), 15)
        self.assertEqual(f.handle(self.db, ["withdraw"]), f.view("withdrawn"))
        self.assertEqual(self.consume(99000, 120000, 99000), "withdrawn")

    def test_verified_offer_remains_bound_to_checkout_owner(self):
        self.assertEqual(self.consume(120000, 99000), "fetch")
        request = f.handle(
            self.db,
            ["verify", 101100, 101040, 110000, True, raw([120000, 99000]).decode()],
        )
        self.assertEqual(request["status"], "checkout")
        self.assertEqual(self.state()["request"], request["request"])
        self.assertEqual(self.consume(120000, 99000, 125000), "changed")
        self.assertEqual(self.state(), {"closed": "changed"})

    def test_pending_reconnect_cannot_rely_on_the_last_row_alone(self):
        self.assertEqual(self.consume(120000, 99000), "fetch")
        original = raw([120000, 99000])
        request = f.handle(
            self.db, ["verify", 101100, 101040, 110000, True, original.decode()]
        )
        self.assertEqual(request["status"], "checkout")
        self.assertEqual(
            original.splitlines()[-1], raw([98000, 99000]).splitlines()[-1]
        )
        self.assertEqual(
            wake.advance(self.state(), sample(120000, 99000), 101200),
            f.close("changed"),
        )
        self.assertEqual(self.consume(98000, 99000, now=101200), "changed")
        self.assertEqual(f.handle(self.db, ["finish", 101300, {}]), f.view("changed"))

    def test_claimed_watch_cannot_ignore_a_new_or_rewritten_publication(self):
        self.assertEqual(self.consume(120000, 99000), "fetch")
        self.assertEqual(
            wake.advance(self.state(), sample(98000, 99000), 101200),
            f.close("conflict"),
        )
        self.assertEqual(self.consume(120000, 99000, 130000), "changed")
        stale = raw([120000, 99000]).decode()
        self.assertEqual(
            f.handle(self.db, ["verify", 102010, 101040, 110000, True, stale]),
            f.view("changed"),
        )

    def test_bad_config_and_repeated_db(self):
        for files in ([], [self.file], [self.db, self.db], [self.db] * 129):
            with self.assertRaises(ValueError):
                wake.listen("Store", self.file, 1, files)
        self.db.chmod(0o640)
        with self.assertRaises(ValueError):
            self.consume(99000)

    def test_atomic_writer_rejects_same_second_and_bad_totals(self):
        def post(now, prices):
            with patch.object(wake, "millis", return_value=now):
                return wake.post("Store", self.file, prices)

        self.assertEqual(post(100100, {"BOOK": 120000})["observed_ms"], 100100)
        for now, prices in (
            (100999, {"BOOK": 1}),
            (101000, {"BOOK": True}),
            (101000, {"BOOK": 0}),
            (99999, {}),
        ):
            with self.assertRaises(ValueError):
                post(now, prices)
        self.assertEqual(self.file.read_bytes(), raw([120000]))
        post(101000, {"PEN": 2000})
        self.assertEqual(self.file.read_bytes(), raw([120000, None]))
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)

    def test_symlink_does_not_replace_target(self):
        self.file.write_bytes(raw([120000]))
        link = self.root / "link"
        link.symlink_to(self.file)
        with self.assertRaises(ValueError):
            wake.post("Store", link, {"BOOK": 99000})
        self.assertEqual(self.file.read_bytes(), raw([120000]))

    def test_mcp_rejects_inconsistent_pair(self):
        client = wire.Client(None, "Store")
        journal = raw([99000])
        meta = f.encode(wake.source.metadata(journal, "Store")).decode()
        with (
            patch.object(
                client, "read", side_effect=[meta, journal.decode(), meta + " "]
            ),
            self.assertRaises(wire.Refresh),
        ):
            client.pair(10)
        with (
            patch.object(client, "read", side_effect=[meta, raw([99999]).decode()]),
            self.assertRaises(ValueError),
        ):
            client.pair(10)
        with patch.object(client, "read", return_value=meta) as read:
            self.assertIsNone(client.pair(10, meta))
            read.assert_called_once()

    def test_subscribed_data_cannot_supply_claim_or_product(self):
        client = wire.Client(None, "Store")
        with self.assertRaises(ValueError):
            client.notice(
                wire.NOTICE | {"params": {"uri": wake.source.LATEST, "status": "fetch"}}
            )
        self.assertFalse(client.dirty)
        client.notice(wire.NOTICE)
        self.assertTrue(client.wait(1))
        self.assertFalse(client.dirty)
        self.assertEqual(client.stats["signals"], 1)

    def test_quiet_reconciliation_checks_withdrawal(self):
        client = wire.Client(None, "Store")
        client.pair = lambda *_: ("card", 100, raw([99000])) if not calls else None
        calls = []

        def wait(_):
            f.handle(self.db, ["withdraw"])
            return False

        client.wait = wait
        consume = wake.consume
        with patch.object(
            wake,
            "consume",
            side_effect=lambda path, snap: consume(path, snap, lambda: 100800),
        ):
            wake.session(client, {0: self.db}, time.monotonic() + 2, calls.append)
        self.assertEqual([r["status"] for r in calls], ["synced", "withdrawn"])

    def test_unchanged_isolated_modules_match_prior_app(self):
        with (
            ZipFile(io.BytesIO(wake_app())) as a,
            ZipFile(io.BytesIO(finish_app())) as b,
        ):
            for file in set(b.namelist()) - {"__main__.py"}:
                self.assertEqual(a.read(file), b.read(file))
            self.assertIsNone(a.testzip())

    def test_isolated_demo(self):
        app = self.root / "Wake.pyz"
        app.write_bytes(wake_app())
        result = json.loads(
            subprocess.check_output(
                [sys.executable, "-I", "-B", "-S", app, "demo"],
                env={},
                timeout=20,
                cwd=self.root,
            )
        )
        self.assertEqual(
            (
                result["updates"],
                result["online"],
                result["resumed"],
                result["new_watch"],
                result["repeat"],
            ),
            (2, "fetch", "fetch", "waiting", "spent"),
        )
        self.assertFalse(result["result"]["may_display"])
        self.assertEqual(result["result"]["total"], 99000)
