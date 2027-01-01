"""Exercise the archive from outside the checkout with fresh local databases."""

import base64
import hashlib
import io
import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import lantern_latch_pulse_tail_kit as kit

DB = "device.db"
RESPONSE = "response.json"
FOUR = {
    "BOOK": {"origin": 3, "through": 4, "total": 99000},
    "BAG": {"origin": 2, "through": 4, "total": 99000},
}
FIVE = {"MUG": {"origin": 5, "through": 5, "total": 99000}}


class TailSession(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = kit.build()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / kit.NAME).write_bytes(self.archive)
        with zipfile.ZipFile(io.BytesIO(self.archive)) as pyz:
            for filename in ["budgets.json", *(f"day{i}.csv" for i in range(1, 6))]:
                (self.root / filename).write_bytes(pyz.read("example/" + filename))
        self.device = self.root / DB
        self.response = self.root / RESPONSE

    def cli(self, *args, fail=False):
        process = subprocess.run(
            ["python3", "-I", "-B", kit.NAME, *args],
            cwd=self.root,
            capture_output=True,
            timeout=10,
            check=False,
        )
        if fail:
            self.assertNotEqual(process.returncode, 0, args)
            self.assertEqual(process.stdout, b"")
            for token in (b"Traceback", b"BOOK", b"99000", b"100000"):
                self.assertNotIn(token, process.stderr)
            return None
        self.assertEqual(process.returncode, 0, (args, process.stderr))
        self.assertEqual(process.stderr, b"")
        return process.stdout

    def result(self, *args):
        data = json.loads(self.cli(*args))
        self.assertIs(data["may_display"], False)
        self.assertIs(data["sent"], False)
        return data

    def enroll(self):
        return self.result(
            "enroll",
            "--series",
            "Example",
            "--seq",
            "1",
            DB,
            "budgets.json",
            "day1.csv",
        )

    def answer(self, after=1, through=4, series="Example", first=None):
        files = [f"day{i}.csv" for i in range(after, through + 1)]
        if first:
            files[0] = first
        raw = self.cli("answer", "--series", series, "--after", str(after), *files)
        self.assertIsInstance(json.loads(raw), dict)
        self.response.write_bytes(raw)
        return raw

    def review(self, t):
        return self.result("review", "--through", str(t), DB, RESPONSE)

    def test_lost_exports_reentry_and_duplicate_after_process_restart(self):
        enrolled = self.enroll()
        self.assertEqual(
            (enrolled["status"], enrolled["through"], enrolled["pending"]),
            ("enrolled", 1, {}),
        )
        self.assertEqual(self.device.stat().st_mode & 0o077, 0)
        self.answer()
        self.assertEqual(
            self.review(4),
            {
                "status": "updated",
                "through": 4,
                "pending": FOUR,
                "may_display": False,
                "sent": False,
            },
        )
        duplicate = self.review(4)
        self.assertEqual((duplicate["status"], duplicate["pending"]), ("duplicate", {}))
        status = self.result("status", DB)
        self.assertEqual((status["through"], status["pending"]), (4, FOUR))
        previous = self.response.read_bytes()
        self.answer(4, 5)
        self.assertEqual(self.review(5)["pending"], FIVE)
        self.response.write_bytes(previous)
        self.cli("review", "--through", "4", DB, RESPONSE, fail=True)
        self.assertEqual(self.result("status", DB)["pending"], FIVE)

    def test_wrong_through_series_and_anchor_cannot_replace_state(self):
        self.enroll()
        before = self.device.read_bytes()
        valid = self.answer()
        for through in ("3", "5"):
            self.cli("review", "--through", through, DB, RESPONSE, fail=True)
            self.assertEqual(before, self.device.read_bytes())
        self.answer(series="Elsewhere")
        self.cli("review", "--through", "4", DB, RESPONSE, fail=True)
        self.answer(after=2)
        self.cli("review", "--through", "4", DB, RESPONSE, fail=True)
        original = (self.root / "day1.csv").read_bytes()
        for changed in (
            original.replace(b"BOOK,95000", b"BOOK,96000"),
            original.replace(b"T09:00:00", b"T08:00:00"),
        ):
            self.assertNotEqual(changed, original)
            (self.root / "foreign.csv").write_bytes(changed)
            self.answer(first="foreign.csv")
            self.cli("review", "--through", "4", DB, RESPONSE, fail=True)
        self.assertEqual(before, self.device.read_bytes())
        self.response.write_bytes(valid)
        self.assertEqual(self.review(4)["pending"], FOUR)

    def test_nonoverwrite_and_malformed_response_are_atomic(self):
        self.enroll()
        valid = self.answer()
        before = self.device.read_bytes()
        self.cli(
            "enroll",
            "--series",
            "Other",
            "--seq",
            "1",
            DB,
            "budgets.json",
            "day1.csv",
            fail=True,
        )
        for malformed in (
            b"",
            b"[]",
            b"{",
            b"null",
            b'{"series":"Example","series":"Example"}',
            json.dumps(json.loads(valid) | {"extra": True}).encode(),
        ):
            self.response.write_bytes(malformed)
            self.cli("review", "--through", "4", DB, RESPONSE, fail=True)
            self.assertEqual(before, self.device.read_bytes())
        self.response.write_bytes(valid)
        self.assertEqual(self.review(4)["pending"], FOUR)

    def test_public_answer_is_independent_of_private_device_and_budgets(self):
        initial = self.answer()
        self.assertFalse(self.device.exists())
        (self.root / "budgets.json").write_text('{"BOOK":99993}')
        self.enroll()
        self.assertEqual(self.answer(), initial)
        self.assertNotIn(b"99993", initial)
        self.assertEqual(self.review(4)["pending"], {"BOOK": FOUR["BOOK"]})

    def test_only_an_explicit_quiet_frame_can_advance_the_cursor(self):
        self.enroll()
        original = (self.root / "day1.csv").read_bytes()
        (self.root / "day2.csv").write_bytes(
            original.replace(b"2025-01-01", b"2025-01-02")
        )
        raw = self.answer(1, 2)
        doc = json.loads(raw)["doc"]
        self.assertEqual(base64.b64decode(doc["body"]), bytes([87, 2, 4, 1, 0]))
        before = self.device.read_bytes()
        for body in ("", "!", base64.b64encode(bytes([87, 2, 4, 1, 1])).decode()):
            # Use a correctly serialized envelope to test the payload parser.
            changed = doc | {"body": body}
            data = json.dumps(changed, sort_keys=True, separators=(",", ":")).encode()
            envelope = {"doc": changed, "stamp": hashlib.sha256(data).hexdigest()}
            self.response.write_text(json.dumps(envelope))
            self.cli("review", "--through", "2", DB, RESPONSE, fail=True)
            self.assertEqual(before, self.device.read_bytes())
        self.response.write_bytes(raw)
        updated = self.review(2)
        self.assertEqual((updated["through"], updated["pending"]), (2, {}))
        self.answer(2, 3)
        self.assertEqual(
            self.review(3)["pending"],
            {k: {"origin": 3, "through": 3, "total": 99000} for k in ("BAG", "TEA")},
        )

    def test_seller_requires_ordered_distinct_observations(self):
        for files in (
            ("day1.csv",),
            ("day2.csv", "day1.csv"),
            ("day1.csv", "day1.csv"),
        ):
            self.cli("answer", "--series", "Example", "--after", "1", *files, fail=True)
        self.assertFalse(self.device.exists())

    def test_withdrawal_is_terminal(self):
        self.enroll()
        self.answer()
        self.review(4)
        removed = self.result("withdraw", DB)
        self.assertEqual((removed["status"], removed["pending"]), ("withdrawn", {}))
        self.answer(4, 5)
        self.assertEqual(self.review(5)["status"], "withdrawn")
        status = self.result("status", DB)
        self.assertEqual((status["status"], status["pending"]), ("withdrawn", {}))
        self.cli(
            "enroll",
            "--series",
            "Example",
            "--seq",
            "1",
            DB,
            "budgets.json",
            "day1.csv",
            fail=True,
        )
