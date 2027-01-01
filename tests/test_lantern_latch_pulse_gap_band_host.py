"""Offline checks for the isolated seller and private receipt rehearsal."""

import io
import unittest
from copy import deepcopy
from unittest.mock import patch
from zipfile import ZipFile

from optional import lantern_latch_pulse_gap_band_host as host


class BandHost(unittest.TestCase):
    def test_checked_evidence_needs_no_local_installation(self):
        with patch.object(host.host, "_sandbox", side_effect=AssertionError):
            doc = host.read()
        self.assertEqual(doc["command_count"], 8)
        self.assertEqual(doc["host"]["interfaces"], ["lo"])
        self.assertEqual(doc["host"]["model_calls"], 0)
        self.assertFalse(doc["host"]["live_gateway"])
        self.assertTrue(doc["source_unchanged"])
        rows = {r["stage"]: r for r in doc["rows"]}
        self.assertEqual((doc["input_rows"], rows["publish"]["public_rows"]), (14, 4))
        self.assertEqual(rows["outside"]["status"], "needs_full_feed")
        for name, extra in (
            ("regular", 2),
            ("deeper", 1),
            ("retry", 2),
            ("restore", 2),
        ):
            self.assertEqual(rows[name]["extra_checks"], extra)
        for name in ("altered_feed", "altered_anchor"):
            self.assertEqual((rows[name]["status"], rows[name]["code"]), ("hold", 2))
        for token in (b"BOOK", b"KRW", b"95000", b"94000", b"99000", b"/tmp/"):
            self.assertNotIn(token, host.canonical(doc))

    def test_rejects_excess_data_changed_counts_and_unsafe_claims(self):
        doc = host.read()
        for key in ("sent", "scheduled", "may_display", "source_unchanged"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                host.check(doc | {key: not doc[key]})
        for index, change in (
            (0, {"public_rows": 5}),
            (1, {"extra_checks": True}),
            (2, {"extra_checks": True}),
            (3, {"budgets": {}}),
            (4, {"read_seconds": []}),
            (5, {"code": 0}),
            (6, {"status": "review"}),
            (7, {"extra_checks": 1}),
        ):
            altered = deepcopy(doc)
            altered["rows"][index].update(change)
            with self.subTest(index=index), self.assertRaises(ValueError):
                host.check(altered)
        for token in doc["sources"]:
            with self.subTest(token=token), self.assertRaises(ValueError):
                host.check(doc | {"sources": doc["sources"] | {token: "0" * 64}})

    def test_example_and_runtime_changes_invalidate_separate_pins(self):
        raw = host.kit.build()
        pinned = host.read()["sources"]
        for entry, expected in (
            ("__main__.py", {"runtime"}),
            ("device/regular.json", {"examples"}),
            ("shop/changes.csv", {"examples"}),
            ("START.ko.md", set()),
        ):
            out = io.BytesIO()
            with ZipFile(io.BytesIO(raw)) as src, ZipFile(out, "w") as dst:
                for name in src.namelist():
                    dst.writestr(
                        name, src.read(name) + (b"\n" if name == entry else b"")
                    )
            current = host.sources(out.getvalue())
            self.assertEqual({k for k in pinned if pinned[k] != current[k]}, expected)
