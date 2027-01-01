"""Recheck live traces, calendar orders, cancellations and measured HTTP bytes."""

import hashlib
import io
import sqlite3
import unittest
from contextlib import closing
from zipfile import ZipFile

from optional import lantern_chime_kit as kit
from optional import lantern_chime_trial as t
from tools.lantern_chime_inbox import Inbox


class Evidence(unittest.TestCase):
    def test_scores(self):
        for again, target in enumerate(
            ([[5, 3, 7, 7, 7, 7], [4, 3, 4, 3, 4, 5]], [[4] * 6])
        ):
            groups = list(t.groups(t.verify(t.load(again))))
            self.assertEqual(
                [[v["shown"] for v in group.values()] for group in groups],
                target + [[0] * 6],
            )

    def test_invalid(self):
        for again, mutate in (
            (False, lambda c: c["arrivals"].pop()),
            (False, lambda c: c["edits"][0][2].update(ical="new")),
            (False, lambda c: c["edits"][1][1][1].update(check=1)),
            (False, lambda c: c["reads"][0]["users"][0]["db"].update(total=1)),
            (False, lambda c: c["reads"][0]["users"][0].update(hint=0)),
            (True, lambda c: c["registered"].update(html="")),
            (True, lambda c: c["wire"][2][4].update(bytes=0)),
            (True, lambda c: c["wire"][6][4].update(digest="wrong")),
        ):
            d = t.load(again)
            mutate(d["cases"][0])
            with self.assertRaises(ValueError):
                t.verify(d)

    def test_measured_cost(self):
        data = kit.data()
        self.assertEqual([len(g) for g in data], [7, 7, 3, 7, 3])
        self.assertEqual(
            [sum(x["scores"][k]["http"] for x in data[3]) for k in t.MODES],
            [25252, 24090, 16969, 17417, 17590, 18038],
        )
        for group in data:
            for c in group:
                for r in c["scores"].values():
                    self.assertLessEqual(len(r["checks"]), 3)
                    if r["ok"]:
                        self.assertLess(r["cleared"], c["sequence"][-1] + 3000)
                        self.assertGreaterEqual(r["visible"], 500)

    def test_storage_with_actual_packets(self):
        uid = "ow-LEAD-B@shop.invalid"
        for c in t.load()["cases"]:
            with closing(sqlite3.connect(":memory:")) as db:
                start = c["epoch"]
                w = Inbox.enroll(db, "shop", uid, start, start + 14000, allowed=True)
                if c["case"] == "revoke":
                    w.observe(c["revoked"], allowed=False)
                highest = -1
                for _, seen, j in c["arrivals"]:
                    body = c["edits"][j - 1][2]["ical"].encode()
                    out = w.observe(seen, allowed=True, source="shop", raw=body)
                    highest = max(highest, j)
                    if "revoked" in c:
                        self.assertEqual(out["state"], "revoked")
                        continue
                    self.assertEqual(out["seq"], highest)
                    if c["case"] == "cancel":
                        self.assertEqual(out["state"], "cancelled")
                    else:
                        self.assertEqual(
                            out["candidate_ms"],
                            max(
                                seen,
                                c["edits"][highest - 1][1][1]["check"] * 1000 + 500,
                            ),
                        )

    def test_package(self):
        source, html, content = kit.build()
        self.assertEqual(source, kit.DATA.read_bytes())
        self.assertIn(b"connect-src 'none'", html)
        self.assertNotIn(b'src="lantern-', html)
        with ZipFile(io.BytesIO(content)) as z:
            self.assertIsNone(z.testzip())
            for file, expected in (
                (
                    "notice.ics",
                    "dfdc45a9448ea3aa24a8588158b1da498e7a7e7c82bae932bd03c7543d0f9d2a",
                ),
                (
                    "notice.html",
                    "8eb50475ee2713d2f5f34ed895acfe65cc8c7788c519825bedd89bef773d7dd0",
                ),
            ):
                self.assertEqual(
                    hashlib.sha256(z.read(kit.NAME + "/" + file)).hexdigest(), expected
                )
