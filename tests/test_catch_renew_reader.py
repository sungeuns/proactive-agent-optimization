"""Checks against observed store rows, independent of the CLI output."""

import io
import json
import shutil
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from optional import catch_renew_reader as study
from tools import offerwatch_renew_reader as reader


def cli(data, *args):
    out, err = io.StringIO(), io.StringIO()
    with (
        patch("sys.stdin", io.TextIOWrapper(io.BytesIO(data))),
        redirect_stdout(out),
        redirect_stderr(err),
    ):
        code = reader.main(args)
    return code, out.getvalue(), err.getvalue()


class Reader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(
            (study.ROOT / "results/measured/catch-renew-card-380.json").read_bytes()
        )
        cls.raw = cls.data["reads"]["both"][0][3]
        cls.opts = ("--since-ms", "1798570233136", "--at-ms", "1798570276542")

    def test_originals_and_all_layouts(self):
        counts = {}
        for (
            width,
            phase,
            mode,
            group,
            name,
        ), raw, expected, targets, since, at in study.trials():
            if group not in ("original", "layout", "linked_layout"):
                continue
            with self.subTest(width=width, phase=phase, mode=mode, name=name):
                parsed = reader.read(raw)
                self.assertEqual(parsed["rows"], expected)
                self.assertEqual(reader._read(raw, source="html")["rows"], expected)
                self.assertEqual(
                    reader.candidates(parsed["rows"], since, at), targets[::-1]
                )
                counts[group] = counts.get(group, 0) + 1
        self.assertEqual(counts, {"original": 16, "layout": 128, "linked_layout": 16})

    def test_missing_history_is_distinct_from_contradiction(self):
        expected = reader.read(self.raw)["rows"]
        for group, name, raw in study.changes(self.raw, "WX-101"):
            if group == "conflict":
                with self.subTest(name=name), self.assertRaises(ValueError):
                    reader.read(raw)
            elif group == "same_error":
                self.assertNotEqual(reader.read(raw)["rows"], expected)
            else:
                parsed = reader.read(raw)
                source = {"no_html": "jsonld", "no_ld": "html", "neither": "missing"}[
                    name.rsplit("_", 1)[0]
                ]
                self.assertEqual(parsed["history"]["WX-101"], source)
                self.assertEqual(
                    parsed["history"]["WX-102"],
                    source if name.endswith("all") else "both",
                )
                self.assertEqual(parsed["rows"] == expected, source != "missing")
                result = reader.candidates(parsed["rows"], 1798570233136, 1798570276542)
                self.assertEqual(
                    len(result), {"neither_one": 4, "neither_all": 0}.get(name, 5)
                )

    def test_single_custom_card_and_deadline(self):
        sample = "<article><p>End 900</p><p>Regular 200 12000</p><h3>A</h3><p>9,000원</p></article>"
        row = reader.read(sample, 1)["rows"]
        self.assertEqual(row, [["A", 9000, 900, 200, 12000]])
        self.assertEqual(reader.candidates(row, 100, 200), ["A"])
        self.assertEqual(reader.candidates(row, 200, 201), [])
        self.assertEqual(reader.candidates(row, 100, 900), [])
        for since, at in ((100, 199), (100, 100), (200, 100), (False, 300)):
            with self.assertRaises(ValueError):
                reader.candidates(row, since, at)
        for change in (
            "9,00원",
            "09,000원",
            "9,000 USD",
            "9000.00원",
            "0원",
            "15,000원",
        ):
            with self.assertRaises(ValueError):
                reader.read(sample.replace("9,000원", change), 1)

    def test_ambiguous_records_withhold_entire_page(self):
        for a, b in [
            ('"price":95000', '"price":95000,"price":95000'),
            ('"price":95000', '"price":95000.0'),
            ('"value":0', '"value":false'),
            ("<article>", "<article hidden>"),
            ("<h2>WX-101", "<h2>WX-102"),
            ("<p>95000 KRW", "<p>95000 KRW</p><p>95000 KRW"),
            ("</article>", "</section>"),
            ('"name":"Regular"', '"name":"End"'),
            ("Regular 0 0", "Regular 0 100000"),
            ('<script type="application/ld+json">', "<script>"),
        ]:
            self.assertIn(a, self.raw)
            with self.subTest(token=b), self.assertRaises(ValueError):
                reader.read(self.raw.replace(a, b, 1))

    def test_cli_no_partial_output(self):
        code, out, err = cli(self.raw.encode(), *self.opts)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            json.loads(out)["recheck"],
            ["WX-105", "WX-104", "WX-103", "WX-102", "WX-101"],
        )
        code, out, err = cli(self.data["reads"]["plain"][0][3].encode(), *self.opts)
        self.assertEqual(json.loads(out)["recheck"], [])
        for data, args in (
            (b"", ()),
            (b"\xff", ()),
            (b"a" * 65537, ()),
            (self.raw.encode(), self.opts[:2]),
            (self.raw.encode(), ("--count", "7")),
            (self.raw.replace("95000 KRW", "95001 KRW", 1).encode(), ()),
        ):
            code, out, err = cli(data, *args)
            self.assertEqual((code, out), (1, ""))
            self.assertIn("hold", json.loads(err))


class Study(unittest.TestCase):
    def test_pinned_results_and_omission_symmetry(self):
        data = study.verify()
        self.assertEqual(sum(row["pages"] for row in data["groups"].values()), 240)
        self.assertEqual(data["groups"]["conflict"]["merge"]["hold"], 48)
        self.assertEqual(data["groups"]["same_error"]["merge"]["wrong"], 8)
        for side, reference in [("no_html", "html"), ("no_ld", "jsonld")]:
            for suffix, partial in [("one", 16), ("all", 0)]:
                row = data["variants"]["omission/" + side + "_" + suffix]
                self.assertEqual(row["merge"]["candidate_match"], 20)
                self.assertEqual(row[reference]["candidate_match"], partial)
        data["groups"]["conflict"]["merge"]["hold"] -= 1
        with self.assertRaises(ValueError):
            study.check_result(data)

    @unittest.skipUnless(shutil.which("node"), "original JS requires Node")
    def test_replay_with_the_actual_js(self):
        self.assertEqual(study.replay(), study.verify())


if __name__ == "__main__":
    unittest.main()
