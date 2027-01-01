"""No shop, network, new tickets or timing dependencies."""

import unittest
from copy import deepcopy

from optional import scarcity_invite_check as check


def sample():
    """Three previously observed carts, shifted in time for checker tests only."""
    source = check.base.read()["waves"][0]["fresh"]
    rows = deepcopy(source["rows"][:3])
    for row in rows:
        for call in row["calls"]:
            call[1] -= source["begin"]
            call[2] -= source["begin"]
    chunk = {"rows": rows, "unique": [3] * 3, "begin": 0, "done": 630}
    return {
        "first": 3,
        "mode": "three",
        "winner": [3, 631],
        "waves": [{"allocated": 3, "chunks": [chunk]}],
        "status": {
            "turn": 1,
            "parallel": 3,
            "limit": 1,
            "end": 5,
            "states": {"passed": 2, "issued": 1},
        },
    }


class Invite(unittest.TestCase):
    def test_replay(self):
        b = check.replay(check.base.read())
        self.assertEqual(
            [
                b[k]
                for k in ("started", "completed", "carts", "rest", "request", "body")
            ],
            [27, 24, 100, 300, 17400, 490000],
        )
        self.assertEqual([x["eligible"] for x in b["cases"]], [24, 22, 17, 16, 0])
        self.assertEqual(
            [x["own_ms"] for x in b["cases"]], [626, 625, 1759, 1773, 6340]
        )
        self.assertEqual(b["cases"][0]["earliest"], [3, 625])
        self.assertIsNone(b["cases"][-1]["earliest"])

    def test_grant(self):
        a = sample()
        self.assertEqual(check.attempt(a, 3, "three")["rest"], 9)
        for bad in (None, [1, 631], [3, 629], [3, 5000], [3, True]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check.attempt({**a, "winner": bad}, 3, "three")

    def test_batch_deadline(self):
        a = sample()
        a["waves"][0]["chunks"][0]["done"] = 5000
        with self.assertRaises(ValueError):
            check.attempt(a, 3, "three")
        a["winner"] = None
        a["status"]["states"] = {"expired": 3}
        self.assertEqual(check.attempt(a, 3, "three")["completed"], 3)

    def test_sweep_cancels_unused_tickets(self):
        a = sample()
        a["mode"] = "sweep"
        first = a["waves"][0]["chunks"][0]
        first["rows"].pop()
        first["unique"] = [2] * 3
        a["waves"][0]["allocated"] = 2
        second = sample()["waves"][0]["chunks"][0]
        for row in second["rows"]:
            for call in row["calls"]:
                call[1] += 640
                call[2] += 640
        second.update(begin=640, done=1270)
        a["waves"].append({"allocated": 6, "chunks": [second]})
        a["winner"] = [3, 1271]
        a["status"] = {
            "turn": 2,
            "end": 5,
            "limit": 1,
            "sizes": [2, 6, 92],
            "states": {"issued": 1, "passed": 5, "full": 2},
        }
        result = check.attempt(a, 3, "sweep")
        self.assertEqual(
            (result["allocated"], result["carts"], result["rest"]), (8, 5, 15)
        )
        a["status"]["states"].update(passed=2, expired=3)
        with self.assertRaises(ValueError):
            check.attempt(a, 3, "sweep")

    def test_projection_mutations(self):
        for path, bad in [
            (["waves", 0, "allocated"], 2),
            (["status", "turn"], True),
            (["status", "states", "issued"], 2),
            (["status", "states", "passed"], 1),
            (["waves", 0, "chunks", 0, "unique", 1], 1),
            (["waves", 0, "chunks", 0, "rows", 1, "seen", "total"], "99999"),
            (["waves", 0, "chunks", 0, "rows", 0, "calls", 1, 1], 0),
            (["waves", 0, "chunks", 0, "rows", 0, "calls", 2, 5], 10),
            (["waves", 0, "chunks", 0, "rows", 2, "calls", 0, 0], "cart/add-item"),
        ]:
            a = sample()
            obj = a
            for k in path[:-1]:
                obj = obj[k]
            obj[path[-1]] = bad
            with self.subTest(path=path), self.assertRaises(ValueError):
                check.attempt(a, 3, "three")

    @unittest.skipUnless(check.FILE.exists(), "optional live archive unavailable")
    def test_live(self):
        a = check.read()
        b = check.base.read()
        rows = check.verify(a, b)["attempts"]
        self.assertEqual(len(rows), 15)
        self.assertEqual(sum(r["rest"] for r in rows), 3 * a["opened"])
        for key, value in [
            ("opened", 1),
            ("attempts", a["attempts"][::-1]),
            ("after", {**a["after"], "held": 1}),
            ("after", a["before"]),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                check.verify({**a, key: value}, b)
