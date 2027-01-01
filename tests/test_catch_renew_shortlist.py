import copy
import io
import unittest
import zipfile

from optional import catch_renew_shortlist as lab
from optional import catch_renew_shortlist_kit as kit

s = lab.s


class Shortlist(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = lab.read()
        cls.main = cls.data["main"]
        cls.cases = cls.main["cases"]
        cls.results = lab.audit(cls.data)

    def test_count(self):
        rows = lab.totals(self.results)
        self.assertEqual({r["opportunities"] for r in rows.values()}, {25})
        self.assertEqual(
            [rows[k]["hit"] for k in s.ARMS], [9, 9, 7, 15, 16, 13, 16, 25, 25]
        )
        self.assertEqual(
            [rows[k]["listed"] for k in s.ARMS], [39, 39, 24, 32, 26, 145, 382, 35, 358]
        )
        self.assertEqual(sum(len(c["frames"]) for c in self.cases), 189)
        self.assertEqual(self.main["count"], 656)

    def test_person(self):
        for j, c in enumerate(self.cases):
            for g in range(2):
                signal = self.results[j]["users"][g]
                self.assertEqual((signal["watch"], signal["cap"]), s.watch(j, g))
                for arm in s.ARMS:
                    key = f"{g}-{arm}"
                    for steps in c["q"][key]:
                        for row in steps:
                            self.assertTrue(
                                set(row[0]).issubset(signal["rank"]["html"])
                            )
                for k in ("html", "offers", "flag"):
                    self.assertLessEqual(signal["arms"][k]["quotes"], 1)

    def test_stale_positive(self):
        user = self.results[9]["users"][1]
        self.assertEqual(user["goal"], "WX-116")
        self.assertEqual(user["arms"]["repair"]["grade"], "costly")
        self.assertEqual(user["arms"]["repair"]["reads"], [])
        self.assertEqual(user["arms"]["repair"]["sku"], "WX-108")
        self.assertEqual(user["arms"]["refresh"]["grade"], "hit")

    def test_abstain(self):
        for j in (18, 19):
            self.assertFalse(self.cases[j]["frames"])
            for user in self.results[j]["users"]:
                for cell in user["arms"].values():
                    self.assertEqual(cell["grade"], "quiet")
        self.assertIsNone(self.cases[19]["second"])
        self.assertFalse(self.cases[19]["oracle"])
        self.assertFalse(any(x[-1] for x in self.cases[19]["q"].values()))

    def test_before_and_after(self):
        for g, hits in (
            (self.results[:6], [3, 3, 7, 7, 7, 6, 7, 7, 7]),
            (self.results[6:12], [6, 6, 0, 8, 9, 7, 9, 9, 9]),
            (self.results[12:18], [0] * 7 + [9, 9]),
        ):
            self.assertEqual([r["hit"] for r in lab.totals(g).values()], hits)
        self.assertEqual(lab.totals(self.results)["bundle"]["unavailable"], 8)

    def test_sharing(self):
        shared = lab.totals(self.results)
        individual = lab.totals(self.results, False)
        self.assertEqual(shared["amend"]["wire"], 96170)
        self.assertEqual(individual["amend"]["wire"], 172285)
        self.assertEqual(shared["last"]["wire"], 23837)
        for arm in ("four", "bundle", "last", "html", "offers", "flag"):
            self.assertEqual(shared[arm], individual[arm])

    def test_parser(self):
        f = self.cases[0]["first"]
        _, rows, _ = lab.public(f, 65535, 0)
        r = copy.deepcopy(rows)
        r[1]["extensions"]["ow_lab"]["can_add_one"] = 1
        for bad in (r, rows[:-1], [rows[0]] * 16):
            with self.assertRaises(ValueError):
                s.fresh(bad, *s.watch(0, 0))
        with self.assertRaises(ValueError):
            s.order([(10, k, True) for k in s.KEYS], False, 20000)
        with self.assertRaises(ValueError):
            s.final("amend", [], [], {}, 1)

    def test_reject_tamper(self):
        for path, v in [
            (("source", 3, 5, 5), False),
            (("frames", "0-bundle", 1, -1, 0), "bad"),
            (("post", 2, 3, 1), 90000),
            (("q", "0-bundle", 0, 0, 5, 3), 800),
            (("q", "0-bundle", 0, 0, 0), ["WX-116"]),
            (("q", "0-html", 0, 0, 6, 7), [200, 200, 400]),
            (("oracle", 0, 4, 1), 0),
            (("reset", 2, 2), 1),
        ]:
            c = copy.deepcopy(self.cases[0])
            target = c
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = v
            with self.subTest(path=path), self.assertRaises(ValueError):
                lab.verify_case(self.main, c)

    def test_kit(self):
        with zipfile.ZipFile(io.BytesIO(kit.build())) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(
                z.read("docs/renew-shortlist.ko.html"), kit.UI.read_bytes()
            )
            self.assertIn(kit.LIB, z.namelist())
            self.assertFalse(any("pressure" in n for n in z.namelist()))
