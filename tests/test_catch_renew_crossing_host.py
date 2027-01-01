import unittest

from optional import catch_renew_crossing_host as host


class TestCrossingHost(unittest.TestCase):
    def setUp(self):
        self.doc = host.read(host.PATH, host.PIN)
        self.case = self.doc["trials"][2]
        self.reads = self.case["reads"]
        self.codec = host.read(host.CODEC, host.CODEC_PIN)

    def test_dual_protocol(self):
        result = host.verify()
        main = result["main"]
        self.assertEqual(sum(v["get"] for v in main.values()), 310)
        for mode, full, recovered, total in (
            ("current", 16, 15, 28247),
            ("partial-tag", 16, 31, 33720),
            ("whole-tag", 32, 31, 44777),
            ("always", 32, 31, 417428),
        ):
            a, b = (main[p + "/" + mode] for p in host.ROUNDS)
            self.assertEqual(a, b)
            self.assertEqual(
                [
                    a[k]
                    for k in ("full", "revoked", "recovered", "expired", "total_bytes")
                ],
                [full, full - 1, recovered, 0, total],
            )
            self.assertEqual(a["notices"], [0, 0, int(full == 32), 0, 0, 0, 1])
        replay = result["replay"]
        self.assertEqual(replay["same_second"], 7457)
        http = replay["http"]
        self.assertEqual(sum(x["gets"] for x in http.values()), 1680)
        for prefix, sizes in (
            ("identity/", (180308, 274856, 3082872)),
            ("gzip/", (86391, 108698, 267178)),
        ):
            for i, mode in enumerate(("time", "tag", "always")):
                x = http[prefix + mode]
                self.assertEqual(
                    (x["bytes"], x["gap"], x["full"]),
                    (sizes[i], 2 if i == 0 else 8, 4 if i == 0 else 8),
                )

    def test_reusing_latest_tag(self):
        edits = self.case["edits"]
        edits[3][3] = edits[2][3]
        self.assertRaises(ValueError, host.audit, self.case)

    def test_missing_refill(self):
        self.case["wire"].pop(-2)
        self.assertRaises(ValueError, host.audit, self.case)

    def test_body_on_not_modified(self):
        self.case["wire"][3][7] = 1
        self.assertRaises(ValueError, host.audit, self.case)

    def test_reusing_candidates_across_revoke_or_expiry(self):
        for i in (4, 6):
            with self.subTest(i=i):
                original = self.reads[i]["output"]
                self.reads[i]["output"] = self.reads[i - 1]["output"]
                self.assertRaises(ValueError, host.audit, self.case)
                self.reads[i]["output"] = original

    def test_unsolicited_item_looks_like_eligible(self):
        self.reads[2]["output"]["items"][0]["sku"] = "F00"
        self.assertRaises(ValueError, host.audit, self.case)

    def test_fabricated_notice(self):
        r = self.reads[4]
        r["notices"].append(r["since"])
        self.assertRaises(ValueError, host.audit, self.case)

    def test_out_of_order_device_read(self):
        self.reads[2]["start"] = self.reads[1]["end"] - 1
        self.assertRaises(ValueError, host.audit, self.case)

    def test_wrong_compressed_content(self):
        blobs = self.codec["results"][0]["gzip"]
        blobs["full"] = blobs["gap"]
        self.assertRaises(ValueError, host.verify_codec, self.doc, self.codec)

    def test_false_cache_success(self):
        case = self.codec["results"][0]["trials"][4]
        case["wire"][2][0] = 304
        self.assertRaises(ValueError, host.verify_codec, self.doc, self.codec)

    def test_fabricated_last_digest(self):
        case = self.codec["results"][0]["trials"][0]
        case["last"] = "0" * 64
        self.assertRaises(ValueError, host.verify_codec, self.doc, self.codec)
