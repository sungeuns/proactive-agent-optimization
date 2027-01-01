"""Local pilot, including concurrent confirmations and the read-only MCP boundary."""

import json
import os
import stat
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch

from tools import offerwatch_renew_choice as watch


def row(at, price=1000, available=True, *, other=None):
    items = [{"sku": "A", "price": price, "available": available}]
    if other is not None:
        items.append({"sku": "B", "price": other, "available": True})
    return {"shop": "store-7", "zone": "02117", "at": at, "items": items}


SAVE = {"sku": "A", "cap": 1000, "goal": "save", "minimum": 100}
RETURN = {**SAVE, "goal": "return"}


def quote(item, observed, **changes):
    price, rest = item["price"], {k: v for k, v in item.items() if k != "price"}
    return {
        **rest,
        "available": True,
        "observed_ms": observed,
        "total": price,
        **changes,
    }


def request(method, **params):
    return {"id": 7, "jsonrpc": "2.0", "method": method, "params": params}


class ChoiceWatch(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "private #1?.db"

    def action(self, op, now, **kwargs):
        return watch.update(self.db, op, now=now, **kwargs)

    def enroll(self, *prefs, initial=None, now=100):
        return self.action(
            "enroll",
            now,
            rows=[initial or row(100)],
            consent=True,
            prefs=list(prefs or (SAVE,)),
        )

    def scan(self, *rows, now=None):
        return self.action(
            "scan", now if now is not None else rows[-1]["at"], rows=list(rows)
        )["count"]

    def pending(self, now):
        return self.action("pending", now)["items"]

    def confirm(self, candidate, now, **changes):
        return self.action("confirm", now, quote=quote(candidate, now, **changes))[
            "confirmed"
        ]

    def test_explicit_consent_required_for_single_fresh_enrollment(self):
        for consent in (False, 1, "true", None):
            with self.subTest(consent=consent), self.assertRaises(ValueError):
                self.action(
                    "enroll", 100, rows=[row(100)], consent=consent, prefs=[SAVE]
                )
            self.assertFalse(self.db.exists())
        with self.assertRaises(ValueError):
            self.action(
                "enroll",
                110,
                rows=[row(100), row(110, 900)],
                consent=True,
                prefs=[SAVE],
            )
        for now in (99, 100 + watch.AGE, True, 100.0):
            with self.subTest(now=now), self.assertRaises(ValueError):
                self.enroll(now=now)
            self.assertFalse(self.db.exists())
        self.assertEqual(self.enroll(now=100 + watch.AGE - 1), {"count": 1})
        with self.assertRaises((OSError, ValueError)):
            self.enroll(RETURN)
        self.assertEqual(self.scan(row(100 + watch.AGE, 900)), 1)

    @unittest.skipUnless(os.name == "posix", "POSIX file modes and links")
    def test_no_shared_files_or_aliases(self):
        self.enroll()
        self.assertEqual(stat.S_IMODE(self.db.stat().st_mode), 0o600)
        alias = self.db.with_name("alias")
        alias.symlink_to(self.db)
        with self.assertRaises((ValueError, OSError)):
            watch.update(alias, "pending", now=100)
        original = self.db.read_bytes()
        try:
            self.db.chmod(0o640)
            with self.assertRaises((ValueError, OSError)):
                self.scan(row(110, 800))
        finally:
            self.db.chmod(0o600)
        twin = self.db.with_name("linked")
        twin.hardlink_to(self.db)
        try:
            for path in (twin, self.db):
                with self.subTest(path=path), self.assertRaises((ValueError, OSError)):
                    watch.update(path, "pending", now=100)
        finally:
            twin.unlink()
        self.assertEqual(self.db.read_bytes(), original)
        self.assertEqual(self.scan(row(110, 800)), 1)

    def test_bad_preferences_and_unavailable_registration_leave_no_file(self):
        for prefs in (
            [],
            [SAVE, SAVE],
            [{**SAVE, "sku": "B"}],
            [{**SAVE, "goal": "both"}],
            [{**SAVE, "cap": True}],
            [{**SAVE, "minimum": 0}],
            [{**SAVE, "hidden": 2}],
        ):
            with self.subTest(prefs=prefs), self.assertRaises(ValueError):
                self.action("enroll", 100, rows=[row(100)], consent=True, prefs=prefs)
            self.assertFalse(self.db.exists())
        with self.assertRaises(ValueError):
            self.enroll(initial=row(100, available=False))
        self.assertFalse(self.db.exists())

    def test_feed_shape_and_consistency(self):
        obj = row(101)
        item = obj["items"][0]
        bad = [
            [],
            [obj] * 65,
            [obj, obj],
            [obj, row(99)],
            [row(False)],
            [row(watch.MAX + 1)],
            [row(100, 1.5)],
            [row(100, True)],
            [row(100, 0)],
            [row(100, available=1)],
            [{**obj, "zone": "１２３４５"}],
            [{**obj, "shop": "shop/../"}],
            [{**obj, "items": []}],
            [{**obj, "items": [item, {**item, "sku": "a"}]}],
            [{**obj, "items": [{**item, "extra": 2}]}],
            [obj, row(102, other=990)],
            [obj, {**row(102), "zone": "99210"}],
        ]
        for i, rows in enumerate(bad):
            with self.subTest(case=i), self.assertRaises(ValueError):
                watch.validate(rows)
        f = self.db.with_name("input.json")
        for raw in (b'{"x":{"p":10,"p":20}}', b"\xff", b" " * watch.LIMIT + b"1"):
            f.write_bytes(raw)
            with self.assertRaises(ValueError):
                watch.read(f)

    def test_distinct_intents_and_restock(self):
        self.assertEqual(watch.simulate([row(1), row(2, 901), row(3, 900)], SAVE), 2)
        self.assertIsNone(watch.simulate([row(1), row(2, 900)], RETURN))
        self.assertIsNone(watch.simulate([row(1), row(2, 1010), row(3)], SAVE))
        self.assertEqual(watch.simulate([row(1), row(2, 1010), row(3)], RETURN), 2)
        self.assertEqual(watch.simulate([row(1, 1100), row(2, 1000)], RETURN), 1)
        self.assertIsNone(watch.simulate([row(1), row(2, 900)], {**SAVE, "cap": 899}))
        restock = [row(1), row(2, 1100), row(3, 800, False), row(4, 800)]
        self.assertIsNone(watch.simulate(restock, RETURN))
        self.assertEqual(watch.simulate(restock, SAVE), 3)
        self.assertEqual(
            watch.simulate([*restock, row(5, 1001), row(6, 1000)], RETURN), 5
        )

    def test_no_retroactive_or_mixed_market_and_no_partial_writes(self):
        self.enroll(RETURN, now=150)
        for rows in (
            [row(120, 1200), row(170, 900)],
            [row(150, 1200), row(170, 900)],
            [row(99), row(170)],
            [row(100, 1100), row(170, 900)],
            [{**row(170), "shop": "store-9"}],
            [{**row(170), "zone": "04117"}],
            [row(170, other=700)],
            [row(180, 1300), row(201, 700)],
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.scan(*rows, now=200)
        self.assertEqual(self.scan(row(151, 900), now=160), 0)
        self.assertEqual(self.scan(row(161, 1100), row(162, 900)), 1)
        (candidate,) = self.pending(162)
        with self.assertRaises(ValueError):
            self.scan(row(163, 900), now=163 + watch.AGE)
        self.assertEqual(self.pending(163), [candidate])

    def test_clock_age_boundary_and_no_freshness_extension_by_replay(self):
        self.enroll()
        self.scan(row(110, 900), now=120)
        (candidate,) = self.pending(120)
        self.assertEqual(self.pending(119), [])
        with self.assertRaises(ValueError):
            self.scan(row(119, 800), now=119)
        end = 110 + watch.AGE
        self.assertEqual(self.scan(row(110, 900), now=end - 1), 1)
        self.assertEqual(self.pending(end - 1), [candidate])
        self.assertEqual(self.pending(end), [])
        self.assertFalse(self.confirm(candidate, end))
        with self.assertRaises(ValueError):
            self.scan(row(110, 900), now=end)

    def test_transient_matches_do_not_outlive_the_batch(self):
        self.enroll(SAVE, {**RETURN, "sku": "B"}, initial=row(100, other=1000))
        self.assertEqual(
            self.scan(
                row(110, 900, other=1100),
                row(120, 800, other=1000),
                row(130, 800, available=False, other=1100),
            ),
            0,
        )
        self.assertEqual(self.pending(130), [])
        self.assertEqual(self.scan(row(140, 800, other=1000)), 2)
        self.assertTrue(all(c["at"] == 140 for c in self.pending(140)))

    def test_batch_and_latest_replay_idempotence(self):
        self.enroll(RETURN)
        batch = (row(110, 1200), row(120, 1100), row(130, 1000))
        self.assertEqual(self.scan(*batch, now=140), 1)
        (candidate,) = self.pending(140)
        self.assertEqual(self.scan(*batch, now=150), 1)
        self.assertEqual(self.scan(batch[-1], now=151), 1)
        for stale in (
            (batch[0],),
            batch[1:],
            (row(110, 1250), *batch[1:]),
            (row(130, 999),),
        ):
            with self.subTest(batch=stale), self.assertRaises(ValueError):
                self.scan(*stale, now=152)
        self.assertEqual(self.pending(152), [candidate])
        self.assertTrue(self.confirm(candidate, 153, observed_ms=140))
        self.assertEqual(self.scan(*batch, now=154), 0)
        self.assertEqual(self.pending(154), [])

    def test_confirmation_requires_an_exact_quote_after_local_receipt(self):
        self.enroll()
        self.scan(row(110, 900), now=125)
        (item,) = self.pending(125)
        for change in (
            {"available": 1},
            {"total": True},
            {"total": 0},
            {"observed_ms": False},
            {"shop": None},
            {"at": 110.0},
            {"total": 100.0},
            {"unexpected": 1},
            {"available": False, "total": 900},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.confirm(item, 130, **change)
        for change in (
            {"zone": "10100"},
            {"shop": "another"},
            {"sku": "B"},
            {"at": 111},
            {"observed_ms": 124},
            {"observed_ms": 131},
            {"token": "0" * 32},
        ):
            with self.subTest(change=change):
                self.assertFalse(self.confirm(item, 130, **change))
                self.assertEqual(self.pending(130), [item])
        self.assertTrue(self.confirm(item, 130, observed_ms=125))
        self.assertFalse(self.confirm(item, 130))
        self.assertEqual(self.scan(row(131, 800)), 0)

    def test_hold_consumes_only_current_token_and_requires_another_snapshot(self):
        self.enroll(RETURN)
        self.scan(row(105, 1100), row(110))
        for now, change in (
            (110, {"total": 999}),
            (111, {"available": False, "total": None}),
        ):
            (candidate,) = self.pending(now)
            self.assertFalse(self.confirm(candidate, now, **change))
            self.assertFalse(self.confirm(candidate, now))
            self.assertEqual(self.scan(row(now)), 0)
            self.assertEqual(self.scan(row(now + 1)), 1)
            (newer,) = self.pending(now + 1)
            self.assertNotEqual(candidate["token"], newer["token"])
            self.assertFalse(self.confirm(newer, now + 1, token=candidate["token"]))
        self.assertTrue(self.confirm(newer, 112))

    def test_replace_invalidate_and_revoke_only_targeted_watch(self):
        self.enroll(SAVE, {**SAVE, "sku": "B"}, initial=row(100, other=1000))
        self.assertEqual(self.scan(row(110, 900, other=900)), 2)
        a, b = self.pending(110)
        self.assertFalse(self.confirm(a, 110, token=b["token"]))
        self.assertEqual(self.scan(row(111, 901, other=800)), 1)
        self.assertFalse(self.confirm(a, 111))
        self.assertFalse(self.confirm(b, 111))
        (current,) = self.pending(111)
        self.assertEqual(current["sku"], "B")
        self.assertTrue(self.action("revoke", 111, sku="B")["revoked"])
        self.assertFalse(self.action("revoke", 111, sku="B")["revoked"])
        self.assertFalse(self.confirm(current, 111))
        self.assertEqual(self.scan(row(112, 800, other=800)), 1)
        self.assertEqual([x["sku"] for x in self.pending(112)], ["A"])

    def test_two_concurrent_confirmations_are_at_most_once(self):
        self.enroll()
        self.scan(row(110, 900))
        (item,) = self.pending(110)
        start = Barrier(2)

        def race(_):
            start.wait(timeout=5)
            return self.confirm(item, 111)

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(race, range(2))), [False, True])
        self.assertEqual(self.pending(111), [])

    def test_independent_concurrent_confirmations_cannot_restore_an_old_watch(self):
        self.enroll(SAVE, {**SAVE, "sku": "B"}, initial=row(100, other=1000))
        self.scan(row(110, 900, other=800))
        items = self.pending(110)
        start = Barrier(2)

        def race(item):
            start.wait(timeout=5)
            return self.confirm(item, 111)

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(race, items)), [True, True])
        self.assertEqual(self.pending(111), [])
        self.assertEqual(self.scan(row(112, 700, other=700)), 0)

    def test_mcp_only_exposes_live_cart_checks_and_cannot_mutate(self):
        self.enroll(SAVE, {**RETURN, "sku": "B"}, initial=row(100, other=1000))
        self.scan(row(110, 900, other=999))
        (item,) = self.pending(110)
        self.assertEqual(set(item), {"shop", "zone", "sku", "price", "token", "at"})
        db_bytes = self.db.read_bytes()
        msgs = [
            request("initialize", protocolVersion="2025-06-18"),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            request("resources/list"),
            request("resources/read", uri=watch.URI),
            request("resources/read", uri=watch.URI + "/private"),
            request("tools/list"),
            request("tools/call", name="confirm", arguments=quote(item, 110)),
            request("tools/call", name="revoke", arguments={"sku": "A"}),
        ]
        raw = b"".join((json.dumps(msg) + "\n").encode() for msg in msgs)
        output = StringIO()
        with (
            patch.object(watch.time, "time_ns", return_value=110_000_000),
            patch.object(sys, "stdin", SimpleNamespace(buffer=BytesIO(raw))),
            redirect_stdout(output),
        ):
            watch.serve(self.db)
        init, listing, detail, *errors = map(json.loads, output.getvalue().splitlines())
        self.assertEqual(init["result"]["capabilities"], {"resources": {}})
        self.assertEqual(
            [r["uri"] for r in listing["result"]["resources"]], [watch.URI]
        )
        (content,) = detail["result"]["contents"]
        self.assertEqual(json.loads(content["text"]), {"items": [item]})
        self.assertEqual(len(errors), 4)
        self.assertTrue(all("error" in obj for obj in errors))
        self.assertEqual(self.db.read_bytes(), db_bytes)
        with patch.object(
            watch.time, "time_ns", return_value=(110 + watch.AGE) * 1_000_000
        ):
            stale = watch.rpc(self.db, request("resources/read", uri=watch.URI))
        self.assertEqual(
            json.loads(stale["result"]["contents"][0]["text"]), {"items": []}
        )

    def test_cli_requires_the_explicit_consent_flag(self):
        args = ["choice", "enroll", str(self.db), "rows", "prefs"]
        for flags in ([], ["--c"], ["--consen"]):
            with self.subTest(flags=flags):
                with (
                    patch.object(sys, "argv", args + flags),
                    patch.object(watch, "read") as reader,
                    redirect_stderr(StringIO()),
                    self.assertRaises(SystemExit) as err,
                ):
                    watch.main()
                reader.assert_not_called()
                self.assertEqual(err.exception.code, 2)
                self.assertFalse(self.db.exists())

    def test_cli_round_trip_from_files_without_injected_now(self):
        def invoke(now, op, *args):
            output = StringIO()
            with (
                patch.object(
                    sys, "argv", ["choice", op, str(self.db), *map(str, args)]
                ),
                patch.object(watch.time, "time_ns", return_value=now * 1_000_000),
                redirect_stdout(output),
            ):
                watch.main()
            return json.loads(output.getvalue())

        rows, prefs, check = [
            self.db.with_name(s) for s in ("catalog", "preferences", "quote")
        ]
        rows.write_text(json.dumps([row(100)]))
        prefs.write_text(json.dumps([SAVE]))
        self.assertEqual(invoke(100, "enroll", rows, prefs, "--consent"), {"count": 1})
        rows.write_text(json.dumps([row(110, 900)]))
        self.assertEqual(invoke(111, "scan", rows), {"count": 1})
        (item,) = invoke(112, "pending")["items"]
        check.write_text(json.dumps(quote(item, 113)))
        self.assertEqual(
            invoke(114, "confirm", check),
            {"confirmed": True, "sku": "A", "price": 900, "observed_ms": 113},
        )
        self.assertFalse(invoke(115, "confirm", check)["confirmed"])
        self.assertEqual(invoke(116, "pending"), {"items": []})
