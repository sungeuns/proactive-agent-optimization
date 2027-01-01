"""Evidence independence, policy edge cases, deadlines and offline packaging."""

import io
import json
import subprocess
import tempfile
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path

from optional import catch_renew_floor as study
from optional import catch_renew_floor_bands as bands
from optional import catch_renew_floor_rotation as rotation


class FloorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shop = study.read("first")
        cls.first = study.audit(cls.shop, 0)

    def wave(self, k, mutate):
        start = sum(len(x["work"]) + 2 for x in self.shop["runs"][:k])
        x = deepcopy(self.shop["runs"][k])
        mutate(x)
        with self.assertRaises(ValueError):
            study.wave(x, 0, iter(self.shop["metrics"][start:]))

    def test_totals(self):
        out = study.payload()
        self.assertEqual(out, json.loads(study.OUT.read_bytes()))
        cases = out["results"]
        self.assertEqual(
            (
                len(cases),
                sum(x["requests"] for x in cases),
                sum(x["carts"] for x in cases),
            ),
            (60, 69000, 1404),
        )
        rare = [r for r in cases if r["scene"] == "rare"]
        self.assertEqual(sum(r["hits"] for r in rare if r["arm"] == "later"), 80)
        self.assertEqual(sum(r["requests"] for r in rare if r["arm"] == "floor"), 80)

    def test_format_and_scope(self):
        self.wave(0, lambda r: r["public"]["rates"].update({"63122": 4001}))
        self.wave(
            2,
            lambda r: r["boards"].__setitem__(
                0, r["boards"][0].replace("4,000", "4,001")
            ),
        )
        self.wave(
            5,
            lambda r: r["boards"].__setitem__(
                0, r["boards"][0].replace('"KRW"', '"USD"')
            ),
        )
        self.wave(5, lambda r: r["slate"].update(base=r["slate"]["base"] + 1))

    def test_queue(self):
        self.wave(0, lambda r: r["requests"][1].__setitem__(0, 0))
        self.wave(1, lambda r: r["requests"][-1].__setitem__(2, 400))
        self.wave(2, lambda r: r["requests"].reverse())
        self.wave(2, lambda r: r["decisions"][32].__setitem__(3, 0))

    def test_charge_and_revoke(self):
        self.wave(0, lambda r: r["work"][1][5]["bill"].update(total=99001))
        self.wave(1, lambda r: r["work"][0][5]["trace"][0].__setitem__(1, "cart"))
        self.wave(36, lambda r: r["revoked"].pop())
        self.wave(36, lambda r: r["revoked"][0].__setitem__(1, 2))

    def test_check_timing(self):
        self.wave(2, lambda r: r["work"][-1].__setitem__(4, study.STOP))
        self.wave(0, lambda r: r["work"][1].__setitem__(2, 0))
        self.wave(42, lambda r: r["work"][0].__setitem__(-1, True))
        self.wave(44, lambda r: r["requests"][-1].__setitem__(1, 1))
        self.wave(44, lambda r: r["change"].update(at=r["slate"]["base"] * 1000))

    def test_display(self):
        self.wave(2, lambda r: r["issued"][0].__setitem__(0, study.STOP))
        self.wave(2, lambda r: r["frames"][-1].__setitem__(1, "99000"))
        self.wave(2, lambda r: r["frames"][0].__setitem__(1, "99001"))
        f = deepcopy(self.shop["runs"][2])
        f["frames"][0][1] = "unknown"
        self.assertEqual(study.display(f, {1000: 1}), "unknown")

    def test_receipt_evidence(self):
        x = self.shop
        with self.assertRaises(ValueError):
            study.installation({**x, "templates": {}})
        with self.assertRaises(ValueError):
            study.installation({**x, "end": [0, 1, 0]})
        with self.assertRaises(ValueError):
            study.audit({**x, "metrics": x["metrics"] + [x["metrics"][0]]}, 0)

    def test_peak(self):
        u = study.MS
        self.assertEqual(study.peak100([[1, 1, 0], [2, 1, 100 * u]]), 1)
        self.assertEqual(study.peak100([[1, 1, 0], [2, 1, 100 * u - 1]]), 2)
        self.assertEqual(study.peak100([]), 0)

    def test_rotation(self):
        # Brute-force FIFO replay with explicit arrival order on small schedules.
        times = [i * 40 * study.MS for i in range(10)]
        costs = [(0, (143 + i * 3) * study.MS) for i in range(10)]
        for mask in range(1024):
            priority = {i for i in range(10) if mask & (1 << i)}
            targets = {0, 2, 5, 7, 8}
            expected = []
            for delay in (False, True):
                jobs = sorted(
                    (t if i in priority else t + 450 * study.MS, i)
                    for i, t in enumerate(times)
                    if delay or i in priority
                )
                score = end = 0
                for j, (at, i) in enumerate(jobs):
                    end = max(end, at) + costs[j][1]
                    score += int(end < study.STOP and i in targets)
                expected.append(score)
            self.assertEqual(
                rotation.credits(times, costs, priority, targets), tuple(expected)
            )

    def test_rotated_counts(self):
        report = rotation.report()
        self.assertEqual(report, json.loads(rotation.OUT.read_bytes()))
        for row in report["matchedTraces"]:
            self.assertEqual(row["paidSlots"] * 20, row["directHits"])
            self.assertEqual(row["tests"][0]["floor"], 40000)

    def test_priority_boundaries(self):
        self.assertEqual(bands.slot("stagger", 950, 0), 280)
        self.assertEqual(bands.slot("stagger", 951, 0), 392)
        self.assertEqual(bands.slot("stagger", 951, 1999), 783)
        for i in range(14):
            self.assertEqual(bands.slot("bands", 2**i - 1, 0), 28 * i)
        self.assertEqual(bands.slot("bands", 10**8, 27), 391)
        self.assertEqual(bands.slot("later", 1, 0), 450)
        self.assertEqual(bands.slot("spread", 1, 1999), 391)

    def test_priority_observations(self):
        self.assertEqual(bands.payload(), json.loads(bands.OUT.read_bytes()))
        row = bands.read()["runs"][0]
        row["decisions"][1][1] += 1
        with self.assertRaises(ValueError):
            bands.admission(row, study.population("rare", 2)[0])

    def test_kit(self):
        from optional import catch_renew_floor_kit as kit

        archive = kit.bundle(kit.payload())
        with (
            tempfile.TemporaryDirectory() as folder,
            zipfile.ZipFile(io.BytesIO(archive)) as z,
        ):
            self.assertIsNone(z.testzip())
            z.extractall(folder)
            html = (Path(folder) / "실습.html").read_text()
            self.assertNotIn("href=", html)
            self.assertIn("connect-src 'none'", html)
            cmd = ["node", "check.cjs", "shadow.csv"]
            self.assertIn(
                '"hundred":true', subprocess.check_output(cmd, cwd=folder, text=True)
            )


if __name__ == "__main__":
    unittest.main()
