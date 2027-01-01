"""Replay selected terms, guest receipts and independent desktop observations."""

import base64
import hashlib
import json
import unittest
import zlib
from copy import deepcopy

from optional import catch_renew_delivery as study
from optional import catch_renew_delivery_review as review
from optional import catch_renew_requote as second
from optional import catch_renew_requote_review as changed

FAIL = (KeyError, ValueError, TypeError, RuntimeError, AssertionError)


class InterruptedAgent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = json.loads(study.OUTPUT.read_bytes())
        cls.report = review.verify(cls.docs)

    def reject(self, field, edit, i=0):
        bad = deepcopy(self.docs[i])
        edit(bad[field])
        with self.assertRaises(FAIL):
            review.verify_one(bad)

    def test_raw_fingerprints(self):
        self.assertEqual(
            hashlib.sha256(study.OUTPUT.read_bytes()).hexdigest(),
            "eaa0d85fd9f59e097c8c98af00d6cb461213d435522540cca4281e45be55c578",
        )
        self.assertEqual(
            hashlib.sha256(study.PLAN.read_bytes()).hexdigest(),
            "bf66d87628cbad3206c253d195780aa7bc5e65dde5dd5293ec016c70c12490aa",
        )

    def test_opposite_ground_truth_same_final_prices(self):
        left, right, shock = self.docs
        sets = [
            {
                b["sku"]
                for stage in ("early_bills", "late_bills")
                for b in row[stage]
                if b["unit"] == 120000
            }
            for row in self.docs
        ]
        self.assertEqual(sets[0], sets[-1])
        self.assertFalse(sets[0] & sets[1])
        self.assertEqual(sets[0] | sets[1], set(study.SKUS))

        def prices(row):
            return [(q["sku"], q["total"]) for q in row["bills"]]

        self.assertEqual(prices(left), prices(right))
        self.assertEqual(prices(left), prices(shock))
        for k in ("html", "date"):
            self.assertEqual(left["selected"][k], right["selected"][k])
        for i, row in enumerate(self.docs):
            self.assertEqual(sets[i], set(row["selected"]["packet"]))
            self.assertEqual(row["selected"]["packet"], row["selected"]["local"])
            self.assertEqual(row["selected"]["packet"], row["selected"]["markup"])
            self.assertTrue(all(b["on_sale"] for b in row["initial_bills"]))

    def test_isolated_screen_outcomes(self):
        for case in ("A", "B"):
            metrics = self.report[case]
            for key, expected in {
                "html": (2, 2, 2),
                "date": (2, 2, 2),
                "probe": (2, 0, 2),
                "markup": (4, 0, 0),
                "packet": (4, 0, 0),
            }.items():
                actual = metrics[key]
                self.assertEqual(
                    (actual["hit"], actual["outside"], actual["missed"]), expected
                )
                self.assertLess(actual["delay"][1], 1000)
                self.assertGreaterEqual(actual["dwell"][0], 3000)
                self.assertLessEqual(actual["selected"], 4)
        self.assertEqual(
            [row["restart"]["check"] for row in self.docs], [[], [], ["WX-101"]]
        )
        self.assertEqual([len(row["receipts"]) for row in self.docs], [4, 4, 3])
        self.assertEqual(self.report["fare"]["packet"]["held"], 1)
        self.assertEqual(self.docs[2]["common"]["WX-101"]["status"], "fare_changed")
        self.assertEqual(self.docs[2]["armed"]["WX-101"]["status"], "hold")

    def test_calendar_price_alignment(self):
        for row in self.docs:
            first, observed, terms = json.loads(row["packet"])
            self.assertEqual(
                (first, observed), (row["first"]["start"], row["first"]["end"])
            )
            by_name = {q["sku"]: q for q in row["bills"]}
            for name, reg, price, *old in terms:
                self.assertEqual(
                    (reg, price), (by_name[name]["regular"], by_name[name]["unit"])
                )
                normal = [
                    phase
                    for phase in ("early", "late")
                    if any(
                        bill["sku"] == name and not bill["on_sale"]
                        for bill in row[phase + "_bills"]
                    )
                ]
                if normal:
                    obs = row[normal[-1]]
                    self.assertEqual(old, [obs["start"], obs["end"], 120000])
                else:
                    self.assertEqual(old, [])

    def test_reject_bad_cart_history_and_origin(self):
        self.reject("entries", lambda rows: rows["WX-101"]["bill"].update(total=99001))
        self.reject("early_bills", lambda rows: rows[0].update(on_sale=True))
        self.reject("log", lambda rows: rows[0].update(age=2))
        self.reject("oracle", lambda rows: rows[0].update(fee=4000), 2)
        self.reject("last", lambda row: row.update(attempts=2))

    def test_reject_missing_evidence_or_duplicate(self):
        self.reject("restart", lambda record: record.update(check=["WX-108"]))
        self.reject("selected", lambda sel: sel["probe"].append("WX-104"))
        self.reject("receipts", lambda x: x.pop("WX-108"))
        self.reject("receipts", lambda x: x["WX-101"].update(total=0))
        self.reject("closed", lambda x: x.pop())

    def test_reject_false_screen_result(self):
        row = deepcopy(self.docs[1])
        frames = json.loads(zlib.decompress(base64.b64decode(row["frames"])))
        frames["WX-102"]["packet"]["sends"].clear()
        row["frames"] = base64.b64encode(
            zlib.compress(json.dumps(frames).encode())
        ).decode()
        with self.assertRaises(FAIL):
            review.verify_one(row)


class Requote(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(second.FILE.read_bytes())
        cls.report = changed.verify(cls.doc)

    def test_second_cart_needed_and_possible(self):
        self.assertEqual(
            hashlib.sha256(second.FILE.read_bytes()).hexdigest(),
            "a9b86e59ce901ea7fec8a3bbca3e516fc7bdb8b495ee10f011bec23eaedeb65a",
        )
        self.assertEqual(
            self.report,
            {
                "before": 99000,
                "after": 95000,
                "first_after_visit_ms": 1965,
                "first_after_retry_ms": 765,
                "dwell_ms": 3486,
                "removed_before_end_ms": 4538,
                "gap_ms": 11,
                "late_carts": 0,
            },
        )
        self.assertEqual(self.doc["frames"]["hold"]["sends"], [])
        self.assertEqual(self.doc["frames"]["quick"]["runs"], 1)

    def test_reject_earlier_amount_and_invented_receipt(self):
        for edit in (
            lambda x: x["frames"]["quick"].update(ms=5000),
            lambda x: x["frames"]["hold"].update(sends=x["frames"]["quick"]["sends"]),
            lambda x: x["retry"]["oracle"].update(total=99000),
            lambda x: x["retry"]["entries"]["WX-101"]["guard"].update(
                status="cancelled"
            ),
            lambda x: x["first"].update(changed=x["t"] + 999),
            lambda x: x["late"].update(bill=x["retry"]["bill"]),
            lambda x: x["completed"].update(confirmed=0),
            lambda x: x["retry"].update(packet=x["first"]["packet"]),
            lambda x: x["images"].update(exact=x["images"]["wrong"]),
            lambda x: x["initial_cart"].update(fee=0),
        ):
            doc = deepcopy(self.doc)
            edit(doc)
            with self.assertRaises(FAIL):
                changed.verify(doc)


class Repeat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from optional import catch_renew_repeat as repeat

        cls.repeat = repeat
        cls.data = json.loads(repeat.FILE.read_bytes())
        cls.confirm = json.loads(repeat.CONFIRM.read_bytes())
        cls.guard = json.loads(repeat.GUARD.read_bytes())
        cls.scores = repeat.verify(cls.data)

    def test_unchanged_raw_records(self):
        for path, digest in (
            (
                self.repeat.FILE,
                "f30d16bc6cef7011a7994c8e73cb55210837bc89f74681fb573d5674ab09e735",
            ),
            (
                self.repeat.CONFIRM,
                "d6600cfbb992cefb3d512dacc2489abd80d5a7502f882abb8f4e3c5a5164be1b",
            ),
            (
                self.repeat.GUARD,
                "fd50cca3b0b7d6b26b87fd347a372452fa3945a1e46fb583c12f6c3f86373d7b",
            ),
        ):
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)

    def test_unknown_probe_stays_unconfirmed_independently_of_extra_trial(self):
        self.assertEqual(
            self.scores["differences"],
            [
                ["B", "probe", "hit", 1, 2],
                ["B", "probe", "missed", 3, 2],
                ["B", "probe", "unconfirmed", {"WX-102": 1}],
            ],
        )
        with self.assertRaises(FAIL):
            review.verify_one(self.data["trials"][1], original=False)
        self.assertEqual([self.scores[k]["hit"] for k in study.CASES], [4, 4, 3])
        followup = self.repeat.confirm(self.confirm, self.data)
        self.assertEqual([followup[k]["hit"] for k in study.MODES], [2, 2, 2, 4, 4])
        self.assertFalse(any("unconfirmed" in row for row in followup.values()))

    def test_missing_frame_proof_blocks_retry_even_after_a_long_display(self):
        retry = self.scores["retry"]
        self.assertGreaterEqual(retry["dwell_ms"], 3000)
        self.assertFalse(retry["accepted"])
        self.assertEqual(retry["unconfirmed_frames"], 1)
        self.assertEqual(retry["ledger"]["confirmed"], 1)
        with self.assertRaises(FAIL):
            changed.verify(self.data["retry"], original=False)
        self.assertEqual(
            self.scores["replay"], {"blocked": 1, "confirmed": 0, "pending": False}
        )
        final = self.repeat.verify_guard(self.guard, self.confirm)
        self.assertTrue(final["accepted"])
        self.assertEqual(final["unconfirmed_frames"], 0)
        self.assertEqual(final["after"], 95000)
        self.assertEqual(
            final["ledger"], {"blocked": 0, "confirmed": 1, "pending": False}
        )

    def test_a_bad_record_cannot_hide_behind_the_unknown_frame(self):
        doc = deepcopy(self.data["retry"])
        doc["retry"]["oracle"]["total"] = 99000
        with self.assertRaises(FAIL):
            changed.verify(doc, original=False, report_unknown=True)
        altered = deepcopy(self.guard)
        altered["trial"]["completed"]["confirmed"] = 0
        with self.assertRaises(FAIL):
            self.repeat.verify_guard(altered, self.confirm)
