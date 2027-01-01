"""Private multi-watch ledger tests, using real temporary files and SQLite."""

import io
import itertools
import json
import os
import stat
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_roster as device

HEADER = "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms"
URI = "offerwatch://local/cart-checks"
T = 100000
EMPTY = {"status": "empty", "items": []}


def line(
    sku, revision, *, fee=4000, available=1, observed=None, until=T + 50000, unit=96000
):
    at = T - 3000 + 1000 * revision if observed is None else observed
    return f"Demo,{sku},04524,{revision},{at},{unit},{fee},{available},{until}"


def checked(*names, until=T + 30001):
    return {
        "status": "check",
        "items": [
            {"sku": s, "revision": 3, "total": 100000, "until": until} for s in names
        ],
    }


def rpc(session, method, key=1, **params):
    params["_meta"] = {
        "io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientCapabilities": {},
    }
    return session.handle(
        {"jsonrpc": "2.0", "id": key, "method": method, "params": params}
    )


class DeviceFixture(unittest.TestCase):
    def setUp(self):
        self.clock = self.enterContext(patch.object(device.w, "now", return_value=T))
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.db = self.home / "watch.db"
        self.sheet = self.home / "board.csv"
        self.caps = self.home / "limits.csv"
        self.write_caps("B,100000", "A,100000")
        self.publish(line("A", 1), line("B", 1))

    def write_caps(self, *rows):
        self.caps.write_text("\n".join(("sku,budget_krw", *rows, "")), encoding="ascii")
        self.caps.chmod(0o600)

    def publish(self, *rows):
        other = self.home / "board.next"
        other.write_text("\n".join((HEADER, *rows, "")), encoding="ascii")
        other.replace(self.sheet)

    def enroll(self, consent=True):
        return device.enroll(self.db, self.sheet, self.caps, consent)

    def read(self):
        return device.inspect(self.db, self.sheet)

    def both(self):
        self.publish(
            line("B", 2, fee=4001), line("A", 2, fee=4001), line("A", 3), line("B", 3)
        )


class Registration(DeviceFixture):
    def test_literal_consent_and_cli_guard(self):
        for flag in (False, 1, "yes", None):
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                self.enroll(flag)
        args = ["enroll", str(self.db), str(self.sheet), str(self.caps)]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(device.main(args), 2)
        self.assertFalse(self.db.exists())
        with redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(device.main([*args, "--consent"]), 0)
        self.assertEqual(
            json.loads(stream.getvalue()), {"status": "watching", "count": 2}
        )
        self.assertEqual(stat.S_IMODE(self.db.stat().st_mode), 0o600)
        before = self.db.read_bytes()
        self.write_caps("A,200000")
        with self.assertRaises(FileExistsError):
            self.enroll()
        self.assertEqual(before, self.db.read_bytes())

    def test_invalid_private_limits_precede_database_creation(self):
        for rows in (
            (),
            ("A,100000", "A,100001"),
            ("C,100000",),
            ("A,01",),
            ("A,0",),
            ("B,100000000000",),
            ("B,-10",),
            ("A,1000,2000",),
        ):
            self.write_caps(*rows)
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.enroll()
            self.assertFalse(self.db.exists())
        self.write_caps("A,100000")
        self.caps.chmod(0o644)
        with self.assertRaises(ValueError):
            self.enroll()
        self.assertFalse(self.db.exists())

    def test_seller_scope_required_even_for_unwatched_rows(self):
        for field, change in (("Demo", "Other"), ("04524", "63122"), ("04524", "4524")):
            self.publish(
                line("A", 1), line("B", 1), line("D", 1).replace(field, change)
            )
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.enroll()
            self.assertFalse(self.db.exists())

    def test_time_constraints_for_every_registration(self):
        for bad in (
            line("B", 1, observed=T + 1),
            line("B", 1, observed=T - 29001),
            line("B", 1, until=T + 1000),
        ):
            self.publish(line("A", 1), bad)
            with self.subTest(row=bad), self.assertRaises(ValueError):
                self.enroll()
            self.assertFalse(self.db.exists())
        self.publish(line("A", 1, observed=T - 29000), line("B", 1, until=T + 1001))
        self.assertEqual(self.enroll()["count"], 2)

    def test_local_sources_and_private_directory(self):
        link = self.home / "other"
        link.symlink_to(self.sheet)
        with self.assertRaises(ValueError):
            device.enroll(self.db, link, self.caps, True)
        link.unlink()
        os.link(self.caps, link)
        with self.assertRaises(ValueError):
            self.enroll()
        link.unlink()
        self.home.chmod(0o755)
        with self.assertRaises(ValueError):
            self.enroll()
        self.assertFalse(self.db.exists())
        self.home.chmod(0o700)
        self.enroll()
        self.db.chmod(0o640)
        with self.assertRaises(ValueError):
            self.read()
        self.db.chmod(0o600)
        os.link(self.db, link)
        with self.assertRaises(ValueError):
            self.read()

    def test_interleaved_gaps_allowed_but_bad_rows_rejected(self):
        a, b, later = line("A", 1), line("B", 2), line("A", 3)
        region, items = device.parse(f"{HEADER}\r\n{a}\r\n{b}\r\n{later}\r\n")
        self.assertEqual(region, ["Demo", "04524"])
        self.assertEqual([r[0] for r in items["A"]], [1, 3])
        for row in (
            a,
            line("A", 3, observed=T - 1999),
            line("A", 3, available=2),
            line("A", 3, unit=0),
            line("A", 3, until=T),
            later.replace("96000", "096000"),
            later + ",field",
        ):
            with self.subTest(row=row), self.assertRaises(ValueError):
                device.parse(f"{HEADER}\n{a}\n{b}\n{row}")


class Consistency(DeviceFixture):
    def test_registration_is_a_per_item_cutoff(self):
        self.publish(line("A", 1, fee=4001), line("B", 1, fee=4001), line("A", 2))
        self.enroll()
        self.publish(line("A", 1, fee=4001), line("B", 3), line("A", 3))
        self.assertEqual(self.read(), checked("B"))

    def test_equal_latest_row_can_gain_late_evidence(self):
        self.enroll()
        self.publish(line("A", 3), line("B", 3))
        self.assertEqual(self.read(), EMPTY)
        self.publish(
            line("A", 2, fee=4001),
            line("A", 3),
            line("B", 2, fee=4001, available=0),
            line("B", 3),
        )
        self.assertEqual(self.read(), checked("A"))
        self.publish(line("B", 3))
        self.assertEqual(self.read(), EMPTY)
        # A fresh server can reuse an earlier high without showing a missing item.
        self.publish(line("A", 3), line("B", 3))
        self.assertEqual(
            json.loads(device.Session(self.db, self.sheet).read()), checked("A")
        )
        before = device.signature(self.db)
        self.assertEqual(self.read(), checked("A"))
        self.assertEqual(device.signature(self.db), before)

    def test_cross_product_of_local_caps_stock_and_shipping(self):
        caps, start, middle, latest, result = [], [], [], [], []
        cases = itertools.product(
            (99999, 100000, 100001),
            (3999, 4000, 4001, 4002),
            (0, 1),
            (3999, 4000),
            (0, 1),
        )
        for i, (cap, high, was_available, fee, available) in enumerate(cases):
            sku = f"X{i:03d}"
            caps.append(f"{sku},{cap}")
            start.append(line(sku, 1, unit=95000))
            middle.append(line(sku, 2, fee=high, available=was_available))
            latest.append(line(sku, 3, fee=fee, available=available))
            if was_available and available and 96000 + fee <= cap < 96000 + high:
                result.append(
                    {
                        "sku": sku,
                        "revision": 3,
                        "total": 96000 + fee,
                        "until": T + 30001,
                    }
                )
        self.write_caps(*reversed(caps))
        self.publish(*start)
        self.assertEqual(self.enroll()["count"], 96)
        self.publish(*middle, *reversed(latest))
        self.assertTrue(result)
        self.assertEqual(self.read(), {"status": "check", "items": result})

    def test_contradiction_in_last_sku_rolls_back_first_sku(self):
        self.enroll()
        before = self.db.read_bytes()
        for broken in (
            line("B", 1, fee=4001),
            line("B", 1, until=T + 50001),
            line("B", 3, observed=T + 1),
            line("B", 3, observed=T - 1999),
        ):
            self.publish(line("A", 2, fee=4001), broken)
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                self.read()
            self.assertEqual(before, self.db.read_bytes())
        self.publish(line("A", 3), line("B", 3))
        self.assertEqual(self.read(), EMPTY)

    def test_source_swapped_before_commit_discards_first_observation(self):
        self.enroll()
        self.both()
        project = device.project

        def swapped(*args):
            checks = project(*args)
            self.publish(line("A", 3), line("B", 3))
            return checks

        with (
            patch.object(device, "project", new=swapped),
            self.assertRaises(ValueError),
        ):
            self.read()
        self.assertEqual(self.read(), EMPTY)

    def test_rolling_back_one_sku_after_restart_rejects_the_snapshot(self):
        self.enroll()
        self.both()
        self.assertEqual(self.read(), checked("A", "B"))
        self.publish(line("A", 3), line("B", 2, fee=4001))
        with self.assertRaises(ValueError):
            device.Session(self.db, self.sheet).read()
        self.publish(line("A", 3), line("B", 3))
        self.assertEqual(self.read(), checked("A", "B"))

    def test_cumulative_limit_rolls_back_the_entire_publication(self):
        self.enroll()
        before = self.db.read_bytes()
        with patch.object(device.w, "LIMIT", 3):
            self.publish(line("A", 2, fee=4001), line("B", 2, fee=4001))
            with self.assertRaises(ValueError):
                self.read()
        self.assertEqual(before, self.db.read_bytes())

    def test_earlier_deadline_and_age_boundaries(self):
        self.enroll()
        self.publish(
            line("A", 2, fee=4001),
            line("B", 2, fee=4001),
            line("A", 3, until=T + 1001),
            line("B", 3),
        )
        expected = checked("A", "B")
        expected["items"][0]["until"] = T + 1001
        self.assertEqual(self.read(), expected)
        self.clock.return_value = T + 1
        self.assertEqual(self.read(), checked("B"))
        self.clock.return_value = T + 29000
        self.assertEqual(self.read(), checked("B"))
        self.clock.return_value = T + 29001
        self.assertEqual(self.read(), EMPTY)

    def test_expiring_between_computation_and_commit_is_removed(self):
        self.enroll()
        self.publish(line("A", 2, fee=4001), line("A", 3, until=T + 1001))
        self.clock.side_effect = [T, T + 1]
        self.assertEqual(self.read(), EMPTY)

    def test_revoke_removes_only_its_private_rows_across_restart(self):
        self.enroll()
        self.both()
        self.assertEqual(self.read(), checked("A", "B"))
        self.assertEqual(device.revoke(self.db, "A"), {"status": "revoked"})
        with device.device(self.db) as state:
            self.assertEqual(set(state["watches"]), {"B"})
        with self.assertRaises(ValueError):
            device.revoke(self.db, "A")
        self.assertEqual(
            json.loads(device.Session(self.db, self.sheet).read()), checked("B")
        )
        device.revoke(self.db, "B")
        self.assertEqual(self.read(), EMPTY)


class DeviceSession(DeviceFixture):
    def setUp(self):
        super().setUp()
        self.enroll()
        self.session = device.Session(self.db, self.sheet)

    def subscribe(self, key):
        result = rpc(
            self.session,
            "subscriptions/listen",
            key,
            notifications={"resourceSubscriptions": [URI]},
        )
        self.assertEqual(result["method"], "notifications/subscriptions/acknowledged")
        self.assertEqual(
            result["params"],
            {
                "notifications": {"resourceSubscriptions": [URI]},
                "_meta": {"io.modelcontextprotocol/subscriptionId": key},
            },
        )

    def notice(self, *keys):
        self.assertEqual(
            self.session.updates(),
            [
                {
                    "jsonrpc": "2.0",
                    "method": "notifications/resources/updated",
                    "params": {
                        "uri": URI,
                        "_meta": {"io.modelcontextprotocol/subscriptionId": key},
                    },
                }
                for key in keys
            ],
        )
        self.assertEqual(self.session.updates(), [])

    def test_restrict_resource_and_reject_limit_input(self):
        resources = rpc(self.session, "resources/list")["result"]["resources"]
        self.assertEqual([x["uri"] for x in resources], [URI])
        for uri in (
            "offerwatch://local/board",
            URI + "/A",
            URI + "?limit=2",
            "file:///private",
        ):
            with self.subTest(uri=uri):
                self.assertIn("error", rpc(self.session, "resources/read", uri=uri))
                self.assertIn(
                    "error",
                    rpc(
                        self.session,
                        "subscriptions/listen",
                        notifications={"resourceSubscriptions": [uri]},
                    ),
                )
        self.assertIn(
            "error", rpc(self.session, "resources/read", uri=URI, budget=100000)
        )
        for method in ("tools/call", "tools/list", "resources/write"):
            self.assertEqual(rpc(self.session, method)["error"]["code"], -32601)

    def test_two_listeners_expire_and_cancel_independently(self):
        self.subscribe("first")
        self.publish(line("A", 2, fee=4001), line("A", 3, until=T + 1500))
        self.subscribe("second")
        self.notice("first")
        self.clock.return_value = T + 499
        self.notice()
        self.clock.return_value = T + 500
        self.notice("first", "second")
        self.session.handle(
            {
                "jsonrpc": "2.0",
                "method": "notifications/cancelled",
                "params": {"requestId": "second"},
            }
        )
        self.publish(line("B", 2, fee=4001), line("B", 3))
        self.notice("first")
        device.revoke(self.db, "B")
        self.notice("first")

    def test_intervening_read_and_irrelevant_edits_do_not_lose_evidence(self):
        self.subscribe("reader")
        self.publish(line("A", 2, fee=4001), line("B", 2, fee=4001, available=0))
        self.notice()
        self.publish(line("C", 3))
        self.notice()
        self.publish(line("A", 3), line("B", 3))
        result = rpc(self.session, "resources/read", uri=URI)["result"]
        self.assertEqual(len(result["contents"]), 1)
        self.assertEqual(json.loads(result["contents"][0]["text"]), checked("A"))
        self.notice("reader")

    def test_error_recovery_and_revocation_when_already_invalid(self):
        self.both()
        self.subscribe("agent")
        self.sheet.write_text("invalid", encoding="ascii")
        self.notice("agent")
        device.revoke(self.db, "A")
        self.notice()
        error = rpc(self.session, "resources/read", uri=URI)["error"]
        self.assertEqual(error["code"], -32603)
        self.assertNotIn(str(self.home), json.dumps(error))
        with (
            redirect_stderr(io.StringIO()) as err,
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(device.main(["inspect", str(self.db), str(self.sheet)]), 2)
        self.assertEqual(err.getvalue(), '{"status":"hold"}\n')
        self.assertEqual(out.getvalue(), "")
        self.both()
        self.notice("agent")
        self.assertEqual(json.loads(self.session.read()), checked("B"))

    def test_revocation_after_query_triggers_another_check(self):
        self.both()
        self.subscribe("agent")
        self.notice()
        original = self.session.query

        def revoke_after_query():
            data = original()
            device.revoke(self.db, "A")
            return data

        with patch.object(self.session, "query", new=revoke_after_query):
            self.session.read()
        self.notice("agent")
        self.assertEqual(json.loads(self.session.read()), checked("B"))

    def test_replacement_on_read_cannot_silently_change_regions(self):
        self.both()
        self.subscribe("agent")
        self.publish(line("A", 3).replace("04524", "63122"))
        self.notice("agent")
        self.assertIn("error", rpc(self.session, "resources/read", uri=URI))
        self.publish(line("A", 3))
        self.notice("agent")
        self.assertEqual(json.loads(self.session.read()), checked("A"))
