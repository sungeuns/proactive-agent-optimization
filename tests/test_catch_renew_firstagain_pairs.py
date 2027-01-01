"""Check compact totals against the earlier amount-and-fee oracle."""

import collections
import itertools
import json
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from optional import catch_renew_firstagain_pairs as study
from tests.test_catch_renew_firstagain_history import oracle, tsv


def totals(track, offset):
    original = oracle(track, offset)
    if original is None:
        return None
    merged = oracle([(p + f, 0) for p, f in track], offset)
    return merged[:7] + original[7:]


class Paired(unittest.TestCase):
    def test_compact(self):
        result = study.check()
        self.assertEqual(result["integers"], [40, 35])
        for yearly in result["panels"].values():
            for row in yearly["14"].values():
                for k in ["recent", "equalTotals", "higher"]:
                    self.assertEqual(row[k]["16"]["right"], row["live"])

    def test_report(self):
        data = study.check()["panels"]
        path = study.source.ROOT / "research/catch-renew-firstagain-pairs.ko.md"
        lines = [r for r in path.read_text().splitlines() if r.startswith("| 20")]
        expected = []
        for h, label in [("24", "시간별"), ("14", "일별")]:
            for k, year in [("1", 2014), ("2", 2015)]:
                r = data[k][h]["-5"]
                values = [
                    r["live"],
                    r["equalPairs"]["8"]["right"],
                    r["higher"]["8"]["right"],
                    *[r[n]["16"]["right"] for n in ("recent", "equalTotals", "higher")],
                    *[r["online"][m]["16"] for m in "ABC"],
                ]
                expected.append(
                    f"| {year} {label} | " + " | ".join(f"{v:,}" for v in values) + " |"
                )
        self.assertEqual(lines, expected)

    def test_changed_composition(self):
        track = [(100, 0), (95, 0), (96, 0)] + [(95 - j % 2, j % 2) for j in range(22)]
        self.assertEqual(len(track), 25)
        self.assertEqual(oracle(track, -5)[3], 23)
        self.assertEqual(totals(track, -5)[3], 2)
        self.assertEqual(totals(track, -5)[1], 1)

    def test_corruption(self):
        raw = json.loads(study.RAW.read_bytes())
        raw["online"]["1"]["24"]["-5"]["A"]["rows"] = 0
        with self.assertRaises(ValueError):
            study.summarize(raw)

    @unittest.skipUnless(shutil.which("g++"), "requires g++ for source audit")
    def test_raw_pairs(self):
        traces = []
        for seq in itertools.product([(95, 0), (93, 2), (96, 0), (90, 3)], repeat=4):
            traces.append(
                [(100, 0), (95, 0)]
                + [seq[0]] * 6
                + [seq[1]] * 7
                + [seq[2]] * 9
                + [seq[3]]
            )
        traces.append(
            [(100, 0), (95, 0), (96, 0)] + [(95 - j % 2, j % 2) for j in range(22)]
        )
        traces.append([(100, 0), (95, 0)] + [(p, 0) for p in range(96, 73, -1)])
        first = 16328 * 86400 + 23 * 3600
        lines = [
            tsv(str(i), first + j * 3600, p, f)
            for i, track in enumerate(traces)
            for j, (p, f) in enumerate(track)
        ]
        body = study.capture.unit()
        with (
            tempfile.TemporaryDirectory() as root,
            patch.object(study.source, "translation_unit", return_value=body),
        ):
            exe = study.source.compile_reducer(root)
            raw = subprocess.run(
                [exe, "1"],
                input="".join(lines),
                text=True,
                capture_output=True,
                check=True,
            )
        result = study.source.parse(raw.stdout)
        for offset in study.history.OFFSETS:
            oracle_rows = collections.Counter(totals(track, offset) for track in traces)
            expected = [list(r) + [n] for r, n in sorted(oracle_rows.items())]
            self.assertEqual(result["tables"]["24"][str(offset)], expected)
        self.assertGreater(result["online"]["24"]["-5"]["A"]["evicted"], 0)
