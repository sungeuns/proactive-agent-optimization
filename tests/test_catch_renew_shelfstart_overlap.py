"""The Woo observations come from the isolated shop. All report rows are synthetic."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import offerwatch_renew_shelfstart_overlap as app

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples/renew-shelfstart"
START = "2026-12-30T01:19:48.330Z"
END = "2026-12-30T01:19:49.772Z"
STAMP = "2026-12-30T10:19:49.621+09:00"
EXPECTED = {
    "OW-A": "matched_trigger",
    "OW-B": "no_unit_drop",
    "OW-C": "matched_zero",
    "OW-D": "ambiguous_rows",
    "OW-E": "no_unit_drop",
}


class Overlap(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.temp = Path(folder.name)
        self.paths = [
            EXAMPLES / "woo/inside.csv",
            EXAMPLES / "woo/current.csv",
            EXAMPLES / "overlap/candidates.csv",
            EXAMPLES / "overlap/simulated.csv",
        ]
        self.text = [p.read_text(encoding="utf-8-sig") for p in self.paths]

    def change(self, index, text):
        paths = self.paths.copy()
        paths[index] = self.temp / "changed.csv"
        paths[index].write_text(text, encoding="utf-8")
        return paths

    def compare(self, index, text):
        return app.compare(*self.change(index, text), START, END, "KRW")

    def cli(self, paths):
        return subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-S",
                app.__file__,
                *paths,
                "--inside-at",
                START,
                "--current-at",
                END,
                "--currency",
                "KRW",
            ],
            cwd=self.temp,
            capture_output=True,
            timeout=10,
            check=False,
        )

    def test_maps_exactly_the_cart_candidates_from_saved_first_store(self):
        proof = ROOT / "results/measured/catch-renew-shelfstart-woo.json"
        run = json.loads(proof.read_bytes())["runs"][0]
        series = run["worlds"]["plain"]
        for label, at, path in zip(("inside", "current"), (START, END), self.paths):
            stored = series[label]["export"]
            self.assertEqual(
                hashlib.sha256(path.read_bytes()).hexdigest(), stored["sha256"]
            )
            self.assertEqual(round(app.moment(at).timestamp() * 1000), stored["at"])
        actual = {}
        for sku, code in run["ids"].items():
            old, mid, now = [
                series[k]["carts"]["63122"][sku]
                for k in ("before", "inside", "current")
            ]
            if (
                now["status"] == 201
                and now["total"] <= 100000
                and any(c["status"] == 201 and c["total"] > 100000 for c in (old, mid))
            ):
                actual[str(code)] = sku
        self.assertEqual(app.candidates(self.paths[2])[0], actual)
        proc = self.cli(self.paths)
        self.assertEqual((proc.returncode, proc.stderr), (0, b""))
        self.assertEqual(json.loads(proc.stdout), EXPECTED)
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_window_excludes_prior_snapshot_includes_current_with_offsets(self):
        for instant, expected in (
            (START, "outside_window"),
            (END, "matched_trigger"),
            ("2026-12-30T01:19:49.6Z", "matched_trigger"),
            ("2026-12-30T10:19:49.772001+09:00", "outside_window"),
            ("2026-12-30T01:19:48.330001Z", "matched_trigger"),
        ):
            self.assertEqual(
                self.compare(3, self.text[3].replace(STAMP, instant))["OW-A"], expected
            )
        for start, end, currency in [
            (END, END, "KRW"),
            (END, START, "KRW"),
            (START, END, "USD"),
        ]:
            with self.assertRaises(app.Hold):
                app.compare(*self.paths, start, end, currency)

    def test_do_not_guess_missing_malformed_or_unknown_offset(self):
        for time in (
            "2026-12-30T01:19:49",
            "2026-12-30T01:19:49-00:00",
            "2026-02-29T01:19:49Z",
            "2026-12-30T01:19:49+09:69",
        ):
            with self.subTest(time=time), self.assertRaises(app.Hold):
                self.compare(3, self.text[3].replace(STAMP, time))

    def test_mapping_must_be_bijective_and_single_scope(self):
        for old, new in [
            ("00012", "00010"),
            ("SIM-103", "SIM-101"),
            ("OW-D", "ow-a"),
            (",13,", ",10,"),
            ("63122,10", "04524,10"),
            ("LabOne,OW-E", "Store,OW-E"),
        ]:
            with self.subTest(old=old), self.assertRaises(app.Hold):
                self.compare(2, self.text[2].replace(old, new))
        for i in (0, 1):
            for old, new in [
                ("OW-A", "OW-Other"),
                ("10,simple", "19,simple"),
                ("OW-A,1,visible", "OW-A,1,hidden"),
                ("visible,,,", "visible,2026-12-29,,"),
            ]:
                with self.assertRaises(app.Hold):
                    self.compare(i, self.text[i].replace(old, new))
            with self.assertRaises(app.Hold):
                self.compare(i, self.text[i] + self.text[i].splitlines()[1] + "\n")

    def test_nonmatching_rows_never_promote_to_coverage(self):
        raw = self.text[3]
        self.assertEqual(
            self.compare(3, raw.replace("00010", "10"))["OW-A"], "id_conflict"
        )
        result = self.compare(3, raw.replace("SIM-101", "SIM-103"))
        self.assertEqual(
            (result["OW-A"], result["OW-C"]), ("id_conflict", "id_conflict")
        )
        self.assertEqual(
            self.compare(3, raw.replace("97000.00", "97001"))["OW-A"], "price_mismatch"
        )
        self.assertEqual(
            self.compare(3, raw.splitlines()[0] + "\n")["OW-A"], "no_report_row"
        )
        self.assertEqual(
            self.compare(3, raw + raw.splitlines()[1] + "\n")["OW-A"], "ambiguous_rows"
        )
        self.assertEqual(
            self.compare(
                3, raw.replace("00010", "00110").replace("SIM-101", "SIM-999")
            )["OW-A"],
            "no_report_row",
        )

    def test_bad_report_values_and_extra_columns_fail_without_echo(self):
        raw = self.text[3]
        for old, new in [
            ("97000.00", "9.7e4"),
            ("96000.00", "96000.1"),
            ("97000.00", "95000"),
            (",3,", ",-1,"),
            ("00010", "=10"),
            ("CatalogItemID", "ExternalID"),
        ]:
            with self.subTest(old=old), self.assertRaises(app.Hold):
                self.compare(3, raw.replace(old, new))
        proc = self.cli(
            self.change(
                3,
                raw.replace("ProductTitle", "Email").replace(
                    "Synthetic C", "never-print@example.invalid"
                ),
            )
        )
        self.assertEqual((proc.returncode, proc.stdout), (2, b""))
        self.assertNotIn(b"never-print", proc.stderr)

    def test_report_may_omit_titles_and_reorder_columns(self):
        raw = "\ufeffFlowsTriggered,PriceDropTimestamp,OriginalPrice,ReducedPrice,CatalogItemID,ExternalID\r\n"
        self.assertEqual(
            self.compare(3, raw + f"1,{STAMP},97000,96000,SIM-101,00010\r\n")["OW-A"],
            "matched_trigger",
        )
