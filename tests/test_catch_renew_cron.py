"""Compare actual scheduled actions, product metadata, guest carts and exported evidence."""

import copy
import unittest

from optional import catch_renew_cron as lab


class ScheduledOffer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.first = lab.read(lab.OUT, lab.PIN)
        cls.next = lab.read(lab.PROBE, lab.NEW)
        cls.summary = lab.verified()

    def test_two_arms_and_six_extra_controls(self):
        self.assertEqual(len(self.first["cases"]), 7)
        self.assertEqual(len(self.next["cases"]), 13)
        self.assertEqual(
            lab.totals(self.summary["original"]),
            {
                "ok": 15,
                "hold": 17,
                "regular": 6,
                "regular_export": 1,
                "stopped": 4,
                "asks": 1,
                "rows": 18,
            },
        )
        self.assertEqual(
            lab.totals(self.summary["probe"]),
            {
                "ok": 27,
                "hold": 5,
                "regular": 6,
                "regular_export": 6,
                "stopped": 0,
                "asks": 6,
                "rows": 30,
            },
        )
        self.assertEqual(
            self.summary["controls"],
            {
                "original": {
                    "future": ["hold"] * 3,
                    "formula": "hold",
                    "unseen": "skip",
                },
                "probe": {
                    "future": ["ok", "hold", "ok"],
                    "formula": "hold",
                    "unseen": "skip",
                },
            },
        )

    def test_own_cart_price_oracle(self):
        for probe in (False, True):
            group = (
                [v["record"] for v in self.next["cases"][:7]]
                if probe
                else self.first["cases"]
            )
            costs = 0
            for d in group:
                for stage in d["steps"]:
                    frame = stage["data"]
                    if "guest" not in frame:
                        continue
                    guest = frame["guest"]
                    status, unit, fee, total = guest["cart"]
                    self.assertEqual(
                        [status, unit, fee, total],
                        [201, guest["public"][0], 4000, unit + fee],
                    )
                    self.assertEqual(unit, frame["view"])
                    posted = frame["public"]
                    if posted["status"] == "hold":
                        self.assertEqual(set(posted), {"status"})
                    else:
                        body = posted["csv"]["63122"]
                        final = body.splitlines()[-1].split(",")
                        self.assertEqual(sum(map(int, final[5:7])), total)
                        self.assertGreater(int(final[-1]), guest["finish"])
                        costs += len(body.encode())
            self.assertEqual(costs, 7778 if probe else 3733)

    def test_action_completion_is_not_publication(self):
        for probe in (False, True):
            d = self.next["cases"][0]["record"] if probe else self.first["cases"][0]
            steps = {s["tag"]: s for s in d["steps"]}
            before = steps["later"]["data"]
            after = steps["processed"]["data"]
            self.assertEqual(before["guest"]["cart"], after["guest"]["cart"])
            self.assertEqual((before["meta"], after["meta"]), (96000, 120000))
            self.assertEqual(before["sale"], after["sale"])
            self.assertEqual(steps["run"]["data"]["job"], "complete")
            self.assertEqual(steps["run"]["flags"]["stop"], not probe)
            self.assertEqual(
                steps["again"]["data"]["public"]["status"], "ok" if probe else "hold"
            )

    def test_same_second_stored_amount_is_not_the_checkout_price(self):
        for case in (self.first["cases"][2], self.next["cases"][2]["record"]):
            frames = {s["tag"]: s["data"] for s in case["steps"]}
            same = frames["boundary"]
            self.assertEqual(same["meta"], 120000)
            self.assertEqual(same["guest"]["cart"][-1], 100000)
            self.assertEqual(same["public"], {"status": "hold"})
            self.assertEqual(frames["later"]["guest"]["cart"][-1], 124000)

    def test_real_return_vs_extension(self):
        for name in ("original", "probe"):
            rows = self.summary[name]
            renewal = {d["case"]: d["reentry"] for d in rows}
            self.assertEqual(renewal["extend"], "skip")
            self.assertEqual(renewal["cancel"], "ask")
            self.assertEqual(renewal["return"], "ask" if name == "probe" else "skip")
            self.assertEqual(self.summary["controls"][name]["unseen"], "skip")
        for item in self.next["cases"]:
            d = item["record"]
            if d["case"] == "unseen":
                self.assertEqual(d["check"]["cart"][-1], 124000)
                self.assertEqual(
                    [r["unit"] for r in d["after"]["flags"]["history"]],
                    [120000, 96000, 96000],
                )

    def test_ambiguous_metadata_or_wrong_time_not_accepted(self):
        for key in (
            "end",
            "guest",
            "stored",
            "expiry",
            "pending",
            "job",
            "winner",
            "forged",
            "start",
            "duration",
            "seen",
            "hook",
            "trigger",
        ):
            d = copy.deepcopy(self.next["cases"][0]["record"])
            steps = {s["tag"]: s for s in d["steps"]}
            change = steps["later"]
            if key == "end":
                d["end"][0] = 1
            if key == "guest":
                change["data"]["guest"]["cart"][3] -= 1
            if key == "stored":
                change["data"]["meta"] = 120000
            if key == "expiry":
                change["data"]["deadline"] += 1
            if key == "pending":
                change["flags"]["pending"] = True
            if key == "job":
                steps["run"]["data"]["job"] = "pending"
            if key == "winner":
                steps["run"]["data"]["before"][0][0] += 1
            if key == "forged":
                change["data"]["public"]["csv"]["63122"] += "\n"
            if key == "start":
                change["begin"] = d["due"] + 999
            if key == "duration":
                steps["boundary"]["end"] = d["due"] + 1000
            if key == "seen":
                d["check"]["begin"] = change["begin"]
            if key == "hook":
                steps["run"]["data"]["fired"] = 0
            if key == "trigger":
                change["flags"]["history"][-1]["basis"] = "future"
            with self.subTest(key=key), self.assertRaises(ValueError):
                lab.check(d, True)

    def test_damaged_control_and_no_implicit_recovery(self):
        for key in ("price", "suppress", "formula", "missing", "clock", "fraud"):
            controls = {
                v["record"]["case"]: copy.deepcopy(v["record"])
                for v in self.next["cases"]
                if v["probe"]
            }
            d = controls["future"]
            if key == "price":
                d["before"]["data"]["guest"]["public"][0] -= 1
            if key == "suppress":
                d["boundary"]["data"]["public"] = d["before"]["data"]["public"]
            if key == "formula":
                d = controls["formula"]
                d["after"]["flags"]["stop"] = False
            if key == "missing":
                d = controls["unseen"]
                d["check"]["cart"][3] = 100000
            if key == "clock":
                d["schedule"]["start"] += 1000
            if key == "fraud":
                d["after"]["flags"]["history"][-1]["from"] = 0
            with self.subTest(key=key), self.assertRaises(ValueError):
                lab.extra(d, True)

    def test_identity_and_provenance(self):
        for key in ("arm", "source", "case"):
            duplicate = copy.deepcopy(self.next)
            if key == "arm":
                duplicate["cases"][0]["probe"] = False
            if key == "source":
                duplicate["inputs"].clear()
            if key == "case":
                duplicate["cases"][0]["record"]["case"] = "same"
            with self.subTest(key=key), self.assertRaises(ValueError):
                lab.audit(self.first, duplicate)
