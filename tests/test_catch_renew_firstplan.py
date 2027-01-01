"""One shop's announcement, independent quote checks and paired calibration."""

import json
import random
import unittest
from collections import Counter
from copy import deepcopy

from optional import catch_renew_firstplan as study
from optional import catch_renew_firstplan_floor as floor
from optional import catch_renew_firstplan_history as history
from optional import catch_renew_firstplan_paired as paired
from optional import catch_renew_firstplan_queue as replay
from tools import offerwatch_renew_firstplan as plan
from tools import offerwatch_renew_firstplan_queue as queue

T = 1900000000
BASE = {
    "from": T,
    "freeFrom": 100000,
    "delivery": 5000,
    "coupon": 3000,
    "through": T + 59,
}
DOC = {
    "store": "trial",
    "asof": T,
    "until": T + 120,
    "steps": [BASE, BASE | {"from": T + 90, "freeFrom": 110000}],
}
WATCH = {"price": 100000, "coupon": True, "limit": 100000, "prior": 102000}


class Calendar(unittest.TestCase):
    def test_both_formats(self):
        for kind in ("html", "json"):
            self.assertEqual(plan.read(plan.render(DOC, kind), kind), DOC)

    def test_boundaries(self):
        self.assertEqual(plan.boundaries(DOC), [T, T + 60, T + 90, T + 120])
        for t in (T - 1, T + 120):
            self.assertRaises(ValueError, plan.current, DOC, "trial", t)
        for n in (0, 59, 60, 89, 90, 119):
            r = plan.checks(DOC, "trial", T + n, [WATCH])
            self.assertEqual(r["check"], [0] if 60 <= n < 90 else [])
            self.assertEqual(
                r["later"], [{"check": [0], "at": T + 60}] if n < 60 else []
            )

    def test_bad_shapes(self):
        for bad in (
            {"store": "x."},
            {"asof": True},
            {"until": T + 90},
            {"steps": [BASE, BASE]},
            {"steps": [BASE | {"coupon": 0}]},
            {"steps": [BASE | {"delivery": True}]},
            {"steps": [BASE | {"freeFrom": -1}]},
            {"steps": []},
            {"name": "<unsafe>"},
        ):
            self.assertRaises(ValueError, plan.valid, DOC | bad)
        self.assertRaises(
            ValueError,
            plan.read,
            plan.render(DOC, "html") + "<script>text</script>",
            "html",
        )
        self.assertRaises(
            ValueError,
            plan.read,
            '{"store":"x",' + plan.render(DOC, "json")[1:],
            "json",
        )

    def test_rollback(self):
        new = {
            "store": "trial",
            "asof": T + 1,
            "until": T + 80,
            "steps": [BASE | {"from": T + 1}],
        }
        self.assertEqual(plan.replace(DOC, new, T + 1), new)
        self.assertRaises(ValueError, plan.replace, new, DOC, T + 81)
        self.assertRaises(
            ValueError, plan.replace, DOC, DOC | {"until": T + 121}, T + 1
        )
        self.assertRaises(
            ValueError, plan.replace, DOC, new | {"store": "other"}, T + 1
        )
        self.assertRaises(ValueError, plan.replace, DOC, new, T)

    def test_past_coupon_in_new_step(self):
        doc = DOC | {
            "steps": [
                BASE | {"through": T + 101},
                BASE | {"from": T + 90, "through": T + 95},
            ]
        }
        self.assertEqual(plan.boundaries(doc), [T, T + 90, T + 96, T + 120])

    def test_no_wakes_for_existing_hit(self):
        report = plan.checks(DOC, "trial", T, [WATCH | {"prior": 99999}])
        self.assertFalse(report["check"] or report["later"])

    def test_generated_edges(self):
        rng = random.Random(360)
        for _ in range(50):
            steps = [
                BASE
                | {
                    "from": T + i,
                    "through": T + rng.randrange(120),
                    "freeFrom": rng.choice((97000, 100000, 110000)),
                }
                for i in sorted([0, *rng.sample(range(1, 120), 4)])
            ]
            doc = DOC | {"steps": steps}
            active = False
            edges = []
            for t in range(T, T + 120):
                rule = next(r for r in steps[::-1] if r["from"] <= t)
                price = 100000 - 3000 * (t <= rule["through"])
                fits = price + 5000 * (price < rule["freeFrom"]) <= 100000
                if fits and not active and t > T:
                    edges.append(t)
                active = fits
            self.assertEqual(
                [x["at"] for x in plan.checks(doc, "trial", T, [WATCH])["later"]], edges
            )


class Selection(unittest.TestCase):
    def test_correct_order(self):
        self.assertEqual(queue.demo(), [0, 2])

    def test_done(self):
        reply = {"index": 0, "discount": 3000, "shipping": 5000}
        self.assertEqual(queue.choose(None, "trial", T, [WATCH], []), 0)
        self.assertIsNone(queue.choose(DOC, "trial", T, [WATCH], [reply]))
        self.assertRaises(
            ValueError, queue.choose, DOC, "trial", T, [WATCH], [reply, reply]
        )
        self.assertRaises(
            ValueError,
            queue.choose,
            DOC,
            "trial",
            T,
            [WATCH],
            [reply | {"index": False}],
        )
        self.assertRaises(
            ValueError,
            queue.choose,
            DOC,
            "trial",
            T,
            [WATCH],
            [reply | {"shipping": -1}],
        )

    def test_disabled_coupon(self):
        reply = {"index": 0, "discount": 3000, "shipping": 5000}
        self.assertRaises(
            ValueError,
            queue.choose,
            DOC,
            "trial",
            T,
            [WATCH | {"coupon": False}],
            [reply],
        )

    def test_expired(self):
        self.assertRaises(ValueError, queue.choose, DOC, "trial", T + 120, [WATCH], [])

    def test_quota(self):
        jobs = [WATCH] * 3
        responses = [
            [[100000, 0, 0, 100000, ["error"]], [100000, 0, 0, 100000, []]]
        ] * 3
        r = replay.score("adaptive", DOC, T + 61, jobs, responses, [100000] * 3, 4)
        self.assertEqual((r["calls"], r["correct"]), (4, 1))


class Evidence(unittest.TestCase):
    def test_real_shop(self):
        report = study.check()
        self.assertEqual(report["total"]["probe"]["shown"], 30)
        self.assertEqual(report["asPlanned"]["json"]["shown"], 18)

    def test_tampered_screens(self):
        source = json.loads(study.RAW.read_bytes())["stores"][0]["trials"][0]
        for field, value in (
            ("shown", source["end"] * 1000),
            ("text", "wrong"),
            ("reused", True),
        ):
            row = deepcopy(source)
            row["runs"]["html"]["screen"][0][field] = value
            self.assertRaises(ValueError, study.validate, row, False, True)

    def test_posthoc(self):
        r = replay.check()
        self.assertEqual(r["previous"]["lag"]["only"]["correct"], 2)
        self.assertEqual(r["current"]["all"]["adaptive"]["correct"], 28)

    def test_inconsistent_basket(self):
        c = Counter()
        rows = [(0, 1, 1000, 0, 0), (1, 2, 1200, 50, 50), (2, 3, 1500, 60, 60)]
        history.measure(rows, c)
        self.assertEqual((c["inverted"], c["multiple"], c["incompatible"]), (1, 1, 1))

    def test_fair_targets(self):
        rows = [(0, 1, 1000, 0, 0), (1, 2, 1100, 100, 100), (2, 3, 900, 100, 100)]
        r = paired.measure({"group": rows}, {})
        self.assertEqual(
            (r["others"], r["store1Outside"], r["same1Outside"]), (1, 1, 0)
        )
        r = floor.measure({"group": rows}, {})["5"]
        self.assertEqual((r["all"], r["possible"], r["hits"]), (3, 2, 0))

    def test_two_archives(self):
        for module in (paired, history, floor):
            self.assertEqual(set(module.check()["panels"]), {"1", "2"})
