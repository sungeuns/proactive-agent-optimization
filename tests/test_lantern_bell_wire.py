"""Offline verification independent of Go or network availability."""

import unittest

from optional import lantern_bell_wire as wire


class Transfers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = wire.verify()
        cls.jobs = {j["Name"]: j for j in wire.jobs()}
        cls.records = {r["Name"]: r for r in cls.doc["evidence"]["runs"][0]}

    def test_aligned_carts(self):
        runs = wire.sources()

        def carts(items):
            return [(n, q) for n, q in enumerate(items) if q["Kind"] == "cart"]

        base = carts(runs["tag"])
        self.assertEqual(len(base), 60)
        for mode, rows in runs.items():
            self.assertEqual(carts(rows), base, mode)
            self.assertEqual(len(rows), 137)
            self.assertTrue(all(not q["Tag"] for _, q in base))
        self.assertEqual(sum(row["Size"] for _, row in base), 33164)
        self.assertEqual(sum(q["Size"] for q in runs["tag"]), 1924115)
        self.assertEqual(sum(q["Size"] for q in runs["card"]), 59128)

    def test_real_digest_match(self):
        for name, hits in zip(wire.MODES, (0, 29, 29, 33), strict=True):
            for prefix in ("", "seq-"):
                record = self.records[prefix + name + "-h2-reuse-tls-etag"]
                self.assertEqual(record["Hits"], hits)
                self.assertEqual(record["RequestBody"], 3480)

    def test_version_reappears(self):
        a = wire.call("/a", "json", 10, "A")
        b = wire.call("/a", "json", 11, "B")
        seq = wire.versioned([a, a, b, a])
        self.assertEqual(seq[0], seq[1])
        self.assertNotEqual(seq[0], seq[3])
        self.assertNotEqual(seq[2], seq[3])

    def test_matrix(self):
        for n in wire.SIZES:
            for w in wire.WATCH:
                for pattern in wire.SHIFTS:
                    single, whole = (
                        self.records[f"{n}-{w}-{pattern}-{mode}-h2-reuse-tls-etag"]
                        for mode in ("sku", "list")
                    )
                    self.assertEqual(single["Calls"], 6 * w)
                    self.assertEqual(whole["Calls"], 6)
                    self.assertEqual(whole["Hits"], 5 if pattern == "steady" else 0)
                    self.assertEqual(
                        single["Hits"],
                        0 if pattern == "all" else 5 * (w - int(pattern == "one")),
                    )

    def test_connection_lifetimes(self):
        for proto in ("h1", "h2"):
            for k, count, tenfold in [
                ("", 1, True),
                ("item-", 26, True),
                ("read-", 77, False),
                ("", 137, False),
            ]:
                suffix = "-new" if count == 137 else "-reuse"
                names = [
                    k + m + "-" + proto + suffix + "-tls-plain" for m in ("tag", "card")
                ]
                for name in names:
                    self.assertEqual(self.records[name]["Sockets"], count)
                full, card = (self.doc["bytes"][key] for key in names)
                if tenfold:
                    self.assertGreater(full[0], 10 * card[1])
                else:
                    self.assertLess(full[1], 10 * card[0])

    def test_opposite_results(self):
        vals = self.doc["bytes"]
        for n, pattern, preferred in [(1024, "outside", "sku"), (26, "all", "list")]:
            a, b = (
                vals[f"{n}-25-{pattern}-{m}-h2-reuse-tls-etag"] for m in ("list", "sku")
            )
            self.assertEqual(a[1] < b[0], preferred == "list")
        bare = vals["sku-h2-reuse-tls-plain"]
        self.assertGreater(vals["sku-h2-reuse-tls-etag"][0], bare[1])
        self.assertLess(vals["seq-sku-h2-reuse-tls-etag"][1], bare[0])

    def test_mutation(self):
        name = "card-h2-reuse-tls-etag"
        for key, value in [
            ("Hits", 0),
            ("Up", 1),
            ("Down", 0),
            ("RequestBody", 0),
            ("Sockets", True),
            ("Calls", 77),
            ("ResponseBody", 59128),
            ("Name", "x"),
        ]:
            with self.assertRaises(ValueError):
                wire.check(self.jobs[name], {**self.records[name], key: value})

    def test_grid_cardinality(self):
        self.assertEqual(len(self.jobs), 448)
        self.assertEqual(sum(len(j["Calls"]) for j in self.jobs.values()), 22424)
        self.assertEqual(len(self.doc["evidence"]["runs"]), 2)

    def test_sampled_thresholds(self):
        expected = {26: (2, 5, 5, 2), 256: (5, 25, 25, 10), 1024: (10, None, None, 25)}
        for size, limits in expected.items():
            for shift, limit in zip(wire.SHIFTS, limits, strict=True):
                for count in wire.WATCH:
                    cost = self.doc["bytes"]
                    sku, page = (
                        cost[f"{size}-{count}-{shift}-{kind}-h2-reuse-tls-etag"]
                        for kind in ("sku", "list")
                    )
                    if limit is not None and count >= limit:
                        self.assertLess(page[1], sku[0])
                    else:
                        self.assertLess(sku[1], page[0])


if __name__ == "__main__":
    unittest.main()
