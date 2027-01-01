"""Check the licensed aggregate without the merchant files or a network connection."""

import csv
import hashlib
import json
import tempfile
import unittest
from collections import Counter
from datetime import date
from pathlib import Path

from optional import catch_renew_serbia as lab


class FreshPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(lab.FILE.read_bytes())
        cls.ev = cls.data["evidence"]
        cls.score = cls.data["score"]

    def test_pinned_protocol_and_outcomes(self):
        before = lab.PLAN.read_bytes().split("## 파일별".encode())[0].rstrip() + b"\n"
        self.assertEqual(
            hashlib.sha256(before).hexdigest(),
            "7c524a8b041a6c26174b900578601bf975f4479e86977dd6b9f6a02bcd754695",
        )
        self.assertEqual(lab.verify(self.data), self.score["main"])
        for change in ("claim", "input"):
            bad = json.loads(lab.FILE.read_bytes())
            if change == "claim":
                bad["score"]["main"]["total"]["truth"] += 1
            else:
                bad["evidence"]["metro"]["samples"]["main"]["groups"][0][-1] += 1
            with self.assertRaises(ValueError):
                lab.verify(bad)

    def test_strict_denominator_and_bytes(self):
        volume = Counter()
        flow = Counter()
        for k in lab.CHAINS:
            v = self.ev[k]
            volume.update(v["bytes"])
            volume["rows"] += sum(q["rows"] for q in v["audit"])
            flow.update(v["samples"]["main"]["flow"])
        self.assertEqual(
            volume,
            {"rows": 462992, "archive_bytes": 70567547, "current_bytes": 14235856},
        )
        self.assertEqual(
            flow,
            {
                "enrolled": 7500,
                "missing": 342,
                "unknown": 2932,
                "changed": 1823,
                "stable": 2403,
            },
        )
        self.assertEqual(self.score["univerexport"]["total"]["enrolled"], 0)
        self.assertEqual(self.score["univerexport_zero"]["total"]["truth"], 473)

    def test_recover_without_using_policy_code(self):
        c = Counter()
        for k in lab.CHAINS:
            for g, n in self.ev[k]["samples"]["main"]["groups"]:
                if not g[0]:
                    continue
                c["eligible"] += n
                first = g[6]
                points = {i for i in [1, 2, 3] if g[9] // (2 ** (i - 1)) % 2}
                c["until"] += n * min(points | {3})
                if g[3] and points:
                    c["ground"] += n
                    c["same"] += n * g[4]
                    if points & {first, 3}:
                        c["found"] += n
        self.assertEqual(
            c,
            {"eligible": 2403, "ground": 899, "same": 382, "found": 882, "until": 2866},
        )

    def test_tradeoffs(self):
        m = self.score["main"]["methods"]
        self.assertEqual(
            m["two"], {"reads": 4806, "hit": 882, "outside": 0, "miss": 17}
        )
        self.assertEqual(
            m["stop"], {"reads": 2744, "hit": 882, "outside": 0, "miss": 17}
        )
        self.assertEqual(
            m["all_stop"], {"reads": 2866, "hit": 899, "outside": 0, "miss": 0}
        )
        self.assertEqual(m["new_start"], m["sale"])
        self.assertEqual(m["sale"]["outside"], 52)
        self.assertEqual(
            [m[k]["hit"] for k in ("pair12", "pair13", "pair23")], [881, 880, 824]
        )
        self.assertEqual(self.score["main"]["wait_hours"], [168, 745])
        broad = self.score["all"]["methods"]
        self.assertEqual(
            [broad[k]["hit"] for k in ("two", "stop", "all_stop", "all")],
            [1540, 1524, 1550, 1567],
        )
        for label, pair in (
            ("same_name", (879, 896)),
            ("first", (429, 443)),
            ("early", (431, 432)),
            ("late", (431, 448)),
        ):
            v = self.score[label]
            self.assertEqual((v["methods"]["two"]["hit"], v["total"]["truth"]), pair)


class ObservationRules(unittest.TestCase):
    def test_day_after_sale_is_too_early(self):
        self.assertEqual(lab.probe(date(2026, 9, 29), lab.DATES), (1, 24))
        self.assertEqual(lab.probe(date(2026, 9, 30), lab.DATES), (2, 745))
        self.assertEqual(lab.probe(date(2026, 11, 30), lab.DATES), (0, 0))

    def test_spring_day_is_23_hours(self):
        dates = (date(2026, 3, 1), date(2026, 3, 30), date(2026, 4, 1))
        self.assertEqual(lab.probe(date(2026, 3, 28), dates), (0, 0))

    def test_adaptation_no_repeats(self):
        self.assertEqual(lab.schedules(0, 0, 1, 3)["two"], (3,))
        self.assertEqual(lab.schedules(3, 0, 0, 3)["two"], (3,))
        self.assertEqual(lab.schedules(1, 2, 0, 3)["updated"], (1, 2))
        self.assertEqual(lab.schedules(1, 0, 1, 3)["updated"], (1,))
        for bits in range(8):
            for first in range(4):
                sets = lab.schedules(first, 0, bits, 3)
                self.assertEqual(
                    bool(lab.qualifies(bits, bits, sets["two"])),
                    bool(lab.qualifies(bits, bits, sets["stop"])),
                )

    def test_selects_most_recent_regular_price(self):
        self.assertFalse(lab.qualifies(5, 1, (1, 2, 3)))
        self.assertTrue(lab.qualifies(5, 1, (1, 2)))
        self.assertFalse(lab.qualifies(5, 1, (2,)))

    def test_no_implicit_regular_on_partial_or_zero(self):
        r = [""] * 15
        r[8] = "4.20"
        self.assertEqual(lab.price(r, lab.DATES[0]).unit, 420)
        r[10] = "0"
        with self.assertRaises(ValueError):
            lab.price(r, lab.DATES[0])
        self.assertEqual(lab.price(r, lab.DATES[0], True).unit, 420)
        r[10:13] = ["3.10", "01-09-2026", "01-09-2026"]
        self.assertEqual(lab.price(r, lab.DATES[0]).unit, 310)
        with self.assertRaises(ValueError):
            lab.price(r, lab.DATES[1])
        for val in ["", "0", "4.20", "4.21", "1e0", "2.051"]:
            r[10] = val
            with self.assertRaises(ValueError):
                lab.price(r, lab.DATES[0], True)

    def test_no_duplicate_credit_or_format_mixing(self):
        header = [""] * 15
        header[7:9] = ["Datum cenovnika", "Redovna cena"]
        header[10:13] = [
            "Snižena cena",
            "Datum početka sniženja",
            "Datum kraja sniženja",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.csv"
            with path.open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f, delimiter=";")
                w.writerow(header)
                for i, d in enumerate(lab.DATES):
                    r = [""] * 15
                    r[4:9] = ["008", "kg", "small", d.strftime("%d-%m-%Y"), "7.00"]
                    r[-1] = "MESECNI_PRESEK" if i < 4 else "VAZECI_CENOVNIK"
                    if i in (0, 4):
                        r[10:13] = ["5.00", r[7], r[7]]
                    w.writerow(r)
                    if i == 2:
                        w.writerow(r)
                    r[6] = "large"
                    w.writerow(r)
            panels, audit = lab.read(path)
            self.assertEqual(audit[2]["unknown_keys"], 1)
            self.assertEqual(
                lab.sample(panels, 0, 4)["flow"],
                {"enrolled": 2, "unknown": 1, "stable": 1},
            )
            self.assertLess(
                lab.sizes(path, audit)["current_bytes"], path.stat().st_size
            )
