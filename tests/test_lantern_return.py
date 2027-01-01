"""Replay the measured guest reads, checkout decisions and display deadlines."""

import io
import unittest
import zipfile
from copy import deepcopy
from statistics import median
from unittest.mock import patch

from optional import lantern_return as replay
from tools import lantern_return_plugin as plugin

FILES = ("offerwatch-return/offerwatch-return.php", "offerwatch-return/readme.txt")


class ReturnEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = replay.load()
        cls.pages = (
            replay.d.b.Page(**cls.doc["source"]),
            replay.d.b.Page(**cls.doc["install"]["pages"][0]),
        )

    def test_paired_replay(self):
        self.assertEqual(
            replay.check(self.doc),
            {
                "stale": (4, 0, 0, 0),
                "fresh": (8, 8, 8, 0),
                "live": (8, 8, 8, 0),
                "plain": (8, 8, 8, 0),
            },
        )
        self.assertEqual((self.doc["requests"], self.doc["orders"]), (219, 0))
        rows = self.doc["rows"]
        self.assertEqual(sum(r["quote"] is not None for r in rows), 12)
        for n in (1, 10, 100, 151):
            group = [r for r in rows if r["n"] == n]
            self.assertEqual(
                [r["kind"] for r in group], ["add", "remove", "existing", "add"]
            )
            self.assertEqual(
                [r["live_first"] for r in group], [True, False, True, False]
            )
            for row in group:
                reads = row["observed"]
                current = replay.run.content(reads["live"])
                self.assertEqual(replay.run.content(reads["fresh"]), current + "\n")
                self.assertEqual(len(replay.d.parse(current).offers), n)
                if row["kind"] != "add":
                    self.assertFalse(any(l["send"] for l in row["lanes"].values()))

    def test_full_list_costs_and_links(self):
        reads = [r["observed"] for r in self.doc["rows"] if r["n"] == 151]
        for name, expected in (
            ("fresh", (62628, 53709, 5187)),
            ("live", (723907, 368971, 5235)),
        ):
            self.assertEqual(
                tuple(median(r[name][f] for r in reads) for f in ("us", "cpu", "wire")),
                expected,
            )
        full = replay.d.parse(replay.run.content(reads[0]["live"]))
        self.assertEqual(full.validate(), 450)

    def test_guest_controls_hide_the_whole_page_then_restore_it(self):
        probes = self.doc["probes"]
        blocked = probes[2::2]
        self.assertEqual(
            [entry["name"] for entry in blocked],
            [
                "withdraw",
                "expired",
                "wrong-end",
                "wrong-sku",
                "missing",
                "hidden",
                "email",
                "amount",
                "private",
                "mixed",
                "repeat",
                "malformed",
                "empty",
                "collision",
                "off",
            ],
        )
        marker = replay.run.MARKER
        self.assertEqual(replay.run.content(self.doc["off"]), marker)
        self.assertEqual(replay.run.content(probes[1]["read"]), marker)
        original = replay.run.content(probes[0]["read"])
        self.assertEqual(len(replay.d.parse(original).offers), 150)
        for fail, restore in zip(blocked, probes[3::2], strict=True):
            with self.subTest(control=fail["name"]):
                self.assertEqual(replay.run.content(fail["read"]), marker)
                self.assertEqual(replay.run.content(restore["read"]), original)

    def test_negative_control_must_not_disclose_even_a_valid_list(self):
        probes = deepcopy(self.doc["probes"])
        probes[2]["read"]["data"] = probes[0]["read"]["data"]
        with self.assertRaisesRegex(RuntimeError, "Unexpected page content"):
            replay.check({**self.doc, "probes": probes})

    def test_evidence_and_source_binding(self):
        with (
            patch.object(replay, "PIN", "0" * 64),
            self.assertRaisesRegex(RuntimeError, "Unexpected evidence"),
        ):
            replay.load()
        sources = self.doc["sources"].copy()
        for name in (
            "optional/lantern_return.php",
            "optional/lantern_return_run.py",
            "research/lantern-return-plan.ko.md",
            "tools/lantern_return_plugin.py",
            *("woocommerce/" + path for path in FILES),
        ):
            self.assertIn(name, sources)
        sources["woocommerce/" + FILES[0]] = "0" * 64
        for change in (
            {"sources": sources},
            {"writer": "digest"},
            {"orders": 1},
            {"source": {**self.doc["source"], "slug": "ow-return"}},
            {"versions": {**self.doc["versions"], "timezone": "UTC"}},
        ):
            with (
                self.subTest(field=next(iter(change))),
                self.assertRaises(RuntimeError),
            ):
                replay.check({**self.doc, **change})

    def reject(self, index, changes):
        doc = self.doc
        case = list(replay.run.cases())[index]
        bg = doc["background"]
        for path, replacement in changes:
            with self.subTest(index=index, path=path):
                row = deepcopy(doc["rows"][index])
                node = row
                for key in path[:-1]:
                    node = node[key]
                self.assertNotEqual(
                    (type(node[path[-1]]), node[path[-1]]),
                    (type(replacement), replacement),
                )
                node[path[-1]] = replacement
                with self.assertRaises((RuntimeError, ValueError)):
                    replay.check_row(
                        row,
                        case,
                        self.pages,
                        doc["setup"]["ids"],
                        bg,
                        {r["code"] for r in bg["rows"]},
                        bg["finish"],
                    )

    def test_publication_binding_and_completeness(self):
        row = self.doc["rows"][0]
        live = row["observed"]["live"]
        self.reject(
            0,
            [
                (("live_first",), False),
                (("approved", "page"), self.pages[0].page),
                (("approved", "until"), 0),
                (("stage", "saved"), self.pages[1].page),
                (("addition", "rows", 0, "members"), [self.doc["setup"]["pid"]]),
                (("addition", "rows", 0, "end"), 1),
                (
                    ("enrolled", "live", "data", "content", "rendered"),
                    replay.run.MARKER,
                ),
                (
                    ("observed", "live", "data", "content", "rendered"),
                    replay.run.content(live)[:-1],
                ),
                (("observed", "live", "path"), row["observed"]["fresh"]["path"]),
                (("observed", "live", "data", "content", "protected"), True),
                (("observed", "live", "cache"), None),
                (("observed", "live", "n"), 2),
                (("observed", "live", "cpu"), 0),
                (("observed", "live", "cpu"), True),
                (("approved", "approved"), True),
                (("lanes", "live", "first"), float(row["lanes"]["live"]["first"])),
                (("observed", "stale", "wire"), 0),
                (("observed", "fresh", "us"), 0),
            ],
        )

    def test_guest_carts_and_controls(self):
        self.reject(
            0,
            [
                (("reference", "total"), 94200),
                (("truth", "total"), 94201),
                (("quote",), None),
                (("quote", "code"), "TEST0001"),
                (("quote", "http"), [200, 201, 400]),
                (("lanes", "live", "choice"), None),
            ],
        )
        self.reject(
            1,
            [
                (("removal", "rows", 0, "members"), []),
                (("quote", "total"), 94200),
                (("lanes", "stale", "choice"), None),
                (("lanes", "stale", "send"), self.doc["rows"][1]["quote"]["finish"]),
            ],
        )
        self.reject(
            2,
            [
                (("addition",), self.doc["rows"][0]["addition"]),
                (("reference", "total"), None),
                (("quote",), self.doc["rows"][0]["quote"]),
            ],
        )

    def test_clocks_and_late_evidence(self):
        row = self.doc["rows"][0]
        end = row["previous"]["rows"][0]["end"] * 1000
        self.reject(
            0,
            [
                (("publication", "start"), row["observed"]["stale"]["start"]),
                (("lanes", "live", "at"), row["observed"]["live"]["start"]),
                (("quote", "start"), end - 599),
                (("quote", "finish"), end),
                (("lanes", "fresh", "send"), row["quote"]["finish"] - 1),
                (("lanes", "plain", "send"), end - 599),
                (("lanes", "live", "first"), end - row["lanes"]["live"]["ms"]),
                (("lanes", "stale", "ms"), 500),
            ],
        )


class PluginPackage(unittest.TestCase):
    def test_install_rejects_non_disposable_paths_before_reading_archive(self):
        with self.assertRaisesRegex(ValueError, "disposable shop"):
            plugin.install(plugin.ROOT)

    def test_reproducible_archive_includes_only_the_reviewed_files(self):
        data = plugin.package()
        self.assertEqual(data, plugin.package())
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertCountEqual(archive.namelist(), FILES)
            for path in FILES:
                source = plugin.ROOT / "woocommerce" / path
                self.assertEqual(archive.read(path), source.read_bytes())


if __name__ == "__main__":
    unittest.main()
