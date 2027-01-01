import base64
import copy
import gzip
import json
import unittest

from optional import catch_renew_circulate as lab
from optional import catch_renew_circulate_kit as kit
from tools import offerwatch_renew_shared_cost as cost

f = lab.f


class Circulate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.totals = lab.totals(lab.verified())
        cls.d = json.loads(lab.OUT.read_bytes())["main"]
        cls.one = cls.d["cases"][0]
        cls.lean = cls.one["groups"][1][3]
        cls.payload = base64.b64decode(cls.lean[5])
        cls.tag = f.binding(
            0,
            cls.one["end"],
            f.s.w.rows(
                f.s.w.publish(cls.one["source"], "html"), "html", cls.one["end"]
            ),
        )

    def test_evidence(self):
        self.assertEqual(self.d["count"], 1319)
        for n in [2, 4, 6, 8]:
            b, p = (self.totals[k + str(n)] for k in ("bits", "batch"))
            self.assertEqual(b["listed"], 25 * n // 2)
            self.assertEqual(p["listed"], 179 * n)
            self.assertEqual(b["internal"], 32 * n * 19)
            self.assertEqual(b["correct"], p["correct"])
            self.assertEqual(b["total"] < p["total"], n >= 6)

    def test_display(self):
        self.assertEqual(
            [self.totals[k + "6"]["hit"] for k in ("html", "offers", "batch", "bits")],
            [45, 45, 75, 75],
        )
        self.assertEqual(self.totals["gzip6"]["total"], 85931)
        self.assertNotIn("hit", self.totals["gzip6"])
        self.assertEqual(self.d["cases"][-1]["frames"], {})
        for _, _, _, entry, rows, _ in self.d["cases"][-1]["groups"]:
            self.assertIsNone(entry)
            self.assertTrue(all(not r[1] and r[3] is None for r in rows))

    def test_equivalence(self):
        for c in self.d["cases"][:-1]:
            z = f.s.states(c["j"])[-1]
            entry = next(g[3] for g in c["groups"] if g[3])
            for mode in ("bits", "gzip"):
                data = f.message(self.tag, 10, base64.b64decode(entry[5]), mode)
                for i, k in enumerate(f.s.KEYS):
                    self.assertEqual(
                        f.choose(data, self.tag, 9, 2010, 2011, [k]),
                        (10, [k] if z & 1 << i else []),
                    )

    def test_boundaries(self):
        data = f.message(self.tag, 10, self.payload, "bits")
        self.assertEqual(len(data), 28)
        for m, tag, last, now, end in [
            (data, self.tag, 10, 11, 12),
            (data, self.tag, 0, 9, 11),
            (data, self.tag, 0, 11, 11),
            (data, self.tag, 0, 2011, 2012),
            (data, b"z" * 16, 0, 11, 12),
            (b"v0" + data[2:], self.tag, 0, 11, 12),
            (data[:-1], self.tag, 0, 11, 12),
            (data + b"0", self.tag, 0, 11, 12),
        ]:
            with self.assertRaises(ValueError):
                f.choose(m, tag, last, now, end, [])

    def test_scope(self):
        end = self.one["end"]
        rows = f.s.w.rows(f.s.w.publish(self.one["source"], "html"), "html", end)
        self.assertNotEqual(self.tag, f.binding(0, end, rows, "other"))
        self.assertNotEqual(self.tag, f.binding(0, end + 1, rows))
        self.assertNotEqual(self.tag, f.binding(1, end, rows))
        rows[1] = (90100, *rows[1][1:])
        self.assertNotEqual(self.tag, f.binding(0, end, rows))
        with self.assertRaises(ValueError):
            f.binding(0, end, rows[::-1])

    def test_public_only(self):
        rows = json.loads(gzip.decompress(self.payload))
        for field in (1, "yes", None, [], {}):
            invalid = copy.deepcopy(rows)
            invalid[0]["extensions"]["ow_lab"]["can_add_one"] = field
            with self.assertRaises(ValueError):
                f.flags(invalid)
        for bad in [
            rows[:-1],
            rows[:1] + rows[:-1],
            [dict(rows[0], token="private")] + rows[1:],
        ]:
            with self.assertRaises(ValueError):
                f.flags(bad)
        for bad_data in (
            self.payload + self.payload,
            self.payload[:-2],
            b"zip",
            gzip.compress(b" " * 8200),
            gzip.compress(b'{"a":0,"a":1}'),
        ):
            with self.assertRaises(ValueError):
                f.inflate(bad_data)

    def test_tamper(self):
        for field in ("bytes", "response", "frame", "revoked"):
            c = copy.deepcopy(self.one)
            if field == "bytes":
                c["groups"][1][4][0][1] -= 4
            elif field == "response":
                c["groups"][0][4][0][3][5][5] += 1
            elif field == "frame":
                c["frames"]["0-bits"][1][-1][0] = "wrong"
            else:
                c["revoked"] = c["shown"]
            with self.assertRaises(ValueError):
                lab.check(c, self.d)

    def test_calculator(self):
        z = cost.read((lab.ROOT / kit.EX / "costs.csv").read_bytes())
        self.assertEqual(list(z.values()), [66407, 3648, 70055, -7889, 0])
        self.assertEqual(
            cost.compare(71511, 23432, 42975, 114, 32)["max_frame_to_save"], 44
        )
        self.assertEqual(cost.compare(82888, 23432, 57300, 152, 14)["saving"], 28)
        self.assertEqual(cost.compare(100, 20, 0, 10, 8)["max_frame_to_save"], 7)

    def test_reject_individual_data(self):
        header = (",".join(cost.FIELDS) + "\n").encode()
        for row in (
            b"1,1,1,0,1",
            b"1,2,3,4,5,name",
            b"20,1,2,3,1\n20,3,4,5,2",
            b"9,1,2,3,1.4",
            b"9,1,2,3,1000001",
            b"9,1,2,3,01",
            b"0" * 4100,
        ):
            with self.assertRaises(ValueError):
                cost.read(header + row)
        with self.assertRaises(ValueError):
            cost.compare(2, 1, True, 1, 1)

    def test_kit(self):
        self.assertEqual(kit.screen(), kit.UI.read_bytes())
        self.assertEqual(kit.build(), kit.build())
