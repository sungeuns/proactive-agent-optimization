"""Check the public, private and per-agent costs against each other."""

import json
import unittest
from unittest.mock import patch

from optional import lantern_sparse_wire as lab


class SparseHTTP(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(lab.REPORT.read_bytes())
        self.stats = self.doc["summary"]

    def test_replay_without_sockets(self):
        with patch.object(lab.socket, "socket", side_effect=AssertionError):
            lab.verify(self.doc)

    def test_headers_and_private_receipts(self):
        shop = lab.Source(lab.CASES["sparse"])
        for path in ("/catalog", "/prices", "/account/00", "/batch?ids=100000"):
            doc = shop.get(path)
            status, headers, body = lab.parse(lab.reply(doc, None, 0, False))
            self.assertEqual(status, "200")
            self.assertEqual(body, doc[1])
            self.assertEqual(
                "gzip" in headers.values(), path in ("/catalog", "/account/00")
            )
            self.assertNotIn("Age", headers)
            status, h, body = lab.parse(lab.reply(doc, headers["ETag"], 1, True))
            self.assertEqual((status, h["Age"], body), ("304", "0", b""))
        final = shop.get("/verify?ids=100000")
        status, h, _ = lab.parse(lab.reply(final, None, 1, False))
        self.assertEqual((status, h["Cache-Control"]), ("200", lab.FINAL))
        self.assertNotIn("ETag", h)

    def test_raw_accounting_and_shared_urls(self):
        for name, group in lab.CASES.items():
            for mode in lab.MODES:
                metric = self.stats[name][mode]
                self.assertEqual(metric["edge"], metric["origin"] + metric["cache"])
                self.assertEqual(
                    metric["edge"],
                    sum(metric[k] for k in ("final", "feed", "private", "list")),
                )
                self.assertEqual(
                    metric["both_bytes"],
                    sum(
                        metric[k]
                        for k in ("edge_rx", "edge_tx", "origin_tx", "origin_rx")
                    ),
                )
                self.assertEqual(
                    metric["checks"],
                    group.size * (23 if name.startswith("gap") else 25),
                )
                if mode in ("public", "catalog"):
                    self.assertEqual(metric["list"] + metric["private"], 0)
                if mode == "saved":
                    self.assertEqual(metric["cache"], 0)
                self.assertEqual(
                    metric["expected"], self.stats[name]["batch"]["expected"]
                )
                if not name.startswith(("omitted", "gap")):
                    self.assertEqual(metric["expected"], metric["on_time"])
                    self.assertEqual(metric["mismatch"], 0)

    def test_quiet_and_sparse(self):
        quiet = self.stats["quiet"]
        self.assertEqual(quiet["batch"]["edge_304"], 384)
        self.assertEqual(quiet["catalog"]["origin_304"], 24)
        for k in ("single", "four", "sparse", "thirty_two", "crowd", "half", "mass"):
            data = self.stats[k]
            n = lab.CASES[k].size
            self.assertEqual(data["batch"]["origin"], 25 * n + 2)
            self.assertEqual(data["prices"]["origin"], 25 + n + 2)
            self.assertEqual(data["prices"]["edge"], 26 * n + 2)
            self.assertEqual(data["public"]["origin"], 28)
            self.assertEqual(data["public"]["edge"], 26 * n + 2)
            self.assertEqual(data["ids"]["list"], n + 4)
            self.assertEqual(data["revision"]["list"], n * 5)
            self.assertEqual(data["public"]["expected"], 2)

    def test_reversal_under_overlap_and_many_changes(self):
        self.assertLess(
            self.stats["overlap"]["batch"]["origin"],
            self.stats["overlap"]["prices"]["origin"],
        )
        self.assertLess(
            self.stats["dense"]["batch"]["both_bytes"],
            self.stats["dense"]["prices"]["both_bytes"],
        )
        large = self.stats["mass"]
        self.assertGreater(
            large["batch"]["origin_bytes"], 100 * large["public"]["origin_bytes"]
        )
        self.assertLess(large["batch"]["edge_bytes"], large["public"]["edge_bytes"])
        self.assertLess(large["batch"]["both_bytes"], 2 * large["public"]["both_bytes"])

    def test_skipped_checks_and_omitted_publications(self):
        for name in ("gap", "gap_short"):
            for mode in ("ids", "prices", "public"):
                row = self.stats[name][mode]
                self.assertEqual(row["gaps"], 16)
                self.assertEqual(row["late"], int(name == "gap"))
                self.assertEqual(row["missed"], int(name == "gap_short"))
        for name in ("omitted", "omitted_short"):
            for mode in ("ids", "prices", "public"):
                self.assertEqual(self.stats[name][mode]["missed"], 1)
            self.assertEqual(self.stats[name]["audit"]["late"], int(name == "omitted"))
            self.assertEqual(self.stats[name]["batch"]["on_time"], 1)

    def test_no_watch_list_on_public_paths_until_final_check(self):
        requests = []
        ask = lab.request

        def trace(path, tag):
            requests.append(path)
            return ask(path, tag)

        with patch.object(lab, "request", trace):
            lab.run(lab.CASES["gap"], "public")
        self.assertEqual(set(requests), {"/catalog", "/prices", "/verify?ids=100000"})

    def test_reject_modified_record(self):
        self.doc["records"]["sparse"]["prices"][3][1] += 1
        with self.assertRaises(ValueError):
            lab.verify(self.doc)
