"""Offline integration tests for a private seller stream and its enrolled watch."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from itertools import product
from pathlib import Path
from unittest.mock import Mock, patch

from tools import lantern_tap as tap
from tools import lantern_tap_watch as watch

CLOCK = 1900000000
LIMIT = 100000
ID = ["demo", "ShopTrial", 10, "LOC01"]


def wp(rev=1, fee=5001, status="first", **changes):
    return {
        "status": status,
        "id": 10,
        "sku": "LOC01",
        "series": "ShopTrial",
        "rev": rev,
        "unit": 95000,
        "fee": fee,
        "until": CLOCK + 3600,
        "due": 0,
    } | changes


def proof(seq=2, unit=95000, fee=5000):
    currency = {"currency_code": "KRW", "currency_minor_unit": 0}
    rate = dict(
        currency,
        method_id="flat_rate",
        rate_id="flat_rate:2",
        price=str(fee),
        taxes="0",
        selected=True,
    )
    return {
        "shop": "demo",
        "seq": seq,
        "cart": {
            "id": 10,
            "sku": "LOC01",
            "quantity": 1,
            "unit": str(unit),
            "needs_shipping": True,
            "has_calculated_shipping": True,
            "address_matches": True,
            "errors": [],
            "packages": [{"id": 0, "rates": [rate]}],
            "totals": dict(
                currency,
                total_price=str(unit + fee),
                total_shipping=str(fee),
                total_tax="0",
                total_fees="0",
            ),
        },
    }


class TapLocal(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "agent.sqlite"
        watch.join(self.db, ID, LIMIT)

    def save(self, *args, **kw):
        return tap.record(self.root, wp(*args, **kw), CLOCK)

    def receive(self, event, clock=CLOCK):
        return watch.receive(self.db, "demo", tap.encode(event), clock)

    def pending(self):
        self.assertEqual(self.receive(self.save())["decision"], "start")
        event = self.save(2, 5000, "change")
        self.assertEqual(
            self.receive(event), {"seq": 2, "decision": "entered", "check": True}
        )
        return event

    def test_hidden_rises_and_equal_totals(self):
        self.assertEqual(self.receive(self.save(fee=5000))["decision"], "start")
        self.assertIsNone(self.save(1, 5000, "idle"))
        self.assertIsNone(self.save(1, 5000, "same"))
        self.assertIsNone(self.save(2, 4999, "change", unit=95001))
        self.assertEqual(
            self.receive(self.save(3, 4999, "change"))["decision"], "inside"
        )
        self.assertIsNone(self.save(4, 5001, "change"))
        self.assertIsNone(self.save(5, 5002, "change"))
        hit = self.save(6, 5000, "change")
        self.assertEqual((hit["rev"], hit["seq"], hit["prev"]), (6, 3, 100002))
        self.assertEqual(self.receive(hit)["decision"], "entered")
        self.assertEqual(
            watch.confirm(self.db, "demo", proof(3), CLOCK)["matched_krw"], LIMIT
        )

    def test_commit_before_pipe_and_ordered_redelivery(self):
        # Emulate the host losing stdout after SQLite commit. Re-read the exact
        # durable bytes, never reissue an expired quote with a new expiry.
        initial = self.save()
        self.assertEqual(self.receive(initial)["decision"], "start")
        missing = self.save(2, 5000, "change")
        self.assertIsNone(self.save(2, 5000, "idle"))
        later = self.save(3, 4999, "change")
        with self.assertRaises(ValueError):
            self.receive(later)
        with closing(sqlite3.connect(self.root / "tap.sqlite")) as db:
            body = db.execute("SELECT body FROM notice WHERE seq=2").fetchone()[0]
        self.assertEqual(body, tap.encode(missing))
        self.assertEqual(
            watch.receive(self.db, "demo", body, CLOCK + 1)["decision"], "entered"
        )
        self.assertEqual(self.receive(later, CLOCK + 1)["decision"], "retry")
        with self.assertRaises(ValueError):
            watch.confirm(self.db, "demo", proof(), CLOCK + 1)
        with self.assertRaises(ValueError):
            self.receive(missing)
        watch.confirm(self.db, "demo", proof(3, fee=4999), CLOCK + 1)
        self.assertEqual(self.receive(later)["decision"], "duplicate")

    def test_wp_commit_precedes_listener_restart(self):
        self.receive(self.save())
        # A new WP process sees idle after the preceding publisher has already
        # committed and exited, but before its reply reached local SQLite.
        recovered = self.save(2, 5000, "idle")
        self.assertEqual(self.receive(recovered)["decision"], "entered")
        self.assertIsNone(self.save(2, 5000, "idle"))
        for bad in [
            wp(4, 4999, "idle"),
            wp(3, 5000, "change"),
            wp(2, 4999, "same"),
            wp(3, 4999, "first"),
            wp(3, 4999, "change", series="Other"),
            wp(3, 4999, "change", sku="LOC02"),
            wp(3, 4999, "change", id=11),
            wp(3, 4999, "change", until=CLOCK + 3700),
        ]:
            with self.subTest(row=bad), self.assertRaises(ValueError):
                tap.record(self.root, bad, CLOCK)
        self.assertEqual(self.save(3, 4999, "change")["seq"], 3)

    def test_expiry_approval_and_timer_cap(self):
        for row in [
            wp(until=CLOCK),
            wp(until=CLOCK + 86401),
            wp(due=CLOCK),
            wp(due=True),
            wp(status="unknown"),
            wp(unit=True),
            wp(rev=2),
            {"status": "hold"},
        ]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                tap.record(self.root, row, CLOCK)
        first = self.save(due=CLOCK + 6)
        self.assertEqual(first["expires"], CLOCK + 5)
        with self.assertRaises(ValueError):
            self.receive(first, CLOCK + 5)
        self.receive(first, CLOCK + 4)
        hit = self.save(2, 5000, "change", due=CLOCK + 7)
        self.receive(hit, CLOCK + 5)
        with self.assertRaises(ValueError):
            watch.confirm(self.db, "demo", proof(), CLOCK + 6)
        with self.assertRaises(ValueError):
            self.receive(hit, CLOCK + 6)
        with tempfile.TemporaryDirectory() as space:
            notice = tap.record(Path(space), wp(until=CLOCK + 3), CLOCK)
            self.assertEqual(notice["expires"], CLOCK + 3)

    def test_bound_identity_replays_and_bad_envelopes(self):
        first = self.save()
        with self.assertRaises(ValueError):
            watch.receive(self.db, "other", tap.encode(first), CLOCK)
        for change in [
            {"seq": 2},
            {"rev": 2},
            {"prev": 101000},
            {"series": "Unknown"},
            {"id": 11},
            {"sku": "LOC02"},
            {"expires": CLOCK + 16},
            {"seq": True},
            {"fee": -1},
            {"unit": 0},
            {"extra": 1},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.receive(first | change)
        raw = tap.encode(first)
        for bad in [b'{"id":10,' + raw[1:], b"null", b"[]", raw + b" " * 1024]:
            with self.assertRaises(ValueError):
                watch.receive(self.db, "demo", bad, CLOCK)
        self.receive(first)
        hit = self.save(2, 5000, "change")
        for change in [
            {"seq": 3},
            {"rev": 1},
            {"prev": 100000},
            {"prev": 100002},
            {"rev": 4, "prev": 99999},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.receive(hit | change)
        self.receive(hit)
        with self.assertRaises(ValueError):
            self.receive(hit | {"fee": 4999})
        self.assertEqual(self.receive(hit)["decision"], "retry")

    def test_cart_identity_breakdown_and_concurrent_confirmation(self):
        hit = self.pending()
        for patch_cart in [
            {"id": 11},
            {"sku": "LOC02"},
            {"address_matches": False},
            {"has_calculated_shipping": False},
            {"errors": ["declined"]},
            {"quantity": 2},
        ]:
            data = proof()
            data["cart"].update(patch_cart)
            with self.subTest(change=patch_cart), self.assertRaises(ValueError):
                watch.confirm(self.db, "demo", data, CLOCK)
        unselected = proof()
        unselected["cart"]["packages"][0]["rates"][0]["selected"] = False
        for bad in [
            unselected,
            proof(1),
            proof() | {"shop": "other"},
            proof(unit=96000, fee=4000),
        ]:
            with self.assertRaises(ValueError):
                watch.confirm(self.db, "demo", bad, CLOCK)
        self.assertEqual(self.receive(hit)["decision"], "retry")

        def try_claim(_):
            try:
                return watch.confirm(self.db, "demo", proof(), CLOCK)
            except ValueError:
                return None

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(try_claim, range(2)))
        self.assertCountEqual(results, [None, {"sku": "LOC01", "matched_krw": LIMIT}])
        self.assertEqual(self.receive(hit)["decision"], "duplicate")

    def test_withdraw_stops_pending_and_future_checks(self):
        hit = self.pending()
        with self.assertRaises(ValueError):
            watch.peak.stop(self.db, "other")
        watch.peak.stop(self.db, "demo")
        with self.assertRaises(ValueError):
            self.receive(hit)
        with self.assertRaises(ValueError):
            watch.confirm(self.db, "demo", proof(), CLOCK)
        with self.assertRaises(ValueError):
            watch.peak.stop(self.db, "demo")
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT * FROM watch").fetchall(), [])
            self.assertEqual(db.execute("SELECT * FROM binding").fetchall(), [])
            self.assertIsNone(db.execute("SELECT raw FROM source").fetchone()[0])

    def test_recover_requires_latest_quote_and_original_deadline(self):
        hit = self.pending()
        restart = wp(2, 5000, "idle")
        self.assertEqual(tap.recover(self.root, restart, CLOCK + 14), hit)
        self.assertIsNone(tap.recover(self.root, restart, CLOCK + 15))
        for delta in [
            {"id": 11},
            {"series": "Other"},
            {"sku": "LOC02"},
            {"unit": 94999},
            {"fee": 4999},
            {"rev": 3},
            {"due": CLOCK + 15},
            {"until": CLOCK + 14},
        ]:
            with self.subTest(delta=delta):
                self.assertIsNone(tap.recover(self.root, restart | delta, CLOCK + 1))
        self.assertIsNone(self.save(3, 5002, "change"))
        self.assertIsNone(tap.recover(self.root, wp(3, 5002, "idle"), CLOCK + 1))

    def test_shutdown_hints_do_not_supply_prices(self):
        # Only the WP reader supplies values. Timer and socket hints are independent.
        saved = self.pending()
        listener = Mock()
        listener.recv.side_effect = [b'{"fee":0}', b"tap", TimeoutError()]
        get = Mock(
            side_effect=[
                wp(2, 5000, "idle", due=CLOCK + 20),
                wp(3, 5001, "change"),
                wp(4, 5000, "change"),
            ]
        )
        with (
            patch.object(tap, "listen", return_value=nullcontext(listener)),
            patch.object(tap.time, "time", return_value=CLOCK + 1),
            closing(tap.events(self.root, get)) as stream,
        ):
            first = next(stream)
            self.assertEqual((first["cause"], first["notice"]), ("start", saved))
            self.assertEqual(
                self.receive(first["notice"], CLOCK + 1)["decision"], "retry"
            )
            second = next(stream)
            self.assertEqual((second["cause"], second["notice"]), ("signal", None))
            self.assertEqual(listener.recv.call_count, 2)
            self.assertEqual(listener.settimeout.call_args.args, (19,))
            third = next(stream)
            self.assertEqual(third["cause"], "timer")
            self.assertEqual(third["notice"]["prev"], 100001)
            self.assertEqual(
                self.receive(third["notice"], CLOCK + 1)["decision"], "entered"
            )
            self.assertEqual(get.call_count, 3)

    def test_deadline_gap_blocks_subsequent_rows_across_restarts(self):
        self.receive(self.save())
        with self.assertRaises(ValueError):
            self.save(2, 5000, "change", due=CLOCK + 1)
        for following in [
            wp(2, 5000, "idle"),
            wp(3, 4999, "change"),
            wp(3, 5001, "change"),
        ]:
            with self.subTest(following=following), self.assertRaises(ValueError):
                tap.record(self.root, following, CLOCK + 2)
        with closing(sqlite3.connect(self.root / "tap.sqlite")) as db:
            self.assertEqual(
                db.execute("SELECT rev FROM pending_gap").fetchall(), [(2,)]
            )
            self.assertEqual(db.execute("SELECT COUNT(*) FROM notice").fetchone(), (1,))

    def test_boundary_crossings_match_every_three_point_path(self):
        # Simulate all adjacent triples around the threshold, including flat
        # stretches, a one-won exit and return, and downward steps inside.
        previous = None
        rev = 0
        for triple in product((4999, 5000, 5001), repeat=3):
            for fee in triple:
                changed = fee != previous
                rev += int(changed)
                status = (
                    "first" if previous is None else "change" if changed else "same"
                )
                notice = self.save(rev, fee, status)
                crossing = previous is not None and previous > 5000 >= fee
                self.assertEqual(notice is not None, previous is None or fee < previous)
                if notice:
                    value = self.receive(notice)
                    self.assertEqual(value["check"], crossing)
                    if crossing:
                        watch.confirm(
                            self.db, "demo", proof(value["seq"], fee=fee), CLOCK
                        )
                previous = fee

    def test_nearest_usable_deadline_and_approval(self):
        first = self.save(due=CLOCK + 2)
        self.assertEqual(first["expires"], CLOCK + 1)
        self.receive(first)
        with self.assertRaises(ValueError):
            self.receive(first, CLOCK + 1)
        hit = self.save(2, 5000, "change", due=CLOCK + 2)
        self.receive(hit)
        self.assertEqual(
            watch.confirm(self.db, "demo", proof(), CLOCK)["matched_krw"], LIMIT
        )

    def test_collect_uses_guest_cli_with_expected_id(self):
        def result(out=None, err=b"", code=0):
            return subprocess.CompletedProcess(
                ["wp"], code, tap.encode(wp()) if out is None else out, err
            )

        with patch.object(tap.subprocess, "run", return_value=result()) as call:
            row = tap.collect(["wp"], self.root, {}, 10)
            self.assertEqual(row, wp())
            self.assertEqual(
                call.call_args.args[0],
                [
                    "wp",
                    "--skip-packages",
                    "--no-color",
                    "eval",
                    r"echo wp_json_encode(OfferWatch\Tag\tap_read(10));",
                ],
            )
            self.assertEqual(call.call_args.kwargs["stdin"], subprocess.DEVNULL)
        for bad in [
            result(b'{"status":"hold"}'),
            result(tap.encode(wp(id=11))),
            result(b"oops"),
            result(err=b"warning"),
            result(code=1),
            result(b" " * 1024),
        ]:
            with (
                patch.object(tap.subprocess, "run", return_value=bad),
                self.assertRaises(ValueError),
            ):
                tap.collect(["wp"], self.root, {}, 10)

    def test_stream_restart_claim_and_withdraw_in_distinct_processes(self):
        db = self.root / "cli.sqlite"
        cart = self.root / "receipt.json"
        cart.write_bytes(tap.encode(proof()))

        def cli(*args, raw=b""):
            return subprocess.run(
                [sys.executable, "-I", "-B", watch.__file__, db, "demo", *args],
                input=raw,
                capture_output=True,
                check=False,
                timeout=10,
            )

        self.assertEqual(
            cli("join", "ShopTrial", "10", "LOC01", "100000").returncode, 0
        )
        now = int(time.time())

        def line(row):
            notice = tap.record(self.root, row | {"until": now + 3600}, now)
            return tap.encode(notice) + b"\n"

        first = line(wp())
        hit = line(wp(2, 5000, "change"))
        self.assertEqual(
            json.loads(cli("stream", raw=first).stdout)["decision"], "start"
        )
        self.assertEqual(cli("stream", raw=hit[:-1]).returncode, 2)
        self.assertEqual(
            json.loads(cli("stream", raw=hit).stdout)["decision"], "entered"
        )
        self.assertEqual(json.loads(cli("stream", raw=hit).stdout)["decision"], "retry")
        with ThreadPoolExecutor(2) as callers:
            claims = list(callers.map(lambda _: cli("confirm", cart), range(2)))
        self.assertCountEqual([r.returncode for r in claims], [0, 2])
        successful = next(r for r in claims if r.returncode == 0)
        self.assertEqual(
            json.loads(successful.stdout), {"sku": "LOC01", "matched_krw": LIMIT}
        )
        self.assertEqual(
            json.loads(cli("stream", raw=hit).stdout)["decision"], "duplicate"
        )
        self.assertEqual(json.loads(cli("withdraw").stdout), {"watching": False})
        refused = cli("stream", raw=hit)
        self.assertEqual((refused.returncode, refused.stdout), (2, b""))
        self.assertNotIn(b"Traceback", refused.stderr)

    def test_private_socket_directory_and_one_listener(self):
        # No real socket operations are necessary to test the directory lock.
        with patch.object(tap.socket, "socket") as factory:
            self.root.chmod(0o755)
            with self.assertRaises(ValueError), tap.listen(self.root):
                self.fail("Public listener directory accepted")
            factory.assert_not_called()
            self.root.chmod(0o700)
            name = self.root / "tap.sock"
            name.write_bytes(b"not a socket")
            with self.assertRaises(ValueError), tap.listen(self.root):
                self.fail("Regular file overwritten")
            self.assertEqual(name.read_bytes(), b"not a socket")
            name.unlink()
            with (
                tap.listen(self.root),
                self.assertRaises(BlockingIOError),
                tap.listen(self.root),
            ):
                self.fail("Concurrent listener accepted")
        path = self.root / "tap.sqlite"
        path.symlink_to(self.db)
        with self.assertRaises(ValueError):
            self.save()

    def test_above_budget_fall_drops_pending_work(self):
        self.pending()
        self.assertIsNone(self.save(3, 5003, "change"))
        outside = self.save(4, 5002, "change")
        self.assertEqual(
            self.receive(outside), {"decision": "outside", "seq": 3, "check": False}
        )
        with self.assertRaises(ValueError):
            watch.confirm(self.db, "demo", proof(), CLOCK)
        self.assertEqual(self.receive(outside)["decision"], "duplicate")
        next_hit = self.save(5, 5000, "change")
        self.assertEqual(self.receive(next_hit)["decision"], "entered")

    def test_reader_hold_never_creates_a_notice(self):
        self.receive(self.save())
        reader = Mock(return_value={"status": "hold"})
        with (
            patch.object(tap, "listen", return_value=nullcontext(Mock())),
            patch.object(tap.time, "time", return_value=CLOCK + 1),
            closing(tap.events(self.root, reader)) as stream,
            self.assertRaises(ValueError),
        ):
            next(stream)
        with closing(sqlite3.connect(self.root / "tap.sqlite")) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM notice").fetchone(), (1,))
            self.assertEqual(
                tap.peak.decode(db.execute("SELECT body FROM state").fetchone()[0]),
                wp(),
            )
