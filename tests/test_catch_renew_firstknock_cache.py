"""Replay observed HTTP exchanges without launching a server or browser."""

import copy
import unittest

from optional import catch_renew_firstknock_cache as study


class Cache(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.socket_doc = study.read("socket")
        cls.browser_doc = study.read("browser")
        cls.totals = study.frozen()

    def test_known_reentry(self):
        socket = self.totals["socket"]
        self.assertEqual(sum(r["reads"] for r in socket.values()), 1416)
        self.assertEqual(socket["body"]["hits"], 30)
        for key in ("etag", "time", "both", "bothNoCache"):
            self.assertEqual(socket[key]["crossingsByStart"], [0, 0, 0, 0, 6])
            self.assertEqual(socket[key]["olderAfterWrite"], 48)
            self.assertEqual(socket[key]["olderNextSecond"], 12)
        self.assertEqual(socket["force4"]["hits"], 18)

    def test_skip_collides_again(self):
        s = self.totals["socket"]
        self.assertEqual(s["pad2"]["hits"], 30)
        self.assertEqual(s["skipPad2"]["crossingsByStart"], [0, 6, 6, 6, 6])
        self.assertEqual(s["skipPad8"]["hits"], s["skipBody"]["hits"])

    def test_js_success_is_not_a_freshness_signal(self):
        b = self.totals["browser"]
        self.assertEqual(sum(r["reads"] for r in b.values()), 768)
        for key in ("default", "noCache", "originNoCache"):
            self.assertEqual(b[key]["http304"], 72)
            self.assertEqual(b[key]["olderRevision"], 66)
        for key in ("noStore", "reload", "query", "originOff", "originNoStore"):
            self.assertEqual(b[key]["hits"], 30)
            self.assertEqual(b[key]["olderRevision"], 0)
        self.assertEqual(b["default"]["totalBytes"], 74064)
        self.assertEqual(b["noStore"]["totalBytes"], 76608)

    def test_write_signature(self):
        d = copy.deepcopy(self.socket_doc)
        d["runs"][0]["steps"][0]["publish"]["1"][3] = "00" * 32
        with self.assertRaises(ValueError):
            study.verify(d, "socket")

    def test_header_or_request_drift(self):
        for index in (2, 3):
            with self.subTest(index=index):
                d = copy.deepcopy(self.socket_doc)
                item = d["runs"][0]["steps"][1]["get"]["etag"]
                item[index] = item[index].replace("-14", "-15")
                with self.assertRaises(ValueError):
                    study.verify(d, "socket")

    def test_304_cannot_carry_new_payload(self):
        d = copy.deepcopy(self.socket_doc)
        d["runs"][0]["steps"][1]["get"]["etag"][-1] = '[102,"OW-D",105000]\n'
        with self.assertRaises(ValueError):
            study.verify(d, "socket")

    def test_unmatched_log(self):
        d = copy.deepcopy(self.browser_doc)
        d["access"].pop()
        with self.assertRaises(ValueError):
            study.verify(d, "browser")

    def test_unexplained_fresh_browser_body(self):
        d = copy.deepcopy(self.browser_doc)
        row = d["runs"][0]["steps"][1]["replies"]
        previous = next(r for r in row if r[0].startswith("/0."))
        previous[-1] = '[102,"OW-D",105000]\n'
        with self.assertRaises(ValueError):
            study.verify(d, "browser")

    def test_save_timing(self):
        flow = self.totals["saveReplay"]
        self.assertEqual(flow["sameSecond"], 2385)
        self.assertEqual(flow["periods"]["100"]["hits"]["fixed"], 821)
        self.assertEqual(flow["periods"]["100"]["hits"]["full"], 2400)
        self.assertEqual(flow["periods"]["50"]["hits"]["force4"], 1200)

    def test_after_first_save_within_second(self):
        result = study.flow.count([3000, 3100], 2, 50)
        self.assertEqual(result["fixed"], 0)
        self.assertEqual(result["full"], 50)
        self.assertEqual(result["force4"], 50)
        self.assertEqual(study.flow.count([3999, 4000], 2, 50)["fixed"], 50)
