"""Counterfactual checks of the measured coupon bulletin panels."""

import io
import unittest
import zipfile
from contextlib import contextmanager

from optional import lantern_bulletin as v
from tools import roster_kit


class BulletinTrials(unittest.TestCase):
    def test_paired(self):
        docs = {k: v.load(k) for k in v.groups.GROUPS}
        results = v.combined(docs)
        self.assertEqual(sum(d["measurement"]["requests"] for d in docs.values()), 380)
        self.assertEqual(
            [results["open"]["scores"][k]["hit"] for k in v.MODES],
            [12, 18, 32, 32, 34, 34],
        )
        self.assertEqual(
            [results["last"]["scores"][k]["hit"] for k in v.MODES],
            [12, 18, 0, 12, 34, 34],
        )
        self.assertEqual(
            results["open"]["matched"]["model"],
            {
                "pairs": 32,
                "before_ms": 1913.5,
                "after_ms": 143.5,
                "median_ratio": 12.915,
                "at_least_ten": 30,
            },
        )
        self.assertIsNone(results["last"]["matched"]["model"])
        self.assertEqual(results["last"]["scores"]["marker"]["strict"], 34)
        self.assertEqual(results["last"]["scores"]["json"]["strict"], 33)

    @contextmanager
    def reject(self, key):
        obj = v.load(key)
        yield obj["measurement"]["rows"]
        with self.assertRaises((RuntimeError, ValueError)):
            v.check(key, obj)

    def test_controls(self):
        with self.reject("open-extra") as rows:
            rows[-2]["grant"]["allowed"] = True
        with self.reject("last-extra") as rows:
            rows[-1]["start"] -= 200
        with self.reject("open-extra") as rows:
            rows[-4]["truth"]["total"] = 94200
        with self.reject("last-extra") as rows:
            rows[-3]["lanes"]["marker"]["send"] = rows[-3]["start"] + 300

    def test_raw_data(self):
        with self.reject("last-extra") as rows:
            rows[0]["seller"]["body"]["marker"] += "x"
        with self.reject("last-base") as rows:
            rows[0]["lanes"]["marker"]["choice"] = "NOPE0012"
        with self.reject("last-base") as rows:
            rows[0]["bills"][0]["code"] = "NOPE0012"
        with self.reject("open-base") as rows:
            rows[0]["lanes"]["marker"]["ms"] = 60000
        with self.reject("open-extra") as rows:
            rows.pop()

    def test_replay_roundtrip(self):
        r = v.check("woo", v.load("woo"))
        self.assertEqual(r["stored"]["attribute"], 34)
        self.assertEqual(r["stored"]["script"], 0)
        self.assertEqual((r["rendered"]["strict"], r["rendered"]["adjusted"]), (25, 34))
        with self.reject("woo") as rows:
            rows[0]["marker"]["rendered"] = rows[0]["plain"]["rendered"]

    def test_observed_before_deadline(self):
        longest = v.groups.run.longest
        frames = [(t, "A") for t in range(0, 1001, 50)]
        self.assertEqual(longest(frames, "A", 500), [0, 450])
        self.assertEqual(longest(frames, "A", 501), [0, 500])
        self.assertEqual(longest(frames[:7] + frames[10:], "A", 1100), [500, 500])
        frames[10] = (500, "different")
        self.assertEqual(longest(frames, "A", 1100), [0, 450])

    def test_kit(self):
        with zipfile.ZipFile(io.BytesIO(roster_kit.package())) as z:
            for name in (
                "docs/coupon.ko.html",
                "pilot/lantern-bulletin.ko.md",
                "examples/lantern/bulletin.py",
                "examples/lantern/bulletin.php",
                "tools/lantern_bulletin_agent.py",
            ):
                self.assertEqual(
                    z.read(roster_kit.NAME + "/" + name), (v.ROOT / name).read_bytes()
                )
