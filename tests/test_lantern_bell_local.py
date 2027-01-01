"""Verify store, product and sequence binding at the offline CLI boundary."""

import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from tools import lantern_bell_local as cli

ROOT = Path(__file__).resolve().parents[1]
WATCH = {"LOC01": {"id": 10, "budget": 100000}}


def snapshot(fee):
    body = json.dumps(
        {"v": 1, "items": {"LOC01": [100000, fee]}}, separators=(",", ":")
    )
    return {
        "shop": "demo",
        "code": 200,
        "tag": cli.agent.etag(body.encode()),
        "raw": body,
    }


def envelope(seq=3):
    # Match the minimal Store API projection, including one explicitly selected rate.
    krw = {"currency_code": "KRW", "currency_minor_unit": 0}
    rate = dict(
        krw,
        price="0",
        taxes="0",
        method_id="free_shipping",
        rate_id="free_shipping:1",
        selected=True,
    )
    return {
        "shop": "demo",
        "seq": seq,
        "cart": {
            "id": 10,
            "sku": "LOC01",
            "quantity": 1,
            "unit": "100000",
            "address_matches": True,
            "errors": [],
            "needs_shipping": True,
            "has_calculated_shipping": True,
            "packages": [{"id": 0, "rates": [rate]}],
            "totals": dict(
                krw,
                total_price="100000",
                total_shipping="0",
                total_tax="0",
                total_fees="0",
            ),
        },
    }


class LocalWatch(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.db = self.dir / "demo.sqlite"

    def file(self, data):
        path = self.dir / "input.json"
        path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
        return path

    def call(self, *args, shop="demo", ok=True):
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.object(sys, "argv", ["bell", str(self.db), shop, *map(str, args)]),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            if ok:
                cli.main()
                self.assertEqual(err.getvalue(), "")
                return json.loads(out.getvalue())
            with self.assertRaises(SystemExit) as ex:
                cli.main()
            self.assertEqual(ex.exception.code, 2)
            self.assertEqual(out.getvalue(), "")
            self.assertNotIn("Traceback", err.getvalue())

    def pending(self):
        self.call("join", self.file(WATCH))
        self.assertEqual(self.call("read", 1, self.file(snapshot(3000)))["check"], [])
        self.assertEqual(
            self.call("read", 3, self.file(snapshot(0)))["check"], ["LOC01"]
        )

    def test_three_processes_and_concurrent_claim(self):
        def cmd(*args):
            return [
                sys.executable,
                "-B",
                str(ROOT / "tools/lantern_bell_local.py"),
                str(self.db),
                "demo",
                *map(str, args),
            ]

        for args, data in [
            (("join",), WATCH),
            (("read", 1), snapshot(3000)),
            (("read", 3), snapshot(0)),
        ]:
            proc = subprocess.run(
                cmd(*args, self.file(data)),
                check=True,
                capture_output=True,
                timeout=15,
                cwd=self.dir,
            )
        self.assertEqual(json.loads(proc.stdout)["check"], ["LOC01"])
        command = cmd("confirm", 3, "LOC01", self.file(envelope()))
        with (
            subprocess.Popen(
                command, cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            ) as a,
            subprocess.Popen(
                command, cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            ) as b,
        ):
            lines = [p.communicate(timeout=15)[0] for p in (a, b)]
            self.assertEqual(sorted([a.returncode, b.returncode]), [0, 2])
        self.assertEqual(
            [json.loads(line)["matched_krw"] for line in lines if line], [100000]
        )
        self.assertEqual(self.call("state")["sequence"], 3)

    def test_invalid_join_publishes_nothing(self):
        invalid = [
            None,
            [],
            {},
            {"LOC01": 100000},
            {"LOC01": {"budget": 1}},
            {"A": {"id": 10, "budget": 3, "extra": 0}},
            {"LOC01": {"id": 10, "budget": 1}, "LOC02": {"id": 10, "budget": 1}},
            {"a b": {"id": 10, "budget": 1}},
            {str(n): {"id": n, "budget": 1} for n in range(1, 102)},
            b'{"X":{"id":1,"id":2,"budget":1}}',
            b"{} {}",
            b"\xff",
            b"[]" * 13000,
        ]
        for field, cases in [
            ("id", [False, True, -1, 0, "10", 2.5, 2**63, None]),
            ("budget", [True, 0, 1.5, 10**12]),
        ]:
            for bad in cases:
                entry = deepcopy(WATCH)
                entry["LOC01"][field] = bad
                invalid.append(entry)
        for value in invalid:
            with self.subTest(value=str(value)[:85]):
                self.call("join", self.file(value), ok=False)
                self.assertFalse(self.db.exists())

    def test_no_clobber_and_shop_isolation(self):
        self.pending()
        self.assertEqual(self.db.stat().st_mode & 0o077, 0)
        self.call("join", self.file({"LOC01": {"id": 11, "budget": 1}}), ok=False)
        for args in [
            ("state",),
            ("withdraw", "LOC01"),
            ("read", 4, self.file(snapshot(0))),
        ]:
            self.call(*args, shop="second", ok=False)
        self.call("confirm", 3, "LOC01", self.file(envelope()), shop="second", ok=False)
        self.assertEqual(
            self.call("confirm", 3, "LOC01", self.file(envelope()))["matched_krw"],
            100000,
        )
        self.call("confirm", 3, "LOC01", self.file(envelope()), ok=False)

    def test_bad_calls_do_not_consume_claim(self):
        self.pending()
        correct = envelope()
        bad = [
            None,
            correct["cart"],
            dict(correct, extra=1),
            dict(correct, shop="second"),
            dict(correct, seq=3.0),
            dict(correct, seq=True),
            envelope(2),
            envelope(4),
            dict(correct, cart=[]),
        ]
        for field, value in [
            ("id", 11),
            ("id", 10.0),
            ("id", None),
            ("sku", "LOC02"),
            ("quantity", True),
            ("has_calculated_shipping", False),
            ("address_matches", False),
            ("packages", []),
        ]:
            bad.append(dict(correct, cart=dict(correct["cart"], **{field: value})))
        unselected = envelope()
        unselected["cart"]["packages"][0]["rates"][0]["selected"] = False
        bad.append(unselected)
        for item in bad:
            self.call("confirm", 3, "LOC01", self.file(item), ok=False)
        self.call("confirm", 2, "LOC01", self.file(envelope(2)), ok=False)
        self.call("confirm", 4, "LOC01", self.file(envelope(4)), ok=False)
        self.call("confirm", 3, "OTHER", self.file(correct), ok=False)
        self.assertEqual(
            self.call("confirm", 3, "LOC01", self.file(correct))["matched_krw"], 100000
        )

    def test_revalidation_retry_and_reentry(self):
        self.pending()
        again = dict(snapshot(0), code=304, raw="")
        self.assertEqual(self.call("read", 4, self.file(again))["check"], ["LOC01"])
        self.call("confirm", 3, "LOC01", self.file(envelope()), ok=False)
        self.call("confirm", 4, "LOC01", self.file(envelope(4)))
        self.assertEqual(self.call("read", 5, self.file(again))["check"], [])
        self.call("read", 6, self.file(snapshot(3000)))
        self.assertEqual(
            self.call("read", 7, self.file(snapshot(0)))["check"], ["LOC01"]
        )

    def test_read_rejections_preserve_sequence(self):
        self.call("join", self.file(WATCH))
        current = snapshot(0)
        self.call("read", 1, self.file(dict(current, raw="", code=304)), ok=False)
        self.call("read", 1, self.file(snapshot(3000)))
        for data in [
            [],
            dict(current, shop="alien"),
            dict(current, raw=0),
            dict(current, code=True),
            dict(current, tag=None),
            dict(current, code=304),
            dict(current, extra=0),
            dict(current, raw="", code=304),
            dict(current, raw='{"v":1}'),
        ]:
            self.call("read", 2, self.file(data), ok=False)
        for seq in (0, -1, 1, 10**12, "three"):
            self.call("read", seq, self.file(current), ok=False)
        self.assertEqual(self.call("state")["sequence"], 1)
        self.assertEqual(self.call("read", 2, self.file(current))["check"], ["LOC01"])

    def test_withdraw_is_atomic_and_rejects_unknown(self):
        self.pending()
        self.call("withdraw", "LOC02", ok=False)
        self.assertEqual(self.call("state")["watching"], 1)
        self.assertEqual(self.call("withdraw", "LOC01")["watching"], 0)
        self.call("withdraw", "LOC01", ok=False)
        self.call("confirm", 3, "LOC01", self.file(envelope()), ok=False)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT * FROM local_product").fetchall(), [])
            self.assertEqual(db.execute("SELECT * FROM watch").fetchall(), [])

    def test_legacy_or_missing_mapping_cannot_advance(self):
        cli.agent.initial(self.db, "demo", {"LOC01": 100000})
        self.call("read", 1, self.file(snapshot(3000)), ok=False)
        self.call("state", ok=False)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT seq FROM source").fetchone(), (0,))

    def test_symlink_and_invalid_input(self):
        fake = self.dir / "link"
        fake.symlink_to(self.file(WATCH))
        self.call("join", fake, ok=False)
        self.assertFalse(self.db.exists())
        self.call("join", self.dir, ok=False)
        self.call("join", self.file(WATCH), shop="bad/shop", ok=False)
        self.assertFalse(self.db.exists())

    def test_two_skus_same_amount_and_real_receipts(self):
        # Use the previously captured, anonymous one-item Store API probes.
        data = json.loads(
            (ROOT / "results/measured/lantern-tag-rates.json").read_bytes()
        )
        carts = [row["after"] for row in data["rows"][6:8]]
        watches = {c["sku"]: {"id": c["id"], "budget": 100000} for c in carts}
        self.call("join", self.file(watches))
        for seq, fee in [(1, 3000), (2, 0)]:
            raw = json.dumps(
                {"v": 1, "items": {sku: [100000, fee] for sku in watches}},
                separators=(",", ":"),
            )
            msg = {
                "shop": "demo",
                "code": 200,
                "tag": cli.agent.etag(raw.encode()),
                "raw": raw,
            }
            response = self.call("read", seq, self.file(msg))
        self.assertEqual(response["check"], ["LOC07", "LOC08"])
        first, second = carts
        receipt = dict(envelope(2), cart=dict(first, id=second["id"]))
        self.call("confirm", 2, "LOC07", self.file(receipt), ok=False)
        self.call("withdraw", "LOC07")
        self.call(
            "confirm", 2, "LOC07", self.file(dict(envelope(2), cart=first)), ok=False
        )
        claim = self.call(
            "confirm", 2, "LOC08", self.file(dict(envelope(2), cart=second))
        )
        self.assertEqual((claim["watching"], claim["matched_krw"]), (1, 100000))

    def test_missing_binding_does_not_commit(self):
        self.pending()
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("DELETE FROM local_product")
        self.call("read", 4, self.file(snapshot(3000)), ok=False)
        self.call("confirm", 3, "LOC01", self.file(envelope()), ok=False)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT seq FROM source").fetchone(), (3,))
            self.assertEqual(db.execute("SELECT pending FROM watch").fetchone(), (1,))

    def test_intervening_withdrawal_wins(self):
        self.pending()
        core_confirm = cli.agent.confirm

        def withdraw_first(*args):
            cli.withdraw(self.db, "demo", "LOC01")
            return core_confirm(*args)

        with patch.object(cli.agent, "confirm", side_effect=withdraw_first):
            self.call("confirm", 3, "LOC01", self.file(envelope()), ok=False)
        self.assertEqual(self.call("state")["watching"], 0)
