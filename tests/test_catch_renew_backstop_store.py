import copy
import json
import unittest

from optional import catch_renew_backstop as lab
from optional import catch_renew_backstop_receipt as receipt


class Screens(unittest.TestCase):
    def test_public_records(self):
        raw, report = lab.payload()
        self.assertEqual(lab.CSV.read_bytes(), raw)
        self.assertEqual(lab.OUT.read_bytes(), report)
        info = json.loads(report)
        self.assertEqual(info["checks"], 288)
        self.assertEqual(info["diagnosis"]["rows"], 320)
        self.assertEqual(
            [s["outcomes"]["shown"] for s in info["summary"].values()],
            [16, 27, 16, 24, 36],
        )
        self.assertEqual(
            info["summary"]["e_joined"]["outcomes"],
            {"shown": 36, "miss": 8, "quiet": 20},
        )
        self.assertEqual(info["summary"]["b_late"]["outcomes"]["unknown"], 1)
        for comparison in info["comparison"].values():
            self.assertEqual(comparison["triple"]["gained"], 6)
            self.assertEqual(comparison["triple"]["lost"], 0)

    def test_end_processing(self):
        for c in json.loads(lab.OUT.read_bytes())["cases"]:
            self.assertLess(c["firstCartLagMs"], 1000)
            self.assertGreater(c["nextCartLagMs"], 1000)
            self.assertEqual(c["cartAtEnd"], 100000)
            self.assertEqual(c["cartAfter"], 105000)

    def test_traces_are_bound_to_actions(self):
        original = lab.read("first")
        for change in (
            lambda c: c["drain"][0]["jobs"][0].__setitem__(1, 999),
            lambda c: c["drain"][0]["schedule"][0].__setitem__(1, c["expiry"] + 1000),
            lambda c: c["final"]["state"].__setitem__(2, 90000),
            lambda c: c["final"]["tasks"].reverse(),
            lambda c: c["packets"][-1].update(http=503),
            lambda c: c["tail"][0].update(sale_to=0),
            lambda c: c["expired"]["expired"].__setitem__(0, 1),
            lambda c: c["lanes"][4]["decisions"][-1].__setitem__(3, "new"),
            lambda c: c["lanes"][4]["replay"].update(status="claimed"),
            lambda c: c["lanes"][0].update(source=None),
            lambda c: c["restored"][2]["bill"].update(total=100000),
            lambda c: c["frames"][0][0].__setitem__(0, 0),
        ):
            bad = copy.deepcopy(original)
            change(bad["runs"][0])
            with self.assertRaises(ValueError):
                lab.audit(bad, "first")

    def test_missing_frame_and_double_display(self):
        case = lab.read("first")["runs"][0]
        r = case["lanes"][4]
        self.assertEqual(lab.screen(r, case, True)[0], "shown")
        frame = next(f for f in case["frames"] if f[4][1] == lab.SKU)
        frame[4][1] = "unknown"
        self.assertEqual(lab.screen(r, case, True)[0], "unknown")
        frame[4][1] = lab.SKU
        shown = [f for f in case["frames"] if f[4][1] == lab.SKU]
        shown[len(shown) // 2][4][1] = "blank"
        self.assertEqual(lab.screen(r, case, True)[0], "multiple")

    def test_shared_outage(self):
        for c in lab.read("first")["runs"]:
            if c["scene"] in ("shared_503", "shared_stall"):
                self.assertFalse(any(r["issued"] or r["cart"] for r in c["lanes"]))

    def test_no_last_revision_oracle(self):
        case = lab.read("first")["runs"][0]
        stream = lab.plan.Reader("joined", "html")
        current = case["packets"][4]
        self.assertEqual(current["arm"], "both")
        first, raw = stream.consume(current, current["received"])
        self.assertEqual(first, "new")
        self.assertEqual(lab.plan.a.decode(raw)[0][3], current["record"][0])
        for packet, expect in (
            (case["packets"][0], "older"),
            (case["packets"][6], "duplicate"),
        ):
            self.assertEqual(
                stream.consume(packet, case["expiry"] - 1500), (expect, None)
            )

    def test_same_notice_fields(self):
        for name in lab.PINS:
            for c in lab.read(name)["runs"]:
                for method in lab.ROUTES:
                    answers = []
                    for fmt in ("html", "json"):
                        reader = lab.plan.Reader(method, fmt)
                        messages = []
                        for p in c["packets"]:
                            outcome = reader.consume(p, p["received"])
                            if outcome and outcome[1]:
                                messages.append(lab.plan.a.decode(outcome[1]))
                        answers.append(messages)
                    self.assertEqual(*answers)


class Storage(unittest.TestCase):
    def test_totals(self):
        raw = receipt.payload()
        self.assertEqual(raw, receipt.OUT.read_bytes())
        report = json.loads(raw)
        for group in ("methods", "dropsOnly"):
            result = report[group]
            self.assertEqual(result["always"]["stored"], result["receipt"]["stored"])
            self.assertGreater(result["receipt"]["stored"], result["http"]["stored"])
            self.assertEqual(result["receipt"]["backup"], 10)
            self.assertEqual(result["receipt"]["alsoStoredOnBackup"], 2)
            self.assertEqual(result["always"]["backup"], result["always"]["updates"])

    def test_changed_evidence(self):
        original = receipt.read("first")
        for change in (
            lambda s: s["rows"].pop(),
            lambda s: s["rows"][0].__setitem__(3, 0),
            lambda s: s["batches"][17]["primary"]["ack"].__setitem__(1, "RP-01.18"),
            lambda s: s["batches"][5]["primary"]["extra"].pop("direct"),
            lambda s: s["batches"][41]["packets"][0].update(saved=None),
            lambda s: s["batches"][0]["primary"]["responses"][0].__setitem__(2, 503),
            lambda s: s["batches"][0]["backup"]["jobs"][0].__setitem__(1, 77),
            lambda s: s["batches"][0]["packets"][0].update(saved=1),
        ):
            bad = copy.deepcopy(original)
            change(bad)
            with self.assertRaises(ValueError):
                receipt.audit(bad, "first")
