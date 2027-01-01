"""Independent virtual-display output is the scoring source."""

import json
import unittest

from optional import catch_renew_honour_stall as lab


class Stall(unittest.TestCase):
    def test_primary(self):
        a = lab.verified()
        self.assertEqual((a["frames"], a["unknown"], a["slow"]), (4912, 0, 1))
        rows = [r for r in a["records"] if r["scene"] in {"long-busy", "short-busy"}]
        self.assertEqual(sum(r["late"] for r in rows if r["method"] == "timer"), 6)
        self.assertEqual(sum(r["late"] for r in rows if r["method"] == "fixed"), 0)
        self.assertEqual(sum(r["ok"] for r in rows if r["method"] == "early"), 3)
        self.assertEqual(sum(r["ok"] for r in rows if r["method"] == "fixed"), 6)
        self.assertEqual([s["both"] for s in lab.summary(a).values()], [10, 16, 12, 16])

    def test_reappearance(self):
        a = lab.verified(True)
        self.assertEqual(a["frames"], 2768)
        rows = [
            r
            for r in a["records"]
            if r["scene"] == "withdraw-busy" and r["method"] == "pulse"
        ]
        self.assertEqual([r["samples"] for r in rows], [0, 0, 1])
        self.assertEqual(rows[-1]["extra"], 596)
        d = json.loads(lab.FAST.read_bytes())
        r = next(
            x for x in d["runs"] if x["scene"] == "withdraw-busy" and x["rep"] == 2
        )
        k = r["config"]["order"].index("pulse")
        states = [(x[k], t[0][0], t[-1][0]) for x, t in r["raw"]]
        blank = d["controls"]["blank"]
        self.assertEqual(
            states[-4:],
            [
                (blank, 1241, 1535),
                (blank, 1544, 1848),
                (d["controls"]["correct"], 1856, 1856),
                (blank, 1866, 2134),
            ],
        )

    def test_clipping(self):
        first = [(x, x, True) for x in range(0, 1001, 100)]
        self.assertEqual(lab.score(first, 1000)["late"], 1)
        self.assertEqual(lab.score(first, 1000)["ok"], 0)
        self.assertEqual(lab.score(first, 1001)["ok"], 1)
        self.assertEqual(lab.score(first[:4] + first[5:], 1001)["ok"], 0)
        self.assertEqual(
            lab.score(first[:4] + [(400, 400, False)] + first[5:], 1001)["duration"],
            500,
        )

    def test_invalid(self):
        for apply in (
            lambda d: d["controls"].update(correct=d["controls"]["wrong"]),
            lambda d: d["images"].update(
                {d["controls"]["correct"]: d["images"][d["controls"]["wrong"]]}
            ),
            lambda d: d["runs"][0]["config"].update(expiry=100),
            lambda d: d["runs"][0]["raw"][0][1][0].__setitem__(2, 900),
            lambda d: d["runs"][0]["raw"][0][0].__setitem__(1, "unknown"),
            lambda d: d["runs"][1]["log"].update(busy=[10, 20]),
            lambda d: d["runs"][5]["log"].update(change=[1260, 1261]),
            lambda d: d["runs"][6]["log"].update(
                hidden=[[1350, "visible"], [1825, "visible"]]
            ),
        ):
            doc = json.loads(lab.PATH.read_bytes())
            apply(doc)
            with self.assertRaises(ValueError):
                lab.audit(doc)
