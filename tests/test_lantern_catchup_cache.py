"""No sockets or NGINX required. Validate storefront and downstream observations."""

import unittest

from optional import lantern_catchup_cache as lab


class Cache(unittest.TestCase):
    def setUp(self):
        self.before, self.after = lab.read()

    def test_both_orders(self):
        total = 0
        for follow, doc in enumerate((self.before, self.after)):
            a, b = lab.verify(doc, bool(follow))
            self.assertEqual(a, b)
            for t in doc["trials"]:
                total += sum(len(obs) for _, obs in t["steps"])
                for i, (at, phase, edition) in enumerate(lab.STEPS):
                    if phase == "absent":
                        self.assertFalse(t["steps"][i][1])
                        self.assertNotIn(i, [r[0] for r in t["origin"]])
            for summary in a.values():
                self.assertNotIn(2, summary["edition"])
                self.assertNotIn(3, summary["edition"])
        self.assertEqual(total, 252)

    def test_independent_validation(self):
        r = lab.verify(self.before, False)[0]
        self.assertEqual(r["full"]["edition"], [1, 4, 4, 4, None, 5, 6, 7, 7])
        self.assertEqual(r["etag"]["edition"], r["full"]["edition"])
        self.assertEqual(r["bypass"], r["etag"])
        self.assertEqual(r["etag"]["requests"], 9)
        self.assertEqual(r["etag"]["origin_304"], 3)
        self.assertEqual(
            (r["etag"]["client_bytes"], r["full"]["client_bytes"]), (121, 196)
        )

    def test_stale_304(self):
        for trial in self.before["trials"]:
            for i in (4, 5, 6, 7, 8, 9, 11, 12):
                row = next(r for r in trial["steps"][i][1] if r[0] == "request")
                self.assertEqual(row[2:6], ["HIT", 304, 1, 0])
                self.assertFalse(any(r[:2] == [i, "request"] for r in trial["origin"]))
            self.assertIn([7, "stale", '"rev-4"', 503, 0], trial["origin"])
            stale = next(r for r in trial["steps"][7][1] if r[0] == "stale")
            self.assertEqual(stale[2:6], ["STALE", 304, 4, 0])

    def test_revalidation_and_background(self):
        r = lab.verify(self.before, False)[0]
        self.assertEqual(r["short"]["edition"], [1, 4, 4, 4, None, 5, 5, 7, 7])
        self.assertEqual(r["strict"]["edition"], r["short"]["edition"])
        self.assertEqual(r["background"]["edition"], [1, 1, 4, 4, 4, 4, 5, 5, 7])
        self.assertEqual(r["stale"]["ended_A"], 1)
        self.assertEqual(r["background"]["ended_A"], 2)
        for key in ("strict", "background", "stale"):
            self.assertEqual((r[key]["origin_304"], r[key]["origin_bytes"]), (1, 95))
            self.assertFalse(r[key]["B"])

    def test_header_rollout(self):
        r = lab.verify(self.after, True)[0]
        self.assertEqual(r["long"], r["switch"])
        self.assertEqual(r["reply"], r["zero"])
        self.assertEqual(r["reply"]["edition"], r["forward"]["edition"])
        self.assertEqual(r["reply"]["origin_bytes"], 196)
        self.assertEqual(r["forward"]["origin_bytes"], 121)
        self.assertEqual(r["switch"]["requests"], 1)
        self.assertEqual(r["switch"]["client_304"], 8)

    def test_client_mutations(self):
        for index, bad in [(1, None), (2, "HIT"), (3, 200), (4, 1), (5, 77), (6, 9900)]:
            doc = lab.read()[0]
            row = next(r for r in doc["trials"][0]["steps"][7][1] if r[0] == "stale")
            row[index] = bad
            with self.subTest(index=index), self.assertRaises(ValueError):
                lab.verify(doc, False)

    def test_origin_mutations(self):
        for index, bad in [(0, 1), (1, "other"), (2, None), (3, 200), (4, 5)]:
            doc = lab.read()[0]
            row = next(r for r in doc["trials"][0]["origin"] if r[:2] == [6, "strict"])
            row[index] = bad
            with self.subTest(index=index), self.assertRaises(ValueError):
                lab.verify(doc, False)
        doc = lab.read()[1]
        doc["trials"][0]["origin"].pop()
        with self.assertRaises(ValueError):
            lab.verify(doc, True)

    def test_config_hash(self):
        for k in ("setup", "plan"):
            doc = lab.read()[0]
            doc[k] = "changed"
            with self.assertRaises(ValueError):
                lab.verify(doc, False)
        self.assertEqual(
            lab.digest(lab.encode(self.before) + b"\n"),
            "08f6f6debd6b7fea7938657607b241379b0881ed85cb825f9f65eee916d36687",
        )
