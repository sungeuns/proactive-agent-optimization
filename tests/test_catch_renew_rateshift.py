import json
import unittest
from copy import deepcopy
from dataclasses import replace

from optional import catch_renew_rateshift as audit
from optional import catch_renew_rateshift_start as follow
from tools import offerwatch_renew_rateshift as f
from tools import offerwatch_renew_rateshift_pilot as app


class Transfer(unittest.TestCase):
    def setUp(self):
        self.before = f.Sheet(
            "x", "01234", 1, 4000, 100000, (("A", 96000), ("B", 99999))
        )
        self.after = replace(
            self.before, revision=3, free=95000, prices=(("A", 96000), ("B", 97000))
        )
        self.msg = f.packet(self.before, self.after, 200)
        self.raw = f.publish(self.msg, "json")

    def test_partial(self):
        self.assertEqual(self.msg["rows"], {"B": 97000})
        for fmt in ("html", "json"):
            data = f.publish(self.msg, fmt)
            self.assertEqual(f.accept(self.before, data, fmt, 199), (self.after, 200))
            self.assertTrue(f.eligible(self.before, self.after, "A", 96000))
            for raw in (data + b"x", data[:-1], data.replace(b"97000", b"97001")):
                with self.assertRaises(ValueError):
                    f.accept(self.before, raw, fmt, 123)

    def test_full_after_missing_revision(self):
        skipped = replace(self.before, revision=2)
        with self.assertRaises(f.Refresh):
            f.accept(skipped, self.raw, "json", 120)
        full = f.packet(self.before, self.after, 200, full=True)
        self.assertEqual(
            f.accept(skipped, f.canonical(full), "json", 120)[0], self.after
        )
        full["rows"].pop("A")
        with self.assertRaises(ValueError):
            f.accept(skipped, f.canonical(full), "json", 120)

    def test_ambiguous(self):
        for raw in [
            b'{"rows":{},' + self.raw[1:],
            self.raw.replace(b"01234", b"1234"),
            self.raw.replace(b"guest", b"prime"),
        ]:
            with self.assertRaises(ValueError):
                f.accept(self.before, raw, "json", 0)

    def test_rules(self):
        for mutation in (
            {"fee": True},
            {"free": -1},
            {"prices": (("A", 1), ("A", 2))},
            {"area": ">"},
            {"store": "a b"},
            {"revision": 1.0},
        ):
            with self.assertRaises(ValueError):
                replace(self.before, **mutation)
        with self.assertRaises(ValueError):
            f.packet(self.before, replace(self.after, prices=(("C", 50),)), 200)

    def test_replay(self):
        for state, now in (
            (self.before, 200),
            (self.before, -1),
            (self.after, 100),
            (replace(self.before, store="b"), 1),
        ):
            with self.assertRaises(ValueError):
                f.accept(state, self.raw, "json", now)

    def test_confirm(self):
        bill = {"status": 201, "shipping": 0, "fee": 0, "unit": 96000, "total": 96000}
        for cap in (95999, 96000, 99999, 100000):
            for at in (1, 199, 200):
                for allowed in (True, False, 1):
                    for seen in (True, False, 0):
                        actual = f.confirm(
                            self.before,
                            self.after,
                            "A",
                            cap,
                            bill,
                            at,
                            200,
                            consent=allowed,
                            seen=seen,
                        )
                        self.assertIs(
                            actual,
                            96000 <= cap < 100000
                            and at < 200
                            and allowed is True
                            and seen is False,
                        )
        with self.assertRaises(ValueError):
            f.confirm(
                self.before,
                self.after,
                "A",
                97000,
                bill | {"fee": 1},
                100,
                200,
                consent=True,
                seen=False,
            )


class Pilot(unittest.TestCase):
    def setUp(self):
        self.raw, self.w, self.b = [
            (app.DEFAULT / (x + ".csv")).read_bytes()
            for x in ("shop", "watch", "carts")
        ]
        self.t = app.STAMP
        self.m = app.publish(
            self.raw, "demo", "63122", 5, self.t, self.t + 60000, 4000, 100000, 95000
        )

    def test_separation(self):
        self.assertEqual(sorted(json.loads(self.m)["rows"]), list("ABCDEHI"))
        self.assertNotIn(b"cap", self.m)
        self.assertEqual(
            app.example()["review"], [["B", 96000], ["C", 95000], ["D", 97000]]
        )
        self.assertEqual(app.inspect(self.m, self.w, self.t)["check"], list("BCDE"))
        with self.assertRaises(ValueError):
            app.publish(self.w, "demo", "63122", 5, 10, 20, 4000, 100000, 95000)

    def test_consent_and_repeat(self):
        watches = self.w.replace(b"B,98000,1,0", b"B,98000,1,5").replace(
            b"C,98000,1,0", b"C,98000,0,0"
        )
        self.assertEqual(
            app.inspect(self.m, watches, self.t + 100, self.b)["review"], [["D", 97000]]
        )

    def test_stale(self):
        for now in (self.t, self.t + 30100):
            d = app.inspect(self.m, self.w, now, self.b)
            self.assertEqual(len(d["hold"]), 4)
            self.assertEqual(d["review"], [])
        for now in (self.t - 1, self.t + 60000):
            with self.assertRaises(ValueError):
                app.inspect(self.m, self.w, now)

    def test_region_and_edition(self):
        for data in (
            self.b.replace(b"63122", b"04524"),
            self.b.replace(b"KRW", b"USD"),
            self.b.replace(b",5,B,", b",4,B,"),
            self.b.replace(b",1,KRW", b",2,KRW"),
        ):
            with self.assertRaises(ValueError):
                app.inspect(self.m, self.w, self.t + 55, data)

    def test_dangerous_rows(self):
        for extra in (b"A,100\n", b"B,1.5\n", b"=J,1\n", b"a,0\n", b"Q,9,0\n"):
            with self.assertRaises(ValueError):
                app.publish(
                    self.raw + extra, "demo", "63122", 5, 1, 2, 4000, 100000, 95000
                )
        for notice in (
            self.m + b" ",
            self.m.replace(b"96000", b"94000"),
            self.m.replace(b"guest", b"auth"),
        ):
            with self.assertRaises(ValueError):
                app.inspect(notice, self.w, self.t)

    def test_no_recently_added_false_positive(self):
        eligible = app.inspect(self.m, self.w.replace(b"98000", b"101000"), self.t)[
            "check"
        ]
        self.assertNotIn("B", eligible)
        self.assertIn("A", eligible)

    def test_oracle(self):
        for floor in (1, 94000, 94999, 95000, 95999, 97000, 99999):
            msg = app.publish(self.raw, "demo", "63122", 5, 1, 2, 4000, 100000, floor)
            for cap in range(93000, 104000, 113):
                want = [
                    k
                    for k, d in app.table(self.raw, app.SHOP).items()
                    if (floor <= (x := int(d["unit"])) < 100000 and x <= cap < x + 4000)
                ]
                self.assertEqual(
                    app.inspect(msg, self.w.replace(b"98000", str(cap).encode()), 1)[
                        "check"
                    ],
                    want,
                )


class Evidence(unittest.TestCase):
    def test_all(self):
        d = audit.payload()
        self.assertEqual(d, json.loads(audit.OUT.read_bytes()))
        self.assertEqual((len(d["runs"]), d["controls"]), (52, 960))
        self.assertEqual(sum(d["rotatedWake"]["perOffset"]), 1120)
        self.assertEqual(d["rotatedWake"]["perOffset"][0], 0)

    def test_evidence_mutations(self):
        original = audit.read("first")
        for kind in ("wrong", "early", "selection", "lost"):
            d = deepcopy(original)
            row = d["trials"][4]
            if kind == "wrong":
                d["paid"]["RS-003"]["bill"]["total"] -= 1
            elif kind == "early":
                row["work"][0][1] = 0
            elif kind == "selection":
                row["admits"][0][1] = not row["admits"][0][1]
            else:
                row["frames"].pop()
            with self.assertRaises((ValueError, AssertionError)):
                audit.audit(d, 0)

    def test_screen(self):
        row = next(x for x in audit.read("first")["trials"] if x["issued"])
        at = row["work"][-1][2]
        self.assertEqual(audit.screen(row, at, True), "shown")
        self.assertEqual(audit.screen(row, at, False), "wrong")
        row["frames"][3][1] = "unknown"
        self.assertEqual(audit.screen(row, at, True), "unknown")

    def test_follow(self):
        d = follow.payload()
        self.assertEqual(d, json.loads(follow.OUT.read_bytes()))
        self.assertEqual(d["stats"]["early"]["overlap"], 12)
        self.assertEqual(d["stats"]["wait"]["overlap"], 0)
        self.assertTrue(all(x["early"] >= x["wait"] for x in d["modeled"]))
