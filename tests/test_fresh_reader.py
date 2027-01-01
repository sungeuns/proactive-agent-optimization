"""Independently check which current offers survived reader cache and signal lag."""

import json
import unittest
from copy import deepcopy
from itertools import permutations

from optional import fresh_reader as f
from optional import fresh_reader_replay as replay


class FreshReader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(f.OUT.read_bytes())
        cls.results = dict(f.summary(cls.data))
        cls.rows = {
            (p["fmt"], p["lag"], p["lane"]): p["rows"] for p in cls.data["panels"]
        }

    def test_calls_and_formats(self):
        self.assertEqual(len(self.rows) * 36, 3024)
        for field, count in (
            ("web_fetch", 2414),
            ("requests", 1380),
            ("conditional", 288),
            ("errors", 56),
            ("held", 178),
        ):
            self.assertEqual(sum(r[field] for r in self.results.values()), count)
        for key, r in self.results.items():
            fmt, lag, lane = key
            if fmt != "html":
                continue
            pair = self.results["linked", lag, lane]
            self.assertGreater(pair["size"], r["size"])
            self.assertEqual(pair | {"size": 0}, r | {"size": 0})
            for a, b in zip(
                self.rows[key], self.rows["linked", lag, lane], strict=True
            ):
                if lane not in ("origin", "edge"):
                    self.assertEqual(a["seen"], b["seen"])

    def test_matched_one_slot_lag(self):
        score = {k[2]: r for k, r in self.results.items() if k[:2] == ("html", 1)}
        for mode, expect in {
            "stable": (3, 0, 0, 1),
            "store": (3, 0, 0, 1),
            "revalidate": (3, 0, 0, 1),
            "path": (5, 2, 8, 11),
            "query": (5, 2, 8, 11),
            "checked": (5, 2, 0, 11),
            "repair": (23, 12, 3, 20),
            "unready": (23, 12, 3, 20),
            "release": (23, 12, 6, 11),
            "signal": (34, 18, 1, 22),
            "origin": (36, 19, 0, 36),
            "edge": (25, 12, 4, 36),
        }.items():
            row = score[mode]
            self.assertEqual(
                tuple(row[x] for x in ("current", "best", "wasted", "requests")), expect
            )
            self.assertEqual(row["issues"], [2, 4, 6, 7, 8, 10, 11])
        self.assertEqual(score["release"]["selected"], [2, 4, 6, 7, 8, 11])
        self.assertEqual(score["origin"]["conditional"], 24)
        self.assertEqual(score["unready"]["errors"], 9)
        self.assertEqual(score["path"]["mismatches"], 31)

    def test_wrong_body_one_get_and_recovery(self):
        path = self.rows["html", 1, "path"][3:6]
        self.assertEqual(
            path[0]["requests"],
            [
                {
                    "bytes": 448,
                    "control": "no-store",
                    "prior": None,
                    "rev": 1,
                    "status": 200,
                }
            ],
        )
        for row in path:
            self.assertEqual(row["target"], 2)
            self.assertEqual(row["seen"]["revision"], 1)
        for row in path[1:]:
            self.assertTrue(row["seen"]["cached"])
            self.assertFalse(row["requests"])
        repair = self.rows["html", 1, "repair"][3:6]
        self.assertEqual(
            [r["seen"]["source"] for r in repair], ["default", "direct", "held"]
        )
        self.assertEqual([r["seen"]["revision"] for r in repair], [1, 2, 2])
        pending = self.rows["html", 1, "unready"][3:6]
        self.assertEqual(
            [c["status"] for r in pending for c in r["requests"]], [503, 200]
        )

    def test_eligible_reference(self):
        # Independent cart oracle for first choice and time eligibility.
        truth = [None, "K", None, "K", None, "Q", "K", "Q", None, "Q", "Q", None]
        lengths = [0, 3, 0, 3, 0, 3, 3, 3, 0, 1, 3, 0]
        winners = [
            s if j < m else None
            for s, m in zip(truth, lengths, strict=True)
            for j in range(3)
        ]
        self.assertEqual(sum(bool(x) for x in winners), 19)
        for key, rows in self.rows.items():
            if key[2] in ("origin", "edge"):
                continue
            count = 0
            for i, row in enumerate(rows):
                rev = row["seen"].get("revision")
                if not rev or not winners[i]:
                    continue
                if (
                    key[2] in ("checked", "repair", "unready", "release")
                    and row["target"] != rev
                ):
                    continue
                body = self.data["texts"][row["seen"]["id"]]
                if body.splitlines()[0].split("Ends ")[1] <= f.date(i):
                    continue
                options = []
                for j, sku in enumerate(("QUEEN", "KING")):
                    line = next(
                        s
                        for s in body.splitlines()
                        if s.startswith("SKU BED-" + sku + " ")
                    )
                    if line.endswith("Sold out"):
                        continue
                    price = int(line.split("KRW ")[1].split()[0])
                    total = price - 10000
                    if (total if "after coupon" in body else price) < 100000:
                        total += 15000
                    if total <= 100000:
                        options.append((total, j, sku[0]))
                count += int(bool(options) and min(options)[2] == winners[i])
            self.assertEqual(self.results[key]["best"], count)

    def test_reject_corruption(self):
        for change in (
            "control",
            "msg",
            "id",
            "cache",
            "html",
            "clock",
            "lost",
            "path",
        ):
            copy = deepcopy(self.data)
            r = copy["panels"][19]["rows"][3]
            if change == "control":
                r["requests"][0]["control"] = "public"
            elif change == "msg":
                r["signal"] = 1
            elif change == "id":
                r["seen"]["id"] = 9
            elif change == "cache":
                r["seen"]["cached"] = True
            elif change == "html":
                copy["texts"][1] = copy["texts"][1].replace("96000", "90000")
            elif change == "clock":
                copy["texts"][1] = copy["texts"][1].replace("03:00:08", "03:00:09")
            elif change == "lost":
                r["requests"] = []
            else:
                r["path"] += "/v2"
            with self.assertRaises(ValueError):
                f.validate(copy)

    def test_followup_rotates_all_signal_positions(self):
        data = replay.evaluate()
        self.assertEqual(data, json.loads(replay.REPORT.read_bytes()))
        for kind, cases in data.items():
            self.assertEqual(
                [(r["missing"], r["late"]) for r in cases],
                list(permutations(range(2, 13), 2)),
            )
            for case in cases:
                by = case["by"]
                for name, n in (
                    ("every", 19),
                    ("fixed0", 19),
                    ("fixed1", 12),
                    ("fixed2", 6),
                ):
                    self.assertEqual(by[name]["best"], n)
                self.assertEqual(by["newer"]["requests"], 11)
                self.assertEqual(by["candidate"]["wasted"], 0)
                if kind == "none":
                    self.assertEqual(by["any"], by["newer"])
            self.assertEqual(replay.describe(cases, "gap")["best"], [17, 17.84, 19])
