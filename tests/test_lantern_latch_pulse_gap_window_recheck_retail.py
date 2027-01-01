"""Local artificial listings and the pinned research panel. No raw identifiers stored."""

import shutil
import subprocess
import unittest
from tempfile import TemporaryDirectory

from optional import lantern_latch_pulse_gap_window_recheck_retail as retail
from tools.sale_times import Invalid


def offer(second, price, *, sku="a", seller="s", fee=0, flag="no", late=False):
    timestamp = (16658 if late else 16328) * 86400 + second
    parts = [
        sku,
        str(timestamp),
        seller,
        str(price),
        "",
        "",
        "",
        str(fee),
        "",
        "",
        "",
        "",
        flag,
        "no",
    ]
    if late:
        parts += ["", ""]
    return ("\t".join(parts) + "\n").encode("ascii")


@unittest.skipUnless(shutil.which("g++"), "Needs C++17 for local reducer")
class Listing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.exe = retail.compile_reducer(folder.name)

    def replay(self, rows, year="2014"):
        output = subprocess.check_output([self.exe], input=b"".join(rows))
        doc = retail.parse(output.decode("ascii"))
        for row in doc.values():
            retail.check_period(row)
        return doc[year]

    def test_equal_price_return_between_hourly_observations(self):
        path = [(3500, 100), (3600, 95), (4000, 96), (5400, 95), (7200, 95), (7400, 95)]
        r = self.replay([offer(t, x) for t, x in path])
        self.assertEqual(
            [r[k] for k in ("entries", "repeat", "same_total", "single")], [2, 1, 1, 1]
        )
        x = r["arms"]["hour_online"]
        self.assertEqual(
            x["all"],
            {
                "denominator": 2,
                "current": 1,
                "history": 2,
                "guarded_current": 0,
                "guarded_history": 1,
            },
        )
        self.assertEqual(x["repeat"]["current"], 0)
        self.assertEqual(x["repeat"]["history"], 1)
        self.assertEqual(r["arms"]["all_online"]["all"]["current"], 2)

    def test_boundaries_missing_and_nonmatching_conditions(self):
        for middle in (
            [offer(1800, 90, seller="x")],
            [offer(1800, 90, flag="yes")],
            [offer(1800, 90, fee=-1)],
            [offer(1800, 90), offer(1800, 95)],
            [offer(1801, 90)],
        ):
            r = self.replay(
                [
                    offer(0, 100),
                    *middle,
                    offer(1900, 95),
                    offer(1950, 100),
                    offer(2000, 94),
                ]
            )
            self.assertEqual(r["entries"], 0)
            self.assertEqual(r["broken"] + r["gaps"], 1)

    def test_shipping_only(self):
        row = self.replay([offer(0, 95, fee=5), offer(2, 95), offer(8, 95)])
        self.assertEqual(row["entries"], 1)
        self.assertEqual(row["arms"]["all_online"]["all"]["guarded_current"], 1)

    def test_cent_floor(self):
        path = [
            offer(0, 95, fee="5.01", late=True),
            offer(300, "95.01", late=True),
            offer(600, 95, late=True),
            offer(605, 95, late=True),
        ]
        r = self.replay(path, "2015")
        self.assertEqual(r["entries"], 1)
        self.assertEqual(r["adjacent"], 3)
        self.assertEqual(r["arms"]["all_online"]["all"]["guarded_history"], 1)

    def test_reject_conflicting_enrollment_and_merge_identical(self):
        for x, w in ((100, 1), (99, 0)):
            r = self.replay([offer(2, 100), offer(2, x), offer(4, 89)])
            self.assertEqual(r["registered"], w)
            self.assertEqual(r["entries"], w)

    def test_midnight_reenrolls_and_four_second_guard_is_insufficient(self):
        r = self.replay(
            [
                offer(86390, 100),
                offer(86392, 94),
                offer(86396, 95),
                offer(86400, 91),
                offer(86500, 90),
            ]
        )
        self.assertEqual((r["registered"], r["entries"]), (2, 1))
        self.assertEqual(r["arms"]["all_online"]["all"]["guarded_history"], 0)

    def test_screen_positions_and_determinism(self):
        rows = [
            offer(2000 + 600 * j, 100 - (j % 2) * 10, sku=str(k))
            for k in range(150)
            for j in range(75)
        ]
        panel = self.replay(rows)
        self.assertEqual(panel, self.replay(rows))
        for prefix in ("all", "hour"):
            s = panel["arms"]
            self.assertLess(
                s[prefix + "_primary"]["all"]["history"],
                s[prefix + "_either"]["all"]["history"],
            )
            self.assertLess(
                s[prefix + "_either"]["all"]["history"],
                s[prefix + "_online"]["all"]["history"],
            )

    def test_hourly_control_uses_first_product_observation_only(self):
        # Seconds 1,800 and 2,000 record a short discount bracketed by two
        # high quotes. History must not alert on an expired dip at 3,600.
        row = self.replay(
            [offer(0, 100), offer(1800, 94), offer(2000, 94), offer(3600, 101)]
        )
        self.assertEqual(row["entries"], 1)
        self.assertEqual(row["arms"]["hour_online"]["all"]["history"], 0)
        self.assertEqual(row["arms"]["all_online"]["all"]["guarded_history"], 1)


class Pinned(unittest.TestCase):
    def test_checked_hash_and_periods(self):
        doc = retail.read()
        self.assertEqual(sum(r["rows"] for r in doc["panels"].values()), 209656980)
        for r in doc["panels"].values():
            self.assertGreater(r["repeat"], 0)
            self.assertGreaterEqual(r["entries"], r["single"])

    def test_bad_aggregate(self):
        doc = retail.read()
        row = doc["panels"]["2014"]
        row["arms"]["all_primary"]["repeat"]["history"] = row["repeat"] + 1
        with self.assertRaises(Invalid):
            retail.check(doc)
