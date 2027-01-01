import copy
import io
import unittest
import zipfile
from collections import Counter
from itertools import combinations

from optional import catch_renew_headroom as lab
from optional import catch_renew_headroom_cost as cost
from optional import catch_renew_headroom_kit as kit
from tools import offerwatch_renew_headroom as w


class Headroom(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = lab.read()
        cls.d = cls.record["main"]
        cls.cases = cls.d["cases"]
        cls.results = lab.audit(cls.record)

    def test_counts(self):
        s = lab.summary(self.results)
        self.assertEqual([s[k][0] for k in w.LANES], [4, 4, 4, 20, 20, 23, 23])
        self.assertEqual([s[k][2] for k in w.LANES], [25, 25, 25, 23, 23, 23, 198])
        self.assertEqual({s[k][1] for k in w.LANES}, {23})
        self.assertEqual(
            [r["goal"] for r in self.results[21:]],
            ["WX-115", "WX-101", "WX-112", None, None],
        )
        self.assertFalse(any(sum(row[-2:]) for row in s.values()))
        self.assertEqual(
            [i for i, x in enumerate(self.results) if not x["goal"]], [20, 24, 25]
        )

    def test_rotation(self):
        self.assertEqual({r["goal"] for r in self.results[:16]}, set(w.KEYS))
        self.assertEqual(sum(len(c["traces"]["walk"]) for c in self.cases[:16]), 136)
        for m in ("text", "property", "refresh", "walk"):
            self.assertEqual(lab.summary(self.results[:16])[m][:2], [16, 16])

    def test_oracle(self):
        seen = Counter(r[5][-1] for c in self.cases for r in c["verify"])
        self.assertEqual(seen, {201: 73, 400: 327})
        self.assertEqual(self.d["codes"], 742)
        self.assertEqual(self.d["after"], 0)
        self.assertEqual(self.cases[-1]["verify"], [])
        for c in self.cases:
            self.assertEqual(c["cleared"][2], lab.ZERO)
            self.assertEqual(c["post"][2][-1][1], 120000)

    def test_disclosure(self):
        for c in self.cases:
            for k in ("html", "api", "offers", "walk"):
                self.assertEqual(w.publish(c["baseline"], k), w.publish(c["second"], k))
            self.assertEqual(
                [k[2] for k in w.rows(w.publish(c["first"], "text"), "text", c["end"])],
                [r[5] for r in c["first"][3]],
            )
            self.assertEqual(
                c["traces"]["property"][:1] and c["traces"]["property"][0][0],
                c["traces"]["text"][:1] and c["traces"]["text"][0][0],
            )

    def test_held_and_released(self):
        for c in self.cases[21:25]:
            self.assertNotEqual(c["first"][3], c["second"][3])
            self.assertEqual(c["first"][2], c["reserved"][2])
            self.assertEqual(c["second"][2], c["update"][2])
            self.assertNotIn("property", c["frames"])
            self.assertLess(c["at"] - c["first"][1], 1000)

    def test_reject_corrupt_audit(self):
        for path, value in [
            (("reserved", 2, 2), 0),
            (("first", 3, 1, 5), True),
            (("second", 3, 5, 4), 0),
            (("first", 3, 8, 9, "low_stock_remaining"), 0),
            (("post", 2, 2, 1), 94800),
            (("frames", "walk", 1, -1, 4), 150),
            (("frames", "walk", 1, -1, 0), self.d["blank"] + "x"),
            (("verify", 3, 4, 1), 1),
            (("traces", "html", 0, 5, 2), 201),
            (("cleared", 2, 2), 2),
            (("traces", "html", 0, 7), "ok"),
        ]:
            c = copy.deepcopy(self.cases[0])
            ref = c
            for key in path[:-1]:
                ref = ref[key]
            ref[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                lab.verify_case(self.d, c)

    def test_private_gate(self):
        c = self.cases[0]
        for mode in w.LANES:
            body = w.publish(c["first"], mode)
            self.assertEqual(w.rank(body, mode, c["at"], c["end"], False), [])
            self.assertEqual(w.rank(body, mode, c["end"] - 1399, c["end"], True), [])
            self.assertEqual(w.rank(body, mode, c["at"], c["end"], True, 97499), [])
            with self.assertRaises(ValueError):
                w.rank(body, mode, c["at"], c["end"], 1)
            with self.assertRaises(ValueError):
                w.rows(body.replace("WX-102", "WX-101"), mode, c["end"])

    def test_offer(self):
        c = self.cases[0]
        raw = w.publish(c["first"], "property")
        for x in (
            raw.replace('"value":false', '"value":0'),
            raw.replace('"canAddOneNow"', '"soon"'),
            raw.replace('"price":"95000"', '"price":"60"'),
            raw + "\n",
        ):
            with self.assertRaises(ValueError):
                w.rows(x, "property", c["end"])
        with self.assertRaises(ValueError):
            w.rows(raw, "property", c["end"] + 1)

    def test_samples(self):
        frames = [f for c in self.cases for f in c["frames"].values()]
        self.assertEqual(len(frames), 98)
        self.assertEqual(min(f[1][-1][2] - f[1][-1][1] for f in frames), 1101)
        self.assertEqual(max(t[-1] for f in frames for t in f[1]), 35)

    def test_replay(self):
        a = cost.verify()
        s = a["size"]
        self.assertEqual(
            [s[k]["partial"] for k in ("walk", "refresh", "api_twice", "api_cached")],
            [110779, 76458, 30509, 23217],
        )
        self.assertEqual(s["api_cached"]["public_bodies"], 29)
        self.assertEqual(s["api_twice"]["public_bodies"], 50)
        self.assertEqual(s["api_first"]["gzip"] - s["api"]["gzip"], 485)

    def test_limits(self):
        a = cost.verify()["budgets"]["all"]
        self.assertEqual(sum(r["count"] for r in a.values()), 1638375)
        self.assertEqual(a["1"]["limits"][0], [73, 400])
        self.assertEqual(a["16"]["limits"][-1], [23, 198])
        self.assertEqual(a["16"]["limits"][0], [4, 25])
        for n in (1, 4, 8, 16):
            hist = [0] * 17
            for c in self.cases[:25]:
                free = {i for i, r in enumerate(c["verify"]) if r[5][-1] == 201}
                for subset in combinations(range(15, -1, -1), n):
                    first = next((k for k, s in enumerate(subset, 1) if s in free), 0)
                    hist[first] += 1
            self.assertEqual(hist, a[str(n)]["ranks"])

    def test_portable(self):
        data = kit.build()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read("docs/renew-headroom.ko.html"), kit.UI.read_bytes())
            self.assertIn("pilot/renew-headroom.ko.md", z.namelist())
