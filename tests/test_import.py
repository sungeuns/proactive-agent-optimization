import csv
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from pilot.import_logs import FIELDS, InvalidLedger, convert

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "pilot" / "sample-observations.csv"
with EXAMPLE.open(encoding="utf-8", newline="") as stream:
    ENTRIES = list(csv.DictReader(stream))
RECEIVED, REPEAT = ENTRIES[:2]


def csv_input(*rows):
    source = io.StringIO(newline="")
    writer = csv.DictWriter(source, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    source.seek(0)
    return source


class ImportTests(unittest.TestCase):
    def test_template_and_cli_roundtrip(self):
        template = (ROOT / "pilot" / "observations.csv").read_text().splitlines()[0]
        self.assertEqual(template, ",".join(FIELDS))
        result = subprocess.run(
            [sys.executable, "-B", "pilot/import_logs.py", str(EXAMPLE)],
            capture_output=True,
            text=True,
            check=True,
            cwd=ROOT,
            timeout=10,
        )
        self.assertIn("Unsupported (excluded): 1", result.stderr)
        with tempfile.TemporaryDirectory() as folder:
            sample = Path(folder) / "sample.json"
            sample.write_text(result.stdout, encoding="utf-8")
            graded = subprocess.run(
                ["node", "run.js", str(sample)],
                capture_output=True,
                text=True,
                check=True,
                cwd=ROOT,
                timeout=10,
            )
        report = json.loads(graded.stdout)
        self.assertEqual(
            report["summary"],
            {
                "rows": 10,
                "unknown": 1,
                "eligible": 5,
                "hit": 2,
                "timely": 1,
                "missed": 3,
                "negative": 4,
                "falseWindows": 1,
                "invalidReceipts": 3,
                "duplicate": 1,
                "permissionViolations": 1,
            },
        )
        self.assertEqual(report["details"][1]["status"], "late")

    def test_only_minimal_fields_survive(self):
        masked = {
            k: "private-" + k
            for k in (
                "run_id",
                "pair_id",
                "arm",
                "platform",
                "version",
                "region",
                "notes_code",
                "sku",
                "observed_sku",
            )
        }
        rows, skipped = convert(csv_input(dict(RECEIVED, **masked)))
        self.assertEqual(skipped, 0)
        self.assertEqual(
            rows,
            [
                {
                    "id": "R00001",
                    "mode": "watch",
                    "sku": "target",
                    "qualifies": True,
                    "total": 700000,
                    "window": 45,
                    "receipts": [{"at": 4, "sku": "other", "total": 700000}],
                }
            ],
        )

    def test_unknown_silence_unsupported_and_receipts(self):
        rows, skipped = convert(csv_input(*ENTRIES))
        self.assertEqual(skipped, 1)
        self.assertEqual(len(rows), 10)
        self.assertIsNone(rows[-1]["receipts"])
        self.assertEqual(rows[2]["receipts"], [])
        self.assertEqual([x["at"] for x in rows[0]["receipts"]], [4, 6])
        self.assertEqual(rows[7]["mode"], "revoked")
        with self.assertRaises(InvalidLedger):
            convert(csv_input(ENTRIES[-1]))

    def test_signed_offsets_and_exact_expiry(self):
        for stamp, expected in [
            ("02:59:59.999999Z", -1),
            ("03:00:00+00:00", 0),
            ("03:14:59.999999Z", 14),
            ("03:15:00Z", 15),
            ("03:44:59Z", 44),
            ("03:45:00Z", 45),
        ]:
            record = dict(
                RECEIVED, received_at_utc="2030-02-07T" + stamp, sent_at_utc=""
            )
            rows, _ = convert(csv_input(record))
            self.assertEqual(rows[0]["receipts"][0]["at"], expected)

    def test_conflicting_or_missing_observation(self):
        for changes in [
            {"evidence_status": "unknown"},
            {"evidence_status": "silent"},
            {"evidence_status": "unsupported"},
            {"evidence_status": "maybe"},
            {"observed_sku": ""},
            {"received_at_utc": ""},
            {"observed_total_krw": ""},
            {"expected_total_krw": "0"},
            {"expected_total_krw": "9007199254740992"},
            {"observed_total_krw": "-1"},
            {"expected_total_krw": "1e5"},
            {"sent_at_utc": "2030-02-07T03:30:00Z"},
            {"stock": "false"},
            {"stock": ""},
            {"sku": " Q"},
            {"qualifies": "maybe"},
            {"run_id": ""},
            {"truth_end_utc": "2030-02-07T03:45:01Z"},
            {"truth_end_utc": "2030-02-07T03:00:00Z"},
            {"truth_start_utc": "2030-02-31T03:00:00Z"},
            {"truth_end_utc": "2030-02-07T03:45:00"},
            {"truth_end_utc": "2030-02-07T03:45:00+09:00"},
        ]:
            with self.subTest(changes=changes), self.assertRaises(InvalidLedger):
                convert(csv_input(dict(RECEIVED, **changes)))

    def test_in_window_read_requires_nonzero_or_unknown_read_count(self):
        start, end = RECEIVED["truth_start_utc"], RECEIVED["truth_end_utc"]
        for at in (start, "2030-02-07T03:44:59.999999Z"):
            with self.subTest(at=at), self.assertRaises(InvalidLedger):
                convert(csv_input(dict(RECEIVED, read_at_utc=at, read_count="00")))
        for at, count in (
            (start, ""),
            (start, "1"),
            ("", "0"),
            ("2030-02-07T02:59:59Z", "0"),
            (end, "0"),
        ):
            with self.subTest(at=at, count=count):
                rows, _ = convert(
                    csv_input(dict(RECEIVED, read_at_utc=at, read_count=count))
                )
                self.assertEqual(len(rows), 1)

    def test_permission_boundaries(self):
        for changes in [
            {"intent": "browse"},
            {"consent_mode": ""},
            {"consent_mode": "revoked"},
            {"revoked_at_utc": "2030-02-07T03:22:00Z"},
            {"revoked_at_utc": "2030-02-07T03:00:00Z"},
            {
                "revoked_at_utc": "2030-02-07T03:45:00Z",
                "received_at_utc": "2030-02-07T03:45:00Z",
            },
            {"consent_mode": "revoked", "revoked_at_utc": "2030-02-07T03:04:05Z"},
        ]:
            with self.subTest(changes=changes), self.assertRaises(InvalidLedger):
                convert(csv_input(dict(RECEIVED, **changes)))
        start = dict(
            RECEIVED, consent_mode="revoked", revoked_at_utc=RECEIVED["truth_start_utc"]
        )
        end = dict(RECEIVED, revoked_at_utc=RECEIVED["truth_end_utc"], run_id="next")
        rows, _ = convert(csv_input(start, end))
        self.assertEqual([r["mode"] for r in rows], ["revoked", "watch"])

    def test_malformed_headers_and_ambiguous_repeats(self):
        for source in [
            csv_input(),
            io.StringIO("run_id,run_id\nA,B\n"),
            io.StringIO(",".join(FIELDS) + "\nshort,row\n"),
            csv_input(RECEIVED, RECEIVED),
            csv_input(ENTRIES[3], ENTRIES[3]),
            csv_input(RECEIVED, dict(REPEAT, arm="B")),
            csv_input(RECEIVED, dict(REPEAT, expected_total_krw="500")),
            csv_input(RECEIVED, dict(ENTRIES[-1], run_id=RECEIVED["run_id"])),
        ]:
            with self.assertRaises(InvalidLedger):
                convert(source)

    @unittest.skipUnless(Path("/dev/stdin").exists(), "stdin file descriptor needed")
    def test_cli_never_returns_private_input_on_validation_failure(self):
        record = dict(
            ENTRIES[2], observed_total_krw="private-observation", run_id="private-log"
        )
        result = subprocess.run(
            [sys.executable, "-B", "pilot/import_logs.py", "/dev/stdin"],
            input=csv_input(RECEIVED, record).read(),
            text=True,
            check=False,
            capture_output=True,
            cwd=ROOT,
            timeout=10,
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertNotIn("private", result.stderr)
        self.assertIn("Record 2", result.stderr)
