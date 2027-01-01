"""Audit the visible screens, event attribution and both offline downloads."""

import io
import json
import unittest
import zipfile

from optional import catch_renew_cartlink as m
from optional import catch_renew_cartlink_kit as kit


class CartLinkTest(unittest.TestCase):
    def test_first_pass(self):
        data = m.check()
        before = data["first"]
        self.assertEqual(len(before), 12)
        self.assertEqual(
            {k for k, v in before.items() if v["visible"]},
            {"exact", "postpone", "lower"},
        )
        self.assertEqual(before["flight"]["cartReads"], 2)
        self.assertEqual(before["off"]["cartReads"], 1)
        self.assertFalse(before["advance"]["visible"])

    def test_timing(self):
        data = m.check()["followup"]
        self.assertEqual(
            [data["early" + str(k)]["firstMs"] for k in range(1, 4)], [239, 248, None]
        )
        self.assertEqual(
            sum(bool(data["default" + str(k)]["visible"]) for k in range(1, 4)), 0
        )
        for scene in ("lower", "exact", "postpone", "early1", "early2"):
            row = data[scene]
            self.assertLess(row["firstMs"], 300)
            self.assertGreaterEqual(row["visible"][1] - row["visible"][0], 300)

    def test_background(self):
        rows = m.check()["hidden"]
        self.assertEqual(len(rows), 5)
        self.assertEqual(sum(bool(r["visible"]) for r in rows.values()), 2)
        self.assertTrue(
            all(1000 < rows[k]["firstMs"] < 1200 for k in ("background", "lower"))
        )
        self.assertEqual(kit.playback()["results"]["background"], rows["background"])

    def test_invalid_focus(self):
        d = json.loads(m.HIDDEN.read_bytes())
        d["cases"][1]["visibility"][1].append([d["cases"][1]["start"], False])
        with self.assertRaises(ValueError):
            m.audit(d, True, True)

    def test_single_wrong_pixel(self):
        d = m.original(True)
        raw = d["templates"]["exact"]
        d["templates"]["exact"] = raw[:13] + ("A" if raw[13] != "A" else "B") + raw[14:]
        with self.assertRaises((ValueError, m.zlib.error)):
            m.audit(d, True)

    def test_wrong_amount_on_screen(self):
        d = m.original(True)
        target = next(x for x in d["cases"][0]["frames"] if x[1] == "exact")
        target[1] = "wrong"
        with self.assertRaises(ValueError):
            m.audit(d, True)

    def test_stale_after_expiry(self):
        d = m.original(True)
        row = d["cases"][0]
        next(x for x in row["frames"] if x[0] >= row["end"])[1] = "exact"
        with self.assertRaises(ValueError):
            m.audit(d, True)

    def test_duplicate_cart_read(self):
        d = m.original(True)
        d["cases"][0]["req"].append(d["cases"][0]["req"][-2])
        with self.assertRaises(ValueError):
            m.audit(d, True)

    def test_cart_request_during_unsubscribed(self):
        d = m.original(True)
        entry = next(x for x in d["cases"] if x["scene"] == "off")
        entry["req"].append(["cart", entry["start"]])
        with self.assertRaises(ValueError):
            m.audit(d, True)

    def test_real_artifacts(self):
        with zipfile.ZipFile(io.BytesIO(kit.check())) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 8)
            for name in kit.NAMES:
                self.assertEqual(z.read("browser/" + name), kit.source(kit.EXT + name))
            with zipfile.ZipFile(io.BytesIO(z.read(kit.SHOP))) as p:
                self.assertEqual(len(p.namelist()), 1)
                self.assertEqual(p.read(p.namelist()[0]), kit.source(kit.PHP))


if __name__ == "__main__":
    unittest.main()
