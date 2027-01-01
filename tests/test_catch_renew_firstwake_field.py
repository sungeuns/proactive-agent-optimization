"""Offline checks for the preserved timer evidence and the portable adapter."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_firstwake_field as study

wake = study.wake
app = wake.app


class Wake(unittest.TestCase):
    def setUp(self):
        rows = wake.demo()
        self.first = rows[0]["input"]
        self.review = rows[2]["input"]
        self.due = self.review["fired_ms"]
        self.cart = self.review["quote"]
        self.watch = self.review["watch"]

    def test_calendar_only(self):
        for fmt in ("html", "json"):
            plan = app.read(self.first["calendar"], "json")
            d = self.first | {"kind": fmt, "calendar": app.render(plan, fmt)}
            self.assertEqual(
                wake.decide("next", d), {"action": "schedule", "at_ms": self.due}
            )
            self.assertEqual(
                wake.decide("next", d | {"now_ms": self.due})["action"], "check"
            )
            self.assertEqual(
                wake.decide("next", d | {"now_ms": self.due - 1})["action"], "schedule"
            )

    def test_private_expiry(self):
        for w in ({"enabled": False}, {"until_ms": self.due}, {"prior": 100000}):
            self.assertEqual(
                wake.decide("next", self.first | {"watch": self.watch | w})["action"],
                "hold",
            )

    def test_conflicting_or_older_edition(self):
        current = app.read(self.first["calendar"], "json")
        future = copy.deepcopy(current)
        future["asof"] += 1
        future["steps"][0]["from"] += 1
        for other in (current | {"until": current["until"] + 1}, future):
            with self.assertRaises(ValueError):
                wake.decide("next", self.first | {"previous": other})

    def test_no_future_early_or_stale(self):
        for q in (
            {"observed_ms": self.due - 1},
            {"observed_ms": self.due + 26},
            {"expires_ms": self.due + 25},
        ):
            self.assertEqual(
                wake.decide("review", self.review | {"quote": self.cart | q})["action"],
                "hold",
            )
        self.assertEqual(
            wake.decide("review", self.review | {"now_ms": self.due + 1020})["reason"],
            "stale",
        )

    def test_cart_binding(self):
        for bad in (
            {"stock": False},
            {"total": 100001},
            {"quantity": 2},
            {"currency": "USD"},
            {"store": "other"},
            {"sku": "other"},
        ):
            self.assertEqual(
                wake.decide("review", self.review | {"quote": self.cart | bad})[
                    "action"
                ],
                "hold",
            )

    def test_private_watch_after_quote(self):
        for w in ({"enabled": False}, {"limit": 90000}, {"until_ms": self.due + 25}):
            self.assertEqual(
                wake.decide("review", self.review | {"watch": self.watch | w})[
                    "action"
                ],
                "hold",
            )

    def test_bad_data_never_passes(self):
        for q in (
            {"quantity": True},
            {"total": -1},
            {"total": 100000.0},
            {"stock": 1},
            {"expires_ms": True},
        ):
            with self.assertRaises(ValueError):
                wake.decide("review", self.review | {"quote": self.cart | q})
        with self.assertRaises(ValueError):
            wake.decide("next", self.first | {"at_ms": self.due})

    def test_expiry_bound(self):
        out = wake.decide("review", self.review)
        self.assertEqual(
            out, {"action": "candidate", "total": 100000, "before_ms": self.due + 1020}
        )
        limited = self.review | {"watch": self.watch | {"until_ms": self.due + 26}}
        self.assertEqual(wake.decide("review", limited)["before_ms"], self.due + 26)


class Group(unittest.TestCase):
    def test_demo(self):
        demo = study.grouped.demo()
        self.assertEqual(
            demo["next"]["groups"], [{"at_ms": 1900000060000, "indexes": [0, 1]}]
        )
        self.assertEqual([d["action"] for d in demo["review"]], ["candidate", "hold"])

    def test_same_owner_private_map(self):
        data = study.burst.fixture(1900000000, 1)
        for d in data:
            d["now_ms"] = 1900000000000
        data[3]["watch"]["enabled"] = False
        out = study.grouped.decide("next", data)
        self.assertEqual(out["hold"], [3])
        self.assertEqual(len(out["groups"][0]["indexes"]), 63)
        self.assertNotIn("item-", json.dumps(out))

    def test_invalid_group(self):
        d = wake.demo()[0]["input"]
        other = d | {"watch": d["watch"] | {"sku": "B"}}
        for bad in (
            [],
            [d, d],
            [d, other | {"now_ms": d["now_ms"] + 1}],
            [d, other | {"kind": "html"}],
            [d, other | {"calendar": "{}"}],
            [d] * 65,
        ):
            with self.assertRaises(ValueError):
                study.grouped.decide("next", bad)

    def test_unpack(self):
        with tempfile.TemporaryDirectory() as t:
            for name, mod in (
                ("Plan", app),
                ("Terms", app.terms),
                ("Wake", wake),
                ("Group", study.grouped),
            ):
                (Path(t) / (name + ".py")).write_bytes(Path(mod.__file__).read_bytes())

            def run(name, op, data=b""):
                return subprocess.run(
                    [sys.executable, "-B", "-S", name + ".py", op],
                    cwd=t,
                    input=data,
                    capture_output=True,
                    check=False,
                    timeout=10,
                )

            for name, mod in (("Wake", wake), ("Group", study.grouped)):
                self.assertEqual(json.loads(run(name, "demo").stdout), mod.demo())
                bad = run(name, "next", b'{"now_ms":1,"now_ms":2}')
                self.assertNotEqual(bad.returncode, 0)
                self.assertEqual(json.loads(bad.stdout)["action"], "hold")
            for row in wake.demo():
                out = run("Wake", row["operation"], json.dumps(row["input"]).encode())
                self.assertEqual(json.loads(out.stdout), row["output"])
            first = wake.demo()[0]["input"]
            group = run("Group", "next", json.dumps([first]).encode())
            self.assertEqual(json.loads(group.stdout)["groups"][0]["indexes"], [0])


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = study.check()

    def test_real_recovery(self):
        d = self.report["measured"]
        self.assertEqual(
            (d["restored"], d["moved"], d["disarmed"], d["calls"]), (22, 4, 4, 18)
        )
        self.assertEqual(
            (d["duplicates"], d["auditPending"], d["candidates"]), (0, 0, 6)
        )
        for fmt in ("html", "json"):
            arm = d["formats"][fmt]
            self.assertEqual(arm["movedHits"], {"refresh": 2, "frozen": 0})
            self.assertEqual((arm["hits"], arm["wrong"]), (3, 0))

    def test_grouping_cost(self):
        b = self.report["burst"]
        self.assertEqual((b["calls"], b["items"]), (146, 384))
        self.assertEqual([r["hits"] for r in b["rounds"]], [12, 48, 48, 48, 48, 13])
        self.assertTrue(
            all(r["wrong"] == r["expiredBeforeReturn"] == 0 for r in b["rounds"])
        )

    def test_tamper(self):
        original = study.signed(study.RAW, study.PIN)
        for change in (
            lambda stage: stage["events"].pop(),
            lambda stage: stage["calls"].append(stage["calls"][0]),
            lambda stage: stage["calls"][0]["quote"].update(total=1),
            lambda stage: stage["calls"][0]["decision"].update(action="candidate"),
            lambda stage: stage["armed"].update(extra=1),
        ):
            trace = copy.deepcopy(original)
            change(trace["run"])
            with self.assertRaises(ValueError):
                study.verify(trace)

    def test_reject_tampered_burst(self):
        trace = study.signed(study.BURST, study.BURST_PIN)
        trace["run"]["calls"][-1]["rows"].clear()
        with self.assertRaises(ValueError):
            study.verify_burst(trace)


if __name__ == "__main__":
    unittest.main()
