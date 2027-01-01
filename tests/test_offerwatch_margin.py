"""Time-only inspection of saved pages. Includes captures from the Woo guest view."""

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from docs.downloads import offerwatch_margin as margin
from optional import catch_renew_margin_probe as study_probe

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = ROOT / "docs/downloads/offerwatch_margin.py"
DATA = ROOT / "results/measured"
AT = "2027-01-01T03:00:00.450Z"
END = "2027-01-01T12:00:01+09:00"
SKU = "CL-01"
CONTEXT = "https://schema.org/"
OFFER = {"@type": "Offer", "validThrough": END}
PRODUCT = {"@context": CONTEXT, "@type": "Product", "sku": SKU, "offers": [OFFER]}


def raw(data):
    return json.dumps(data).encode()


def script(data):
    return b'<script TYPE="application/ld+json">' + raw(data) + b"</script>"


def iso(time_ms):
    return datetime.fromtimestamp(time_ms / 1000, timezone.utc).isoformat(
        timespec="milliseconds"
    )


class Timing(unittest.TestCase):
    def test_strict_boundary_and_offset(self):
        inputs = (
            ("2027-01-01T03:00:00.449Z", 551, "time_to_recheck"),
            (AT, 550, "too_close"),
            ("2026-12-31T22:00:00.999-05:00", 1, "too_close"),
            (END, 0, "expired"),
            ("2027-01-01T03:00:01.001+00:00", -1, "expired"),
        )
        for at, expected, status in inputs:
            with self.subTest(at=at):
                result = margin.probe(raw(PRODUCT), SKU, at)
                self.assertEqual(result["remaining_ms"], expected)
                self.assertEqual(result["status"], status)
        self.assertEqual(
            margin.probe(script(PRODUCT), SKU, AT, 549)["status"], "time_to_recheck"
        )

    def test_start_and_impossible_window(self):
        def start(v):
            return margin.probe(
                raw(PRODUCT | {"offers": OFFER | {"validFrom": v}}), SKU, AT
            )

        self.assertEqual(start("2027-01-01T03:00:00.451Z")["status"], "not_started")
        self.assertEqual(start(AT)["status"], "too_close")
        for invalid in (END, "2027-01-02T03:00:00Z", "2027-01-01"):
            with self.assertRaises(margin.Hold):
                start(invalid)

    def test_missing_direct_expiry(self):
        other = {
            "@type": "Offer",
            "priceValidUntil": END,
            "priceSpecification": [{"validThrough": END}],
        }
        with self.assertRaisesRegex(margin.Hold, "missing_offer_validThrough"):
            margin.probe(raw(PRODUCT | {"offers": [other]}), SKU, AT)
        other.update(validThrough="2027-01-01")
        with self.assertRaisesRegex(margin.Hold, "need_precise_offer_validThrough"):
            margin.probe(raw(PRODUCT | {"offers": other}), SKU, AT)

    def test_unknown_zone_or_precision(self):
        for value in (
            "2027-01-01",
            "2027-02-29T12:00:00Z",
            "2027-01-01T12:00:00",
            END[:-6] + "-00:00",
            END[:-6] + "+14:01",
            END[:-6] + "+02:60",
            END[:-6] + ".0001Z",
            1,
            None,
        ):
            with self.subTest(value=value), self.assertRaises(margin.Hold):
                margin.probe(
                    raw(PRODUCT | {"offers": OFFER | {"validThrough": value}}), SKU, AT
                )
            with self.assertRaises(margin.Hold):
                margin.probe(raw(PRODUCT), SKU, value)
        for invalid in (-1, True, 0.5):
            with self.assertRaises(margin.Hold):
                margin.probe(raw(PRODUCT), SKU, AT, invalid)

    def test_disallows_ambiguous_and_indirect_records(self):
        for page in (
            script(PRODUCT) * 2,
            raw(PRODUCT | {"sku": "cl-01"}),
            raw(PRODUCT | {"isVariantOf": {}}),
            raw(PRODUCT | {"offers": [OFFER, OFFER]}),
            raw(PRODUCT | {"offers": OFFER | {"sku": "other"}}),
            raw(PRODUCT | {"offers": OFFER | {"@type": "AggregateOffer"}}),
            raw(PRODUCT | {"offers": {"@id": "#offer"}}),
            raw(PRODUCT | {"@context": "https://invalid.example"}),
            raw(PRODUCT).replace(
                b'"validThrough":', b'"validThrough":null,"validThrough":'
            ),
            raw(PRODUCT).replace(b'"Product"', b'["Product"]'),
            b'<script type="application/ld+json" src="unread"></script>'
            + script(PRODUCT),
            script(PRODUCT)[:-9],
            b"<template>" + script(PRODUCT) + b"</template>",
        ):
            with self.subTest(page=page[:70]), self.assertRaises(margin.Hold):
                margin.probe(page, SKU, AT)

    def test_measured_woo_script_fragments(self):
        counts = {"missing": 0, "timed": 0}
        for name in ("catch-batch", "catch-batch-repeat"):
            study = json.loads((DATA / f"{name}.json").read_bytes())
            for row in study["after_view"]:
                args = row["script"].encode(), row["sku"], iso(study["stamp"])
                if row["end"] is None:
                    with self.assertRaisesRegex(
                        margin.Hold, "missing_offer_validThrough"
                    ):
                        margin.probe(*args)
                    counts["missing"] += 1
                else:
                    self.assertEqual(
                        margin.probe(*args)["remaining_ms"],
                        row["end"] * 1000 - study["stamp"],
                    )
                    counts["timed"] += 1
        self.assertEqual(counts, {"timed": 10, "missing": 2})

    def test_projected_public_graph(self):
        study = json.loads((DATA / "catch-batch-page.json").read_bytes())
        expected = {
            "known": 600000,
            "extend": 900000,
            "shift": 600000,
            "stock": 600000,
            "same_price": 600000,
            "reprice": 600000,
        }
        for row in study["results"]:
            graph = {"@context": CONTEXT, "@graph": row["graph"]}
            page = b'<html><script src="unread"></script>' + script(graph) + b"</html>"
            args = page, "SKU0000", iso(study["anchor"] * 1000)
            if row["case"] in ("draft", "ended"):
                with self.assertRaises(margin.Hold):
                    margin.probe(*args)
            else:
                self.assertEqual(
                    margin.probe(*args)["remaining_ms"], expected.pop(row["case"])
                )
        self.assertFalse(expected)

    def test_full_page_observations(self):
        study = json.loads(study_probe.OUT.read_bytes())
        study_probe.verify(study)
        study["rows"][0]["checks"][1][1]["status"] = "time_to_recheck"
        with self.assertRaises(ValueError):
            study_probe.verify(study)

    def test_graph_selects_exact_sku(self):
        other = PRODUCT | {
            "sku": "other",
            "offers": [OFFER | {"validThrough": "2028-01-01T12:00:01+09:00"}],
        }
        graph = {"@context": CONTEXT, "@graph": [other, PRODUCT]}
        page = b"<template>" + script(PRODUCT) + b"</template>" + script(graph)
        self.assertEqual(margin.probe(page, SKU, AT)["status"], "too_close")
        self.assertEqual(margin.probe(page, "other", AT)["status"], "time_to_recheck")

    def test_portable_command(self):
        def run(*args, page=b"", code=0):
            with tempfile.TemporaryDirectory() as folder:
                tool = Path(folder) / PROGRAM.name
                tool.write_bytes(PROGRAM.read_bytes())
                result = subprocess.run(
                    [sys.executable, "-I", "-B", "-S", str(tool), *args],
                    cwd=folder,
                    input=page,
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertFalse(result.stderr)
                self.assertEqual(list(Path(folder).iterdir()), [tool])
                return json.loads(result.stdout)

        self.assertEqual(
            [r["status"] for r in run("--demo")["checks"]],
            ["time_to_recheck", "too_close"],
        )
        args = "--sku", SKU, "--at", AT, "--margin-ms", "540"
        self.assertEqual(run(*args, page=script(PRODUCT))["status"], "time_to_recheck")
        for page in (
            b"\xff",
            b"x" * (margin.MAX_BYTES + 1),
            b'{"private":',
            b"",
            b'{"x":NaN}',
        ):
            error = run(*args, page=page, code=2)
            self.assertEqual(error["status"], "hold")
            self.assertNotIn("private", str(error))


if __name__ == "__main__":
    unittest.main()
