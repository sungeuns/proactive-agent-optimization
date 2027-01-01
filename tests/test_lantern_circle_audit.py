import itertools
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import lantern_circle_audit as app

HEADER = ",".join(app.HEADER)
FIRST = app.SAMPLE.read_text(encoding="utf-8").splitlines()[1].split(",")


def fixture(**changes):
    fields = dict(zip(app.HEADER, FIRST))
    fields.update(changes)
    return (HEADER + "\n" + ",".join(fields.values()) + "\n").encode()


class Audit(unittest.TestCase):
    def test_net_gain_hides_loss(self):
        data = app.SAMPLE.read_bytes()
        doc = app.audit(data)
        self.assertEqual(
            (doc["old_valid"], doc["new_valid"], doc["paired_eligible"]), (2, 3, 5)
        )
        self.assertEqual(
            doc["paired"], {"both": 1, "lost": 1, "gained": 2, "neither": 1}
        )
        self.assertEqual(doc["loss_reason"]["expired"], 1)
        self.assertEqual(doc["incomplete_eligible"], 1)
        self.assertEqual(doc["controls"], 1)
        self.assertEqual(doc["observed_invalid"]["new"]["forbidden"], 1)
        self.assertEqual(app.audit(b"\xef\xbb\xbf" + data.replace(b"\n", b"\r\n")), doc)

    def test_all_pairs_and_censoring(self):
        states = {
            "valid": ("1", "1000", "297700", "1"),
            "early": ("1", "999", "297700", "1"),
            "expired": ("1", "31000", "297700", "1"),
            "wrong_price": ("1", "30999", "297699", "1"),
            "duplicate": ("2", "1000", "297700", "1"),
            "mismatch": ("1", "1000", "297700", "0"),
            "missing": ("0", "", "", ""),
        }
        for old, new, a, b in itertools.product(states, states, "01", "01"):
            with self.subTest(old=old, new=new, a=a, b=b):
                fields = dict(zip(app.HEADER[5:], (a, *states[old], b, *states[new])))
                doc = app.audit(fixture(**fields))
                ok = a == b == "1"
                self.assertEqual(doc["incomplete_eligible"], int(not ok))
                self.assertEqual(sum(doc["paired"].values()), int(ok))
                self.assertEqual(doc["old_valid"], int(ok and old == "valid"))
                self.assertEqual(doc["new_valid"], int(ok and new == "valid"))
                lost = ok and old == "valid" and new != "valid"
                self.assertEqual(doc["paired"]["lost"], int(lost))
                self.assertEqual(doc["loss_reason"].get(new, 0), int(lost))
                self.assertEqual(
                    doc["observed_invalid"]["new"].get(new, 0), int(new in app.BAD)
                )

    def test_controls(self):
        doc = app.audit(
            fixture(
                eligible="0",
                expected_krw="",
                old_complete="0",
                new_count="0",
                new_first_ms="",
                new_krw="",
                new_match="",
            )
        )
        self.assertEqual(doc["incomplete_controls"], 1)
        self.assertEqual(doc["observed_invalid"]["old"]["forbidden"], 1)
        self.assertEqual(sum(doc["observed_invalid"]["new"].values()), 0)
        self.assertEqual(doc["paired_eligible"], 0)
        self.assertEqual(app.audit(fixture(new_first_ms="30999"))["paired"]["both"], 1)

    def test_reject_malformed(self):
        for change in [
            {"eligible": "0"},
            {"eligible": "2"},
            {"start_ms": "31000"},
            {"end_ms": "999"},
            {"expected_krw": ""},
            {"expected_krw": "=1+2"},
            {"window": "user@example.org"},
            {"window": '"w00000001"'},
            {"new_count": "0"},
            {"new_count": "01"},
            {"new_count": "1000001"},
            {"new_complete": "false"},
            {"old_complete": ""},
            {"old_first_ms": "-1"},
            {"old_krw": "1e3"},
            {"new_match": ""},
            {"new_match": "２"},
            {"old_first_ms": str(2**53)},
            {"new_first_ms": "9" * 200},
            {"old_count": "0", "old_first_ms": "", "old_krw": "", "old_match": "1"},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                app.audit(fixture(**change))
        for raw in (
            b"",
            b"\xff",
            HEADER.encode(),
            fixture() + b"\n",
            fixture() + fixture().splitlines()[1],
            fixture().replace(b"\n", b"\r"),
            fixture().replace(b"window", b"phone"),
            fixture().replace(b"w00000001", b"w00000001,"),
        ):
            with self.assertRaises(ValueError):
                app.audit(raw)

    def test_command_no_identifiers_on_either_path(self):
        def run(*args):
            return subprocess.run(
                [sys.executable, "-B", "-I", app.__file__, *args],
                cwd=tmp,
                capture_output=True,
                text=True,
                check=False,
            )

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "private-window.csv"
            path.write_bytes(fixture())
            for args in ((), (path,)):
                res = run(*args)
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertNotIn("w00000001", res.stdout)
                self.assertNotIn("297700", res.stdout)
                self.assertEqual(json.loads(res.stdout)["rows"], 1 if args else 7)
            path.write_bytes(fixture(window="sensitive"))
            for args in ((path,), (path, path), (tmp,)):
                res = run(*args)
                self.assertEqual(res.returncode, 2)
                self.assertFalse(res.stdout)
                self.assertNotIn("sensitive", res.stderr)
                self.assertNotIn("private-window", res.stderr)
                self.assertNotIn(tmp, res.stderr)
