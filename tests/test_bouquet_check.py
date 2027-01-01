"""Regrade the archived Woo/Dunst experiment offline and challenge its evidence."""

import json
import unittest
from copy import deepcopy

from optional import bouquet_check as check
from optional.woo.screen import decode, encode


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = check.lab.REPORT.read_bytes()
        cls.data = json.loads(raw)
        if raw != check.lab.c.compact(cls.data) + b"\n":
            raise ValueError("Noncanonical evidence")
        cls.report = check.verify(cls.data)

    def case(self, name="mixed"):
        return deepcopy(self.data["cases"][name])

    def score(self, row, case="mixed", method="api"):
        old, state, truth, _ = check.changes(row, case)
        ids = check.lab.KEYS[::-1] if case == "reverse" else check.lab.KEYS
        return check.assess(
            row, method, ids, old, state, truth, self.report[case]["goal"]
        )

    def tamper(self, edit, case="mixed", method="api"):
        row = self.case(case)
        lane = row["lanes"][method]
        edit(lane, lane["tick"]["result"])
        with self.assertRaises(ValueError):
            self.score(row, case, method)

    def test_exact_priority_separate_from_any_timely_result(self):
        self.assertEqual(
            {k: r["goal"] for k, r in self.report.items()},
            {
                "mixed": 12,
                "old": 11,
                "short": 11,
                "simple": 12,
                "return": 10,
                "date": 11,
                "reverse": 12,
                "fee": 11,
                "cap": None,
                "steady": None,
                "empty": None,
            },
        )
        methods = self.report["return"]["methods"]
        self.assertEqual(methods["remember"]["selected"], 11)
        self.assertFalse(methods["remember"]["best"])
        self.assertEqual(methods["api"]["selected"], 10)
        self.assertEqual(self.report["date"]["methods"]["api"]["selected"], 11)
        for key in ("cap", "steady", "empty"):
            self.assertTrue(
                all(v["selected"] is None for v in self.report[key]["methods"].values())
            )

    def test_count_carts_public_gets_private_requests_and_bytes_independently(self):
        summary = check.summary(self.report)
        expected = {
            "api": (8, 31),
            "tag": (8, 31),
            "fresh": (8, 31),
            "remember": (8, 31),
            "html": (9, 35),
            "native": (9, 35),
            "end": (9, 35),
            "second": (9, 35),
            "sweep": (17, 67),
        }
        self.assertEqual(set(summary), set(expected))
        for method, (carts, requests) in expected.items():
            s = summary[method]
            self.assertEqual(
                (s["carts"], s["private"], s["public"]),
                (carts, requests, 22 if method == "remember" else 11),
            )
            self.assertLessEqual(s["gap"], 100)
            self.assertLessEqual(s["best"], s["confirmed"])
            lanes = [r["lanes"][method] for r in self.data["cases"].values()]
            counted = sum(
                req[3]
                for l in lanes
                for phase in ("begin", "tick")
                for req in l[phase]["result"].get("traffic", [])
            )
            self.assertEqual(s["bytes"], counted)
            self.assertEqual(
                s["unknown"],
                sum(
                    label == "unknown"
                    for l in lanes
                    for _, label in decode(l["frames"])
                ),
            )
        for record in self.report.values():
            self.assertEqual(len({v["body"] for v in record["methods"].values()}), 1)

    def test_case_rotation_kit_and_calibration(self):
        for alter in (
            lambda d: d.update(kit="0" * 64),
            lambda d: d["cases"].pop("empty"),
            lambda d: d.update(cases=dict(reversed(d["cases"].items()))),
            lambda d: d["cases"]["old"].update(lanes=d["cases"]["mixed"]["lanes"]),
            lambda d: d["calibration"][0].update(wrong=d["calibration"][0]["A"]),
            lambda d: d["calibration"][0].update(blank="ff"),
        ):
            data = deepcopy(self.data)
            alter(data)
            with self.assertRaises(ValueError):
                check.verify(data)

    def test_rejects_aliased_calibration_and_forged_numeric_types(self):
        for alter in (
            lambda l, r: r.update(spent=True),
            lambda l, r: r["traffic"][1].__setitem__(3, True),
            lambda l, r: r["traffic"][1].__setitem__(2, 200.0),
            lambda l, r: l["frames"]["ticks"].__setitem__(
                42, l["frames"]["ticks"][42] + 0.5
            ),
            lambda l, r: l["begin"]["result"].update(
                created=l["begin"]["result"]["created"] + 0.5
            ),
            lambda l, r: r.update(at=r["at"] + 0.5),
            lambda l, r: l.update(display=1),
            lambda l, r: r["rows"][0].update(sale=1),
        ):
            data = deepcopy(self.data)
            lane = data["cases"]["mixed"]["lanes"]["api"]
            alter(lane, lane["tick"]["result"])
            with self.assertRaises(ValueError):
                check.verify(data)
        data = deepcopy(self.data)
        calibration = data["calibration"][0]
        calibration["A"] = calibration["B"].upper()
        with self.assertRaises(ValueError):
            check.verify(data)

    def test_transition_dates_and_seller_carts(self):
        for case, edit in [
            ("return", lambda row: row.pop("clear")),
            (
                "date",
                lambda row: row["edit"]["result"][0].update(
                    transition=row["edit"]["result"][1]["transition"]
                ),
            ),
            ("mixed", lambda row: row["prior"]["result"][0].update(unit=97501)),
            ("mixed", lambda row: row["edit"]["result"].reverse()),
            ("mixed", lambda row: row["edit"].update(before=row["epoch"] + 2999)),
            ("fee", lambda row: row["truth"][0]["result"].update(fee=0, total=100000)),
            ("short", lambda row: row["last"][0]["result"].update(unit=97500)),
            ("simple", lambda row: row["after"][2]["result"].update(total=100000)),
        ]:
            row = self.case(case)
            edit(row)
            with self.assertRaises(ValueError):
                check.changes(row, case)

    def test_public_evidence_cannot_change_order_offer_or_reuse_stale_read(self):
        self.tamper(lambda l, r: r["rows"].reverse(), case="reverse")
        self.tamper(lambda l, r: r["rows"][1].update(item=10))
        self.tamper(
            lambda l, r: r["rows"][2]["offer"].update(
                read=r["traffic"][0][0] // 1000 - 1
            )
        )
        self.tamper(lambda l, r: r["rows"][2].update(offer=r["rows"][0]["offer"]))
        self.tamper(lambda l, r: r["rows"][0].update(sale=1))
        self.tamper(
            lambda l, r: l["begin"]["result"]["initial"].reverse(), method="remember"
        )
        self.tamper(
            lambda l, r: l["begin"]["result"]["traffic"].clear(), method="remember"
        )
        self.tamper(
            lambda l, r: r["rows"][1]["offer"].update(regular_at=1), method="end"
        )

    def test_fee_second_cart_is_not_a_free_substitution(self):
        methods = self.report["fee"]["methods"]
        self.assertEqual(
            (methods["api"]["state"], methods["api"]["private"]), ("above", 3)
        )
        self.assertEqual(
            (methods["second"]["attempted"], methods["second"]["private"]),
            ([10, 11], 7),
        )
        self.tamper(lambda l, r: r.update(spent=1), "fee", "second")
        self.tamper(lambda l, r: r["attempts"].reverse(), "fee", "second")
        self.tamper(
            lambda l, r: r["attempts"][1].update(at=r["attempts"][0]["checked"] - 1),
            "fee",
            "second",
        )
        self.tamper(
            lambda l, r: r["attempts"][0]["values"].__setitem__(2, 0), "fee", "api"
        )
        self.tamper(
            lambda l, r: r["attempts"][0]["proof"].update(
                instance=r["rows"][1]["offer"]["instance"]
            ),
            "fee",
            "api",
        )

    def test_cost_and_request_chronology(self):
        for edit in (
            lambda l, r: r["traffic"].pop(),
            lambda l, r: r["traffic"].append(r["traffic"][-1]),
            lambda l, r: r["traffic"][1].__setitem__(0, r["traffic"][0][0] - 1),
            lambda l, r: r["traffic"][3].__setitem__(2, 200),
            lambda l, r: r["traffic"][4].__setitem__(3, 0),
            lambda l, r: r["attempts"][0]["proof"].update(
                read=r["traffic"][-1][1] // 1000 + 1
            ),
            lambda l, r: r.update(at=l["tick"]["before"] - 1),
            lambda l, r: l["tick"].update(completed=r["attempts"][0]["checked"] - 1),
        ):
            self.tamper(edit)
        data = deepcopy(self.data)
        data["cases"]["mixed"]["lanes"]["api"]["tick"]["result"]["traffic"][0][3] += 1
        with self.assertRaises(ValueError):
            check.verify(data)

    def test_no_forged_alert_or_second_visible_item(self):
        for change in (
            {"total": 100001},
            {"number": True},
            {"sku": "LEAD-A"},
            {"show_by": 1},
            {"expires": 1},
            {"hide_by": 1},
        ):
            self.tamper(lambda l, r, change=change: r["alerts"][0].update(change))
        self.tamper(lambda l, r: r["alerts"].append(r["alerts"][0]))
        self.tamper(lambda l, r: l.update(display=False))
        self.tamper(lambda l, r: l.update(sent=l["tick"]["completed"] - 1))
        self.tamper(lambda l, r: l.update(closed=r["alerts"][0]["expires"] + 1))
        self.tamper(lambda l, r: l.update(sent=l["tick"]["completed"]), "empty")

    def test_frame_integrity_identity_gaps_and_interruption(self):
        for label in ("wrong", "B", "blank"):

            def change(lane, _, label=label):
                frames = decode(lane["frames"])
                i = next(i for i, (_, value) in enumerate(frames) if value == "C")
                frames[i + 1][1] = label
                lane["frames"] = encode(frames)

            self.tamper(change)
        self.tamper(
            lambda l, r: l["frames"]["ticks"].__setitem__(
                1, l["frames"]["ticks"][0] + 101
            )
        )
        self.tamper(
            lambda l, r: l["frames"]["ticks"].__setitem__(1, l["frames"]["ticks"][0])
        )
        self.tamper(lambda l, r: l["frames"]["states"].append([0, "blank"]))

    def test_even_consistent_cross_case_transition_reuse_is_rejected(self):
        data = deepcopy(self.data)
        duplicate = data["cases"]["mixed"]["prior"]["result"][0]["transition"]["id"]
        row = data["cases"]["old"]
        unique = row["prior"]["result"][0]["transition"]["id"]
        # Replace all copies, including the proof, to exercise the global check.
        data["cases"]["old"] = json.loads(json.dumps(row).replace(unique, duplicate))
        with self.assertRaises(ValueError):
            check.verify(data)

    def test_record_must_cover_both_ends_and_clear_before_expiration(self):
        for fault in ("start", "end", "expiry"):
            row = self.case()
            lane = row["lanes"]["api"]
            samples = decode(lane["frames"])
            epoch = row["epoch"]
            expiry = lane["tick"]["result"]["alerts"][0]["expires"] - epoch
            if fault == "start":
                samples = [p for p in samples if p[0] >= 0]
            elif fault == "end":
                samples = [p for p in samples if epoch + p[0] <= row["finish"]]
            else:
                head = next(t for t, v in samples if v == "C")
                samples = [
                    [t, "C" if head <= t <= expiry else "blank"] for t, v in samples
                ]
            lane["frames"] = encode(samples)
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                self.score(row)

    def test_exact_three_seconds_and_last_permitted_first_frame(self):
        # Artificial trace on the saved alert to test scoring boundaries only.
        for late, duration, unknown, success in [
            (0, 3000, False, True),
            (1, 3000, False, False),
            (0, 2999, False, False),
            (0, 3000, True, False),
        ]:
            row = self.case()
            lane = row["lanes"]["api"]
            alert = lane["tick"]["result"]["alerts"][0]
            start = alert["show_by"] + late - row["epoch"]
            end = start + duration
            ticks = sorted(
                {*range(-150, row["finish"] - row["epoch"] + 200, 50), start, end}
            )
            frames = [[t, "C" if start <= t <= end else "blank"] for t in ticks]
            if unknown:
                frames[1][1] = "unknown"
            lane["frames"] = encode(frames)
            result = self.score(row)
            self.assertEqual(
                (result["duration"], result["unknown"]), (duration, int(unknown))
            )
            self.assertEqual((result["confirmed"], result["best"]), (success, success))


if __name__ == "__main__":
    unittest.main()
