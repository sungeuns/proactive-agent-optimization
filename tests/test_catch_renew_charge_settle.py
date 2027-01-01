"""The revised-total option never bypasses the original watch's identity checks."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from tools import offerwatch_renew_charge as charge
from tools import offerwatch_renew_charge_settle as lab
from tools import offerwatch_renew_choice as watch


def page(at, price):
    return {
        "shop": "demo",
        "zone": "04524",
        "at": at,
        "items": [{"sku": "OW-F", "price": price, "available": True}],
    }


def quote(item, observed=125, total=98991):
    base = {k: v for k, v in item.items() if k != "price"}
    return {**base, "observed_ms": observed, "total": total, "available": True}


class ChargeSettle(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.base = Path(root.name)
        self.db = self.base / "기기 # 1?.db"

    def setup_watch(self, *, goal="save", cap=100000, t=0):
        pref = {"sku": "OW-F", "cap": cap, "minimum": 1000, "goal": goal}
        watch.update(
            self.db,
            "enroll",
            rows=[page(100 + t, 100000)],
            prefs=[pref],
            consent=True,
            now=100 + t,
        )
        rows = [page(110 + t, 101000), page(120 + t, 98990)]
        watch.update(self.db, "scan", rows=rows, now=123 + t)
        (item,) = watch.update(self.db, "pending", now=123 + t)["items"]
        return quote(item, 125 + t)

    def settle(self, q, now=130, until=500, **kwargs):
        return lab.settle(self.db, q, until, now=now, **kwargs)

    def rescan(self, now):
        watch.update(self.db, "scan", rows=[page(now, 98990)], now=now)
        (item,) = watch.update(self.db, "pending", now=now)["items"]
        return quote(item, now)

    def test_default_requires_equal_amount_and_spends_only_the_current_token(self):
        q = self.setup_watch()
        self.assertEqual(self.settle(q), {"confirmed": False})
        self.assertFalse(self.settle(q, allow=True)["confirmed"])
        self.assertEqual(watch.update(self.db, "pending", now=130)["items"], [])
        next_q = self.rescan(131)
        self.assertNotEqual(q["token"], next_q["token"])
        self.assertFalse(
            self.settle(next_q | {"token": q["token"]}, now=132, allow=True)[
                "confirmed"
            ]
        )
        out = self.settle(next_q | {"total": 98990}, now=132)
        self.assertEqual(
            out, {"sku": "OW-F", "confirmed": True, "price": 98990, "observed_ms": 131}
        )
        self.assertFalse(self.settle(next_q, now=133, allow=True)["confirmed"])

    def test_permission_and_saving_floor(self):
        q = self.setup_watch()
        for value in [None, "true", 1, 0]:
            with self.assertRaises(ValueError):
                self.settle(q, allow=value)
        self.assertFalse(self.settle(q | {"total": 99001}, allow=True)["confirmed"])
        revised = self.rescan(131)
        result = self.settle(revised | {"total": 99000}, now=132, allow=True)
        self.assertEqual(
            result,
            {
                "confirmed": True,
                "price": 99000,
                "observed_ms": 131,
                "sku": "OW-F",
                "revised": True,
            },
        )
        self.assertEqual(
            watch.update(self.db, "scan", rows=[page(133, 87000)], now=133),
            {"count": 0},
        )

    def test_price_cap_and_cheaper_quote(self):
        q = self.setup_watch(cap=98990)
        self.assertFalse(self.settle(q, allow=True)["confirmed"])
        fresh = self.rescan(131)
        self.assertEqual(
            self.settle(fresh | {"total": 98300}, now=131, allow=True)["price"], 98300
        )

    def test_reentry_still_requires_exact_quote(self):
        q = self.setup_watch(goal="return")
        self.assertFalse(self.settle(q, allow=True)["confirmed"])
        newer = self.rescan(131)
        exact = self.settle(newer | {"total": 98990}, now=132, allow=True)
        self.assertTrue(exact["confirmed"])
        self.assertNotIn("revised", exact)

    def test_receipt_binding_and_malformed_inputs(self):
        q = self.setup_watch()
        for invalid in [
            None,
            [],
            False,
            {},
            q | {"price": 98990},
            q | {"total": 0},
            q | {"available": 1},
            q | {"total": None},
            q | {"total": True},
            q | {"total": 1.0},
            q | {"observed_ms": True},
            q | {"available": False},
            *[{k: v for k, v in q.items() if k != key} for key in q],
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.settle(invalid, allow=True)
        for field, bad in (
            ("shop", "elsewhere"),
            ("zone", "44444"),
            ("sku", "OW-B"),
            ("token", "wrong"),
            ("token", ""),
            ("at", 119),
            ("at", 123),
            ("observed_ms", 122),
            ("observed_ms", 131),
        ):
            with self.subTest(field=field, bad=bad):
                self.assertFalse(self.settle(q | {field: bad}, allow=True)["confirmed"])
        self.assertEqual(
            self.settle(q | {"observed_ms": 123}, allow=True)["price"], 98991
        )

    def test_time_boundaries_and_rollback(self):
        q = self.setup_watch()
        for until, margin in [
            (False, 0),
            (0, 0),
            (watch.MAX + 1, 0),
            (133, True),
            (200, -1),
            (200, 1.0),
        ]:
            with self.assertRaises(ValueError):
                self.settle(q, until=until, margin_ms=margin, allow=True)
        for now, until, margin in [
            (130, 130, 0),
            (130, 129, 0),
            (130, 135, 5),
            (131, 135, 5),
        ]:
            self.assertFalse(
                self.settle(q, now=now, until=until, margin_ms=margin, allow=True)[
                    "confirmed"
                ]
            )
        # Force watch clock ahead without changing the pending receipt.
        watch.update(self.db, "scan", rows=[page(120, 98990)], now=140)
        self.assertFalse(self.settle(q, now=139, allow=True)["confirmed"])
        self.assertTrue(
            self.settle(q, now=140, until=146, margin_ms=5, allow=True)["confirmed"]
        )

    def test_stale_catalog_despite_fresh_quote(self):
        q = self.setup_watch()
        now = 120 + watch.AGE
        self.assertFalse(
            self.settle(q | {"observed_ms": now}, now=now, until=now + 1, allow=True)[
                "confirmed"
            ]
        )
        fresh = self.rescan(now + 1)
        self.assertTrue(
            self.settle(fresh, now=now + 1, until=now + 2, allow=True)["confirmed"]
        )

    def test_no_stock_and_revocation_block_permission(self):
        q = self.setup_watch()
        self.assertFalse(
            self.settle(q | {"available": False, "total": None}, allow=True)[
                "confirmed"
            ]
        )
        self.assertFalse(self.settle(q, allow=True)["confirmed"])
        q = self.rescan(131)
        self.assertTrue(watch.update(self.db, "revoke", sku="OW-F", now=132)["revoked"])
        self.assertFalse(self.settle(q, now=133, allow=True)["confirmed"])
        self.assertEqual(
            watch.update(self.db, "scan", rows=[page(134, 98990)], now=134)["count"], 0
        )

    def test_concurrent_confirmation_once(self):
        q = self.setup_watch()
        begin = Barrier(4)

        def race(i):
            begin.wait(timeout=5)
            return self.settle(q | {"total": 98991 + i}, allow=True)

        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(race, range(4)))
        self.assertEqual(sum(r["confirmed"] for r in replies), 1)
        for i, r in enumerate(replies):
            if r["confirmed"]:
                self.assertEqual(r["price"], 98991 + i)
        self.assertEqual(watch.update(self.db, "pending", now=131)["items"], [])

    @unittest.skipUnless(os.name == "posix", "POSIX file modes")
    def test_alias_and_permissions(self):
        q = self.setup_watch()
        link = self.base / "link"
        link.symlink_to(self.db)
        with self.assertRaises(ValueError):
            lab.settle(link, q, 500, allow=True, now=130)
        self.db.chmod(0o644)
        with self.assertRaises(ValueError):
            self.settle(q, allow=True)
        self.db.chmod(0o600)
        os.link(self.db, self.base / "duplicate")
        with self.assertRaises(ValueError):
            self.settle(q, allow=True)

    def test_portable_cli(self):
        for module, name in (
            (lab, "settle.py"),
            (watch, "watch.py"),
            (charge, "charge.py"),
        ):
            (self.base / name).write_bytes(Path(module.__file__).read_bytes())
        offset = time.time_ns() // 1000000 - 1000
        q = self.setup_watch(t=offset)
        path = self.base / "quote.json"
        path.write_text(json.dumps(q))

        def cli(*flags):
            return subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-S",
                    "settle.py",
                    self.db.name,
                    path.name,
                    *flags,
                ],
                cwd=self.base,
                check=False,
                timeout=8,
                capture_output=True,
            )

        deadline = ("--until-ms", str(offset + 50000))
        for args in [
            (),
            (*deadline, "--accept"),
            (*deadline, "--accept-revise"),
            ("--until-ms", "0"),
        ]:
            self.assertEqual(cli(*args).returncode, 2)
        path.write_text(json.dumps(q)[:-1] + ',"total":98000}')
        self.assertEqual(cli(*deadline, "--accept-revised").returncode, 2)
        path.write_text(json.dumps(q))
        self.assertFalse(
            json.loads(cli("--until-ms", str(offset + 100), "--accept-revised").stdout)[
                "confirmed"
            ]
        )
        self.assertEqual(json.loads(cli(*deadline).stdout), {"confirmed": False})
        fresh = self.rescan(time.time_ns() // 1000000)
        path.write_text(json.dumps(fresh))
        r = cli(*deadline, "--accept-revised")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stderr, b"")
        self.assertNotIn(fresh["token"].encode(), r.stdout)
        self.assertEqual(
            json.loads(r.stdout),
            {
                "price": 98991,
                "sku": "OW-F",
                "observed_ms": fresh["observed_ms"],
                "confirmed": True,
                "revised": True,
            },
        )
        self.assertFalse(
            json.loads(cli(*deadline, "--accept-revised").stdout)["confirmed"]
        )
