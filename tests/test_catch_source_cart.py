"""Public observation and private checkout binding across independent events."""

import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from optional.catch_kit import source_app
from tools import offerwatch_catch_source_cart as cart

device, wake = cart.device, cart.wake


def body(high=120000, low=99000, extra=None):
    rows = [[100, {"BOOK": high}], [101, {"BOOK": low}]]
    if extra is not None:
        rows.append([102, {"BOOK": extra}])
    return b"".join(
        wake.ring.pages.publish("Store", rows[max(0, i - 1) : i + 1]) + b"\n"
        for i in range(len(rows))
    )


class SourceCart(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.db = self.root / "private.db"
        self.path = self.root / "public.jsonl"
        self.path.write_bytes(body())
        self.base = {
            "profile": "KR-single-no-extras-v1",
            "series": "Store",
            "saved": 101040,
            "sale": 112000,
            "consent": True,
            "sha256": wake.ring.follow.stamp(body()),
        }
        self.cart = {
            "sku": "BOOK",
            "currency": "KRW",
            "quantity": 1,
            "stock": True,
            "unit": 95000,
            "fee": 4000,
            "total": 99000,
            "at": 101300,
            "end": 101400,
            "until": 112000,
        }
        self.claim(self.db)

    def claim(self, db):
        user = {"series": "Store", "sku": "BOOK", "cap": 100000, "stop": 500}
        device.handle(db, ["arm", 99900], user)
        result = wake.consume(db, wake.Snapshot("Store", 101, body()), lambda: 101060)
        self.assertEqual(result["status"], "fetch")

    def submit(self, op, data, at, db=None):
        with patch.object(wake, "millis", return_value=at):
            return cart.handle(op, db or self.db, "Store", self.path, data)

    def checkout(self, db=None):
        result = self.submit("confirm", self.base, 101200, db)
        self.assertEqual(result["status"], "checkout")
        self.assertEqual(result["sha256"], self.base["sha256"])
        self.assertEqual(result["profile"], cart.PROFILE)
        self.assertEqual(result["checked_ms"], 101200)
        self.assertRegex(result["request"], r"^[a-f0-9]{32}$")
        self.assertNotIn("cap", result)
        for key in ("sent", "scheduled", "may_display"):
            self.assertIs(result[key], False)
        return self.base | {"request": result["request"], "cart": self.cart.copy()}

    def test_exact_cart_once_without_changing_public_file(self):
        data = self.checkout()
        result = self.submit("quote", data, 101450)
        self.assertEqual(
            result,
            device.view(
                "local_card",
                sku="BOOK",
                total=99000,
                currency="KRW",
                issued_ms=101450,
                start_before_ms=102410,
                duration_ms=3500,
                remove_by_ms=106040,
            ),
        )
        self.assertEqual(self.submit("quote", data, 101451), device.view("spent"))
        self.assertEqual(self.path.read_bytes(), body())

    def test_cli_shape_rejects_unknown_fields_duplicate_keys_and_input_clock(self):
        original = self.db.read_bytes()
        extra = [
            self.base | {"now": 101200},
            self.base | {"secret": "unexpected"},
            self.base | {"consent": 1},
            self.base | {"saved": True},
            self.base | {"series": "Other"},
            self.base | {"profile": "Other"},
        ]
        inputs = [wake.encode(row) for row in extra]
        inputs.extend(
            [
                wake.encode(self.base)[:-1] + b',"consent":true}',
                b" " * 4096 + wake.encode(self.base),
            ]
        )
        for data in inputs:
            with (
                self.subTest(size=len(data)),
                patch("sys.stdin", SimpleNamespace(buffer=io.BytesIO(data))),
                self.assertRaises(ValueError),
            ):
                cart.command(["confirm", self.db, "Store", self.path])
        self.assertEqual(self.db.read_bytes(), original)
        self.checkout()

    def test_cli_command_reads_only_private_stdin(self):
        def call(op, info, at):
            with (
                patch(
                    "sys.stdin", SimpleNamespace(buffer=io.BytesIO(wake.encode(info)))
                ),
                patch.object(wake, "millis", return_value=at),
            ):
                return cart.command([op, self.db, "Store", self.path])

        check = call("confirm", self.base, 101200)
        data = self.base | {"request": check["request"], "cart": self.cart}
        self.assertEqual(call("quote", data, 101450)["status"], "local_card")

    def test_isolated_cli_uses_host_clock_and_persists_across_processes(self):
        app = self.root / "OfferWatch-Source.pyz"
        app.write_bytes(source_app())
        db = self.root / "real-clock.db"

        def call(op, payload, code=0):
            run = subprocess.run(
                [sys.executable, "-I", "-B", "-S", app, op, db, "Store", self.path],
                input=wake.encode(payload),
                capture_output=True,
                check=False,
                env={},
                cwd=self.root,
                timeout=5,
            )
            self.assertEqual(run.returncode, code)
            self.assertEqual(run.stderr, b"hold\n" if code else b"")
            if code:
                self.assertEqual(run.stdout, b"")
                return {}
            return json.loads(run.stdout)

        saved = wake.millis()
        end = saved // 1000
        user = {"series": "Store", "sku": "BOOK", "cap": 100000, "stop": end + 90}
        device.handle(db, ["arm", (end - 2) * 1000], user)
        tables = [[end - 1, {"BOOK": 120000}], [end, {"BOOK": 99000}]]
        raw = b"".join(
            wake.ring.pages.publish("Store", rows) + b"\n"
            for rows in [tables[:1], tables]
        )
        self.path.write_bytes(raw)
        permit = wake.consume(db, wake.Snapshot("Store", end, raw))
        self.assertEqual(permit["status"], "fetch")
        info = self.base | {
            "saved": saved,
            "sale": saved + 12000,
            "sha256": wake.ring.follow.stamp(raw),
        }
        approval = call("confirm", info)
        self.assertEqual(approval["status"], "checkout")
        quote = self.cart | {
            "at": wake.millis(),
            "end": wake.millis(),
            "until": info["sale"],
        }
        reply = info | {"request": approval["request"], "cart": quote}
        self.assertEqual(call("quote", reply)["status"], "local_card")
        self.assertEqual(call("quote", reply)["status"], "spent")
        call("quote", reply | {"now": saved}, 2)

    def test_bound_token_is_not_the_raw_finish_key(self):
        data = self.checkout()
        with closing(sqlite3.connect(self.db)) as conn:
            state = json.loads(conn.execute("SELECT state FROM device").fetchone()[0])
        self.assertNotEqual(data["request"], state["request"])
        wrong = data | {"request": state["request"]}
        with self.assertRaises(ValueError):
            self.submit("quote", wrong, 101450)
        self.assertEqual(self.submit("quote", data, 101451)["status"], "local_card")

    def test_cross_watch_pairing_is_refused_for_identical_public_bytes(self):
        peer = self.root / "peer.db"
        self.claim(peer)
        a = self.checkout()
        b = self.checkout(peer)
        self.assertNotEqual(a["request"], b["request"])
        with self.assertRaises(ValueError):
            self.submit("quote", a, 101450, peer)
        self.assertEqual(self.submit("quote", b, 101450, peer)["status"], "local_card")

    def test_no_confirmation_before_fetch_and_no_second_approval(self):
        path = self.root / "armed.db"
        device.handle(
            path,
            ["arm", 99900],
            {"series": "Store", "sku": "BOOK", "cap": 100000, "stop": 500},
        )
        with self.assertRaises(ValueError):
            self.submit("confirm", self.base, 101200, path)
        self.checkout()
        with self.assertRaises(ValueError):
            self.submit("confirm", self.base, 101201)

    def test_source_timestamp_cannot_be_newer_than_receipt(self):
        result = self.submit("confirm", self.base | {"saved": 101080}, 101200)
        self.assertEqual(result, device.view("changed"))

    def test_saved_second_and_journal_end_must_align(self):
        result = self.submit("confirm", self.base | {"saved": 100999}, 101200)
        self.assertEqual(result, device.view("changed"))

    def test_wrong_full_digest_closes_claim(self):
        self.assertEqual(
            self.submit("confirm", self.base | {"sha256": "f" * 64}, 101200),
            device.view("changed"),
        )
        self.assertEqual(
            self.submit("confirm", self.base, 101205), device.view("changed")
        )

    def test_same_end_rewrite_cannot_replace_approved_digest(self):
        data = self.checkout()
        other = body(98000)
        self.assertEqual(other.splitlines()[-1], body().splitlines()[-1])
        self.path.write_bytes(other)
        with self.assertRaises(ValueError):
            self.submit(
                "quote", data | {"sha256": wake.ring.follow.stamp(other)}, 101450
            )
        self.assertEqual(self.submit("quote", data, 101451), device.view("changed"))
        self.path.write_bytes(body())
        self.assertEqual(self.submit("quote", data, 101452), device.view("changed"))

    def test_appended_price_and_deleted_or_truncated_source(self):
        for i, raw in enumerate((body(extra=120000), body()[:-1], None)):
            with self.subTest(case=i):
                db = self.root / str(i)
                self.claim(db)
                data = self.checkout(db)
                if raw is None:
                    self.path.unlink()
                else:
                    self.path.write_bytes(raw)
                self.assertEqual(
                    self.submit("quote", data, 102050, db), device.view("changed")
                )
                self.path.write_bytes(body())

    def test_privacy_and_nonregular_paths(self):
        self.db.chmod(0o644)
        with self.assertRaises(ValueError):
            self.submit("confirm", self.base, 101200)
        self.db.chmod(0o600)
        original = self.root / "backup"
        self.path.rename(original)
        self.path.symlink_to(original)
        self.assertEqual(
            self.submit("confirm", self.base, 101200), device.view("changed")
        )

    def test_revocation_still_works_after_source_disappears(self):
        data = self.checkout()
        self.path.unlink()
        result = self.submit("quote", {"consent": False}, 101450)
        self.assertEqual(result, device.view("withdrawn"))
        self.path.write_bytes(body())
        self.assertEqual(self.submit("quote", data, 101451), device.view("withdrawn"))

    def test_no_permission_no_checkout(self):
        self.assertEqual(
            self.submit("confirm", self.base | {"consent": False}, 101200),
            device.view("withdrawn"),
        )

    def test_out_of_scope_cart_or_expired_terms_never_issue_card(self):
        for i, fields in enumerate(
            [
                {"stock": False},
                {"sku": "PEN"},
                {"currency": "USD"},
                {"quantity": True},
                {"total": 95000, "fee": 0},
                {"unit": 95001},
                {"at": 101199},
                {"end": 101451},
                {"until": 113000},
                {"discount": 1},
            ]
        ):
            with self.subTest(fields=fields):
                db = self.root / str(i)
                self.claim(db)
                response = self.checkout(db)
                response["cart"].update(fields)
                self.assertEqual(
                    self.submit("quote", response, 101450, db), device.view("cart")
                )

    def test_changed_sale_must_be_reported(self):
        response = self.checkout()
        self.assertEqual(
            self.submit("quote", response | {"sale": 113000}, 101450),
            device.view("changed"),
        )

    def test_too_little_time_before_confirm_is_terminal(self):
        self.assertEqual(self.submit("confirm", self.base, 102410), device.view("late"))

    def test_file_race_is_detected_during_verification_and_after_commit(self):
        original = cart.source.load
        for i in (2, 3):
            with self.subTest(read=i):
                db = self.root / str(i)
                self.claim(db)
                data = self.checkout(db)
                reads = 0

                def move(path, change_at=i):
                    nonlocal reads
                    reads += 1
                    if reads == change_at:
                        path.write_bytes(body(98000))
                    return original(path)

                with patch.object(cart.source, "load", move):
                    result = self.submit("quote", data, 101450, db)
                self.assertEqual(result, device.view("changed"))
                self.path.write_bytes(body())
                self.assertIn(
                    self.submit("quote", data, 101451, db)["status"],
                    ["changed", "spent"],
                )

    def test_commit_delay_suppresses_handoff(self):
        with patch.object(wake, "millis", side_effect=[101200, 101250, 102410]):
            result = cart.handle("confirm", self.db, "Store", self.path, self.base)
        self.assertEqual(result, device.view("late"))
        self.assertEqual(
            device.handle(self.db, ["status", 102420]), device.view("withdrawn")
        )

    def test_cart_cannot_start_during_validation(self):
        with patch.object(wake, "millis", side_effect=[101200, 101350, 101360, 101361]):
            reply = cart.handle("confirm", self.db, "Store", self.path, self.base)
        self.assertEqual(reply["checked_ms"], 101350)
        result = self.submit(
            "quote",
            self.base | {"request": reply["request"], "cart": self.cart},
            101450,
        )
        self.assertEqual(result, device.view("cart"))

    def test_withdrawal_after_confirmation_commit(self):
        original = cart.source.load
        calls = 0

        def withdraw(path):
            nonlocal calls
            calls += 1
            if calls == 3:
                device.handle(self.db, ["withdraw"])
            return original(path)

        with patch.object(cart.source, "load", withdraw):
            self.assertEqual(
                self.submit("confirm", self.base, 101200), device.view("withdrawn")
            )

    def test_two_simultaneous_responses_only_one_card(self):
        data = self.checkout()

        def answer(_):
            return cart.handle("quote", self.db, "Store", self.path, data)["status"]

        with (
            patch.object(wake, "millis", return_value=101450),
            ThreadPoolExecutor(2) as pool,
        ):
            self.assertCountEqual(pool.map(answer, range(2)), ["local_card", "spent"])
