"""Replay the seller's actual outputs without booting PHP or contacting any service."""

import copy
import json
import tempfile
import unittest
from collections import Counter
from itertools import combinations
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_capture as cap

watch = cap.watch


class Capture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = cap.read()
        cls.d = cls.doc["raw"]

    def test_hash_and_full_rebuild(self):
        self.assertEqual(cap.OUT.read_bytes(), cap.main(["--rebuild"]))
        self.assertEqual(cap.OUT.read_bytes(), cap.encode(cap.package(self.d)))
        self.assertEqual(cap.sha(cap.encode(self.d)), self.doc["raw_sha256"])
        self.assertEqual(json.loads(cap.main([])), self.doc["summary"])
        summary = cap.audit(self.doc)
        self.assertEqual(
            (summary["rows"], summary["matched_totals"], summary["denied"]), (32, 26, 6)
        )
        for key in ("raw_sha256", "summary", "sources"):
            doc = copy.deepcopy(self.doc)
            doc[key] = {}
            with self.assertRaises(ValueError):
                cap.audit(doc)

    def test_two_areas_share_the_same_clock_and_every_revision(self):
        rows = []
        for area in cap.ZONES:
            recorded = self.d["csv"][area]
            self.assertEqual(cap.main(["--csv", area]), recorded.encode())
            scope, h = watch.parse(recorded)
            self.assertEqual(scope, ["PocketLab", "CL-101", area])
            self.assertEqual([x[0] for x in h], list(range(1, 17)))
            for n in (1, 4, 8, 9, 11, 12, 16):
                self.assertEqual(
                    cap.main(["--csv", area, str(n)]).decode(),
                    "\n".join(recorded.splitlines()[: n + 1]) + "\n",
                )
            rows.append(h)
        a, b = rows
        for left, right in zip(a, b, strict=True):
            self.assertEqual(left[:3] + left[4:], right[:3] + right[4:])
        self.assertEqual(
            [x[0] for x, y in zip(a, b, strict=True) if x[3] != y[3]], [3, 6, 10, 15]
        )
        with self.assertRaises(ValueError):
            cap.main(["--csv", "04524", "17"])
        with self.assertRaises(SystemExit):
            cap.main(["--csv", "4524"])

    def test_six_independent_budgets_per_area_with_actual_guest_amounts(self):
        accepted = []
        for j, zone in enumerate(cap.ZONES):
            text = self.d["csv"][zone]
            lines = text.splitlines()
            scope, rows = watch.parse(text)
            for first, last in ((1, 4), (4, 8), (8, 9), (9, 11), (11, 14), (14, 16)):
                with (
                    self.subTest(zone=zone, first=first, last=last),
                    tempfile.TemporaryDirectory() as tmp,
                ):
                    db = Path(tmp).resolve() / "local"
                    t = rows[first - 1][1] + 1
                    with patch.object(watch, "now", return_value=t):
                        watch.start(
                            db, "\n".join([lines[0], lines[first]]), 100000, True
                        )
                    event = self.d["frames"][last - 1]
                    current = event["guests"][j]
                    past = [
                        f["guests"][j]["cart"]
                        for f in self.d["frames"][first - 1 : last - 1]
                    ]
                    crossed = any(c[0] == 201 and c[-1] > 100000 for c in past)
                    self.assertEqual(current["cart"][0], 201)
                    self.assertLessEqual(current["cart"][-1], 100000)
                    with patch.object(watch, "now", return_value=event["finish"]):
                        r = watch.sync(db, "\n".join(lines[: last + 1]))
                    self.assertEqual(r["status"], "ask" if crossed else "skip")
                    if not crossed:
                        continue
                    accepted.append((zone, last))
                    _, u, f, total = current["cart"]
                    with patch.object(watch, "now", return_value=current["finish"]):
                        q = watch.confirm(
                            db,
                            {
                                "scope": scope,
                                "ticket": r["ticket"],
                                "revision": last,
                                "unit": u,
                                "fee": f,
                                "available": True,
                                "until": rows[last - 1][-1],
                                "checked": current["finish"],
                            },
                        )
                        self.assertEqual(q["total"], total)
                        self.assertEqual(watch.take(db), q)
                        self.assertEqual(watch.take(db), watch.EMPTY)
        self.assertEqual(
            accepted, [("63122", 4), ("63122", 11), ("63122", 14), ("04524", 14)]
        )

    def test_all_observed_intervals_after_the_trial(self):
        # Endpoints are always checked carts within budget. Only evidence strictly
        # between the endpoints differs. These pairs share the same store readings.
        full = Counter()
        saved = Counter()
        public = Counter()
        for j, zone in enumerate(cap.ZONES):
            _, rows = watch.parse(self.d["csv"][zone])
            guests = [f["guests"][j] for f in self.d["frames"]]
            carts = [g["cart"] for g in guests]
            indices = [
                i for i, c in enumerate(carts) if c[0] == 201 and c[-1] <= 100000
            ]
            self.assertEqual(len(indices), (10, 12)[j])

            def evaluate(part, at):
                context = {
                    "active": True,
                    "anchor": part[0][0],
                    "budget": 100000,
                    "ready": None,
                    "pending": None,
                    "rows": part[:1],
                }
                return watch.consider(context, part, at)["status"]

            for a, b in combinations(indices, 2):
                hit = any(c[0] == 201 and c[-1] > 100000 for c in carts[a + 1 : b])
                part = rows[a : b + 1]
                subset = [
                    r
                    for i, r in enumerate(part, a)
                    if i in (a, b)
                    or "woocommerce_update_product" in self.d["records"][i]["events"]
                ]
                listed = [
                    [*r[:4], all(guests[i]["public"][1:]), r[5]]
                    for i, r in enumerate(part, a)
                ]
                now = guests[b]["finish"]
                full[hit, evaluate(part, now)] += 1
                saved[hit, evaluate(subset, now)] += 1
                public[hit, evaluate(listed, now)] += 1
        self.assertEqual(full, {(True, "ask"): 64, (False, "skip"): 47})
        self.assertEqual(
            saved,
            {
                (True, "ask"): 48,
                (False, "skip"): 16,
                (True, "incomplete"): 16,
                (False, "incomplete"): 31,
            },
        )
        self.assertEqual(
            public, {(True, "ask"): 64, (False, "ask"): 22, (False, "skip"): 25}
        )

    def test_product_saves_alone_and_release_recheck(self):
        rows = self.d["records"]
        self.assertEqual(
            [
                i
                for i, r in enumerate(rows, 1)
                if "woocommerce_update_product" in r["events"]
            ],
            [1, 2, 9, 12, 13, 14],
        )
        self.assertEqual(rows[2]["events"], {"updated_option": 1})
        self.assertEqual(rows[3]["events"], {"updated_option": 1})
        self.assertEqual(
            rows[4]["events"],
            {
                "woocommerce_order_hold_stock_minutes": 1,
                "woocommerce_order_note_added": 1,
            },
        )
        self.assertEqual(rows[7]["events"], {"recheck": 1})
        self.assertEqual([r["available"] for r in rows[3:8]], [1, 0, 0, 0, 1])
        for zone in cap.ZONES:
            _, parsed = watch.parse(self.d["csv"][zone])
            held = parsed[3:8]
            self.assertEqual(cap.decision(held), "skip")
            for r in held:
                r[4] = True
            self.assertEqual(cap.decision(held), "ask")

    def test_cart_during_split_edit_was_high(self):
        for d in (self.d, self.d["baseline"]):
            f = d["frames"][8]
            self.assertLessEqual(f["steps"][0]["at"], f["interim"]["begin"])
            self.assertLessEqual(f["interim"]["finish"], f["steps"][-1]["at"])
            self.assertEqual(f["interim"]["cart"], [201, 99000, 4000, 103000])
            self.assertEqual(f["guests"][0]["cart"], [201, 99000, 1000, 100000])
        self.assertEqual(self.d["frames"][8]["interim_export"], {"status": "hold"})
        self.assertNotIn(103000, [r["unit"] + r["fees"][0] for r in self.d["records"]])
        self.assertEqual(
            self.d["records"][8]["events"],
            {"woocommerce_update_product": 1, "updated_option": 2},
        )

    def test_cannot_repair_an_unseen_excursion(self):
        d = self.d
        observed = [m["guest"]["cart"][-1] for m in d["misses"]]
        self.assertEqual(observed, [100001, 99000])
        records = d["records"] + [d["burst"]["record"], d["refresh"]["record"]]
        _, rows = watch.parse(cap.history(records)["63122"])
        self.assertEqual([r[0] for r in rows[-3:]], [16, 17, 18])
        self.assertEqual(cap.decision(rows[-2:]), "skip")
        self.assertEqual(d["blocked"], {"status": "hold"})
        self.assertEqual(d["invalid"]["again"], {"status": "hold"})

    def test_recorded_cost_scopes(self):
        summary = cap.audit(self.doc)
        self.assertEqual(summary["queries"]["sum"], 224)
        self.assertEqual(summary["microseconds"]["request"]["n"], 15)
        self.assertEqual(summary["microseconds"]["read"]["n"], 16)
        self.assertEqual(summary["microseconds"]["control_request"]["n"], 15)
        self.assertEqual(summary["burst"]["edits"], 24)
        self.assertEqual(summary["burst"]["revisions"], 1)
        self.assertEqual(self.d["burst"]["record"]["events"], {"updated_option": 24})

    def test_corrupt_evidence_rejected_before_hash_check(self):
        for path, value in [
            (("csv", "04524"), self.d["csv"]["63122"]),
            (("records", 4, "recheck"), False),
            (("records", 7, "events"), {"updated_option": 1}),
            (("frames", 5, "guests", 1, "cart"), [201, 96000, 4001, 100001]),
            (("frames", 8, "interim_export"), {"status": "ok"}),
            (("frames", 8, "interim", "cart"), [201, 99000, 1000, 100000]),
            (("frames", 8, "interim", "finish"), self.d["frames"][8]["finish"] + 1),
            (("frames", 9, "steps", 0, "rates"), [False, False]),
            (("frames", 11, "steps", 0, "changed"), []),
            (("frames", 14, "bytes", 0), 100),
            (("baseline", "frames", 4, "guests", 1, "counts"), [1, 1, 0]),
            (("baseline", "frames", 6, "wall_us"), 1),
            (("burst", "record", "events"), {"updated_option": 23}),
            (("misses", 0, "plate"), 18),
            (("misses", 1, "last", "fees", 0), 5001),
            (("blocked", "status"), "ok"),
            (("invalid", "again"), {"status": "ok"}),
            (("end", 1), 1),
        ]:
            with self.subTest(path=path):
                d = copy.deepcopy(self.d)
                current = d
                for key in path[:-1]:
                    current = current[key]
                current[path[-1]] = value
                with self.assertRaises(ValueError):
                    cap.assess(d)


if __name__ == "__main__":
    unittest.main()
