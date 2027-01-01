"""Audit the archived experiment without launching MCP, X11 or Dunst."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_reopen_watch as lab


class WatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(lab.OUT.read_bytes())
        cls.rows = lab.verified()

    def lane(self, scene, mode):
        case = next(c for c in self.data["main"][0]["cases"] if c["scene"] == scene)
        c = deepcopy(case)
        return c, next(x for x in c["lanes"] if x["mode"] == mode)

    def test_reconstruction(self):
        counts = {
            "front": (4, 24),
            "mid": (6, 22),
            "back": (6, 22),
            "two": (6, 16),
            "poll": (8, 250),
            "listen": (8, 20),
        }
        self.assertEqual(
            lab.totals(self.rows),
            {
                m: {
                    "expected": 8,
                    "hit": hit,
                    "wrong": 0,
                    "reads": reads,
                    "samples": 5854,
                }
                for m, (hit, reads) in counts.items()
            },
        )
        self.assertEqual(len(self.rows), 84)
        self.assertEqual(
            len({(r["rep"], r["mode"], r["scene"]) for r in self.rows}), 84
        )
        for r in self.rows:
            self.assertEqual(
                r["expected"], r["scene"] in ("short", "middle", "tail", "long")
            )
            self.assertEqual(r["ms"] is not None, r["hit"])
            if r["hit"]:
                self.assertTrue(1000 <= r["ms"] < lab.SCENES[r["scene"]][1])

    def test_integrity(self):
        for field in ("app", "source", "order"):
            d = deepcopy(self.data)
            if field == "app":
                d["main"][0]["app"] = "0" * 64
            elif field == "source":
                d["inputs"].popitem()
            else:
                d["main"].reverse()
            with self.subTest(field=field), self.assertRaises(ValueError):
                lab.audit(d)
        with (
            patch.object(lab.prior.build, "package", return_value=b"changed"),
            self.assertRaises(ValueError),
        ):
            lab.audit(self.data)

    def reject(self, c, x):
        with self.assertRaises(ValueError):
            lab.score(c, x, 0)

    def test_screen_clock_and_receipt(self):
        for key in (
            "ack",
            "proof",
            "send",
            "close",
            "done",
            "card",
            "wrong",
            "gap",
            "short",
        ):
            c, x = self.lane("short", "listen")
            shown = x["frames"][1][1]
            if key == "ack":
                x["ack"] = "stale"
            elif key == "proof":
                x["proof"][3] += 1
            elif key == "send":
                x[key] = shown[0] + 1
            elif key == "close":
                x[key] = shown[-1] - 1
            elif key == "done":
                x[key] = c["new"][-1]
            elif key == "card":
                x[key]["total"] += 1
            elif key == "wrong":
                x["frames"][1][0] = "old"
            else:
                if key == "gap":
                    del shown[2:21]
                else:
                    shown.pop()
                x["proof"] = [4, *lab.prior.span(shown)]
            with self.subTest(key=key):
                self.reject(c, x)

    def test_eligibility_and_silence(self):
        for scene, mode in (
            ("revoked", "two"),
            ("missing", "listen"),
            ("higher", "poll"),
            ("short", "two"),
            ("middle", "back"),
        ):
            c, x = self.lane(scene, mode)
            r = lab.score(c, x, 0)
            self.assertFalse(r["hit"])
            self.assertEqual(r["expected"], scene in ("short", "middle"))
            x["frames"][0][0] = "expected"
            self.reject(c, x)
        c, x = self.lane("revoked", "listen")
        c["revoked"] = c["at"] + 1
        self.reject(c, x)
        c, x = self.lane("higher", "mid")
        c["new"][3] -= 1
        self.reject(c, x)

    def test_body_reads_and_change_notifications(self):
        c, x = self.lane("tail", "listen")
        self.assertEqual([r[1] for r in x["reads"]], [3, 4])
        x["reads"].pop(0)
        self.reject(c, x)
        c, x = self.lane("middle", "listen")
        c["updates"] = 0
        self.reject(c, x)
        c, x = self.lane("middle", "poll")
        x["reads"][-1][0] = c["at"] - 1
        self.reject(c, x)
        c, x = self.lane("missing", "poll")
        x["reads"].pop()
        self.reject(c, x)
        c, x = self.lane("tail", "front")
        x["reads"][1][0] = c["cut"] + 799
        self.reject(c, x)

    def test_no_parallel_read_or_skipped_pass(self):
        c, x = self.lane("missing", "front")
        x["reads"][1][1:] = [3, c["cut"] + 900]
        self.reject(c, x)
        c, x = self.lane("missing", "front")
        x["reads"][1] = [c["cut"] + 950, 3, c["cut"] + 950]
        self.reject(c, x)
