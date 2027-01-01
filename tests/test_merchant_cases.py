"""Reconstruct the synthetic answer key from the plan and the draft imports."""

import csv
import io
import os
import subprocess
import sys
import unittest
from collections import Counter
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from pilot.merchant_cases import generate
from pilot.merchant_reuse import FIELDS, score
from tools.woo_dates import HEADER, review


def read(path):
    with path.open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source, strict=True))


def instant(stamp):
    return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S%z")


def contents(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class MerchantCases(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "kit"
        self.private = self.root / "private"
        generate(self.root, "ab" * 32)
        self.rows = read(self.private / "assignments.csv")

    def test_allocation_and_merchant_blinding(self):
        self.assertEqual(
            set(self.rows[0]), {"team", "campaign", "method", "sequence", "batch"}
        )
        self.assertEqual(len(self.rows), 15)
        self.assertEqual(len({row["batch"] for row in self.rows}), 15)
        first = Counter()
        for team in "ABCDE":
            a, b, c = [r for r in self.rows if r["team"] == team]
            self.assertEqual(
                [a["campaign"], b["campaign"], c["campaign"]], ["1", "1", "2"]
            )
            self.assertEqual(
                [a["sequence"], b["sequence"], c["sequence"]], ["1", "2", ""]
            )
            self.assertEqual({a["method"], b["method"]}, {"usual", "plugin"})
            self.assertEqual(c["method"], "")
            first[a["method"]] += 1
        self.assertEqual(first, {"usual": 3, "plugin": 2})
        public = self.root / "merchant"
        self.assertEqual(
            {p.relative_to(public) for p in public.rglob("*") if p.is_file()},
            {Path(r["batch"]) / "plan.csv" for r in self.rows},
        )
        if os.name == "posix":
            for folder in (self.root, self.private):
                self.assertEqual(folder.stat().st_mode & 0o077, 0)

    def test_private_schedule_can_seed_a_ledger_without_creating_evidence(self):
        sheet = io.StringIO()
        writer = csv.DictWriter(sheet, fieldnames=FIELDS)
        writer.writeheader()
        for assignment in self.rows:
            fields = {k: assignment[k] for k in FIELDS[:4]}
            writer.writerow(dict(fields, status="unobserved"))
        sheet.seek(0)
        report = score(sheet)
        self.assertEqual(report["records"], 15)
        self.assertEqual(report["first_campaign"]["tenfold_threshold"], "withheld")
        self.assertEqual(report["second_campaign"]["count_bounds"], [0, 5])
        self.assertFalse(report["adoption_verified"])

    def test_recover_all_1500_labels_without_trusting_generator(self):
        all_skus = set()
        positions = set()
        for assignment in self.rows:
            code = assignment["batch"]
            path = self.root / "merchant" / code / "plan.csv"
            raw = path.read_bytes()
            self.assertLessEqual(len(raw), 16384)
            self.assertNotIn(b'"', raw)
            counts, canonical = review(raw, "Asia/Seoul")
            self.assertEqual(counts["rows"], 100)
            self.assertEqual(canonical.encode(), raw)
            plan = read(path)
            self.assertEqual(tuple(plan[0]), HEADER)
            drafts = read(self.private / code / "import.csv")
            self.assertEqual(len(drafts), 98)
            saved = {r["SKU"]: r for r in drafts}
            self.assertEqual(len(saved), 98)
            key = read(self.private / code / "key.csv")
            cause_counts = Counter()
            disjoint = touching = 0
            for row, answer in zip(plan, key, strict=True):
                sku, start, end = row.values()
                self.assertNotIn(sku, all_skus)
                all_skus.add(sku)
                self.assertEqual(
                    [answer["SKU"], answer["planned_start"], answer["planned_end"]],
                    [sku, start, end],
                )
                draft = saved.pop(sku, None)
                if draft is None:
                    cause = "missing"
                    self.assertEqual(
                        [
                            answer["seeded_start"],
                            answer["seeded_end"],
                            answer["disjoint"],
                        ],
                        ["", "", ""],
                    )
                else:
                    self.assertEqual(
                        [
                            draft["Name"],
                            draft["Published"],
                            draft["Regular price"],
                            draft["Sale price"],
                        ],
                        [sku, "-1", "900000", "700000"],
                    )
                    times = [draft[HEADER[1]], draft[HEADER[2]]]
                    self.assertEqual(
                        times, [answer["seeded_start"], answer["seeded_end"]]
                    )
                    a, b, c, d = map(instant, (start, end, *times))
                    self.assertLess(c, d)
                    if (a, b) == (c, d):
                        cause = "match"
                    elif a == c:
                        cause = "end_only"
                    elif b == d:
                        cause = "start_only"
                    elif b - a == d - c:
                        cause = "shifted"
                    else:
                        cause = "both"
                    overlap = (min(b, d) - max(a, c)).total_seconds() + 1
                    self.assertEqual(answer["disjoint"], "1" if overlap <= 0 else "0")
                    if overlap <= 0:
                        self.assertEqual(cause, "shifted")
                        disjoint += 1
                    touching += overlap == 1
                self.assertEqual(cause, answer["cause"])
                cause_counts[cause] += 1
            self.assertFalse(saved)
            self.assertEqual(
                cause_counts,
                {
                    "match": 80,
                    "shifted": 8,
                    "start_only": 4,
                    "end_only": 4,
                    "both": 2,
                    "missing": 2,
                },
            )
            self.assertEqual((disjoint, touching), (2, 1))
            positions.add(tuple(r["cause"] for r in key))
        self.assertEqual(len(all_skus), 1500)
        self.assertEqual(len(positions), 15)

    def test_private_replay_and_no_overwrite(self):
        other = self.root.with_name("other")
        cmd = [sys.executable, "-B", "-m", "pilot.merchant_cases", str(other)]
        fresh = subprocess.run(cmd, capture_output=True, check=True)
        seed = (other / "private" / "seed.txt").read_bytes().strip()
        self.assertRegex(seed, rb"^[0-9a-f]{64}$")
        self.assertNotIn(seed, fresh.stdout + fresh.stderr)
        self.assertNotEqual(contents(self.root), contents(other))
        before = contents(other)
        retry = subprocess.run(cmd, capture_output=True, check=False)
        self.assertNotEqual(retry.returncode, 0)
        self.assertEqual(contents(other), before)
        copy = self.root.with_name("replay")
        replay = cmd[:-1] + [
            str(copy),
            "--seed-file",
            str(other / "private" / "seed.txt"),
        ]
        subprocess.run(replay, capture_output=True, check=True)
        self.assertEqual(contents(copy), before)

    def test_reject_bad_seed_without_echo_or_partial_kit(self):
        seed_file = self.root / "invalid.txt"
        seed_file.write_text("a" * 64 + "\nprivate contents", encoding="ascii")
        dest = self.root.with_name("bad")
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "pilot.merchant_cases",
                str(dest),
                "--seed-file",
                str(seed_file),
            ],
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b"private contents", result.stdout + result.stderr)
        self.assertFalse(dest.exists())
