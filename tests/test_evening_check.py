"""Read-only regressions against the archived nine-case Woo/Dunst trace."""

import copy
import json
import unittest

from optional import evening_check as verifier


class EveningEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(verifier.lab.REPORT.read_bytes())
        cls.report = verifier.verify(cls.data)

    def row(self, name):
        return copy.deepcopy(self.data["cases"][name])

    def corrupt(self, name, mode, fn):
        row = self.row(name)
        lane = row["lanes"][mode]
        fn(lane)
        live = verifier.examine(name, row)
        with self.assertRaises(ValueError):
            verifier.score(row, name, mode, live)

    def test_exact_hits_differ_from_visible_early(self):
        summary = verifier.summarize(self.report)
        self.assertEqual(set(summary), set(verifier.lab.MODES))
        for name, n in {
            "html": 3,
            "early": 0,
            "first": 2,
            "adapt": 4,
            "rescue": 5,
            "quiet": 3,
        }.items():
            s = summary[name]
            self.assertEqual(s["eligible"], 6)
            self.assertEqual(s["timely"], n, name)
            self.assertEqual(s["early"], 6 if name == "early" else 0)
            self.assertEqual(s["late"], 0)
            self.assertEqual(s["public"], 9 if name in ("html", "early") else 0)
            self.assertEqual(s["revisions"], 3 if name in verifier.lab.UPDATES else 0)
            self.assertEqual(
                s["carts"],
                7 if name in ("html", "early") else 10 if name == "rescue" else 9,
            )
            self.assertEqual(
                s["private"],
                28 if name in ("html", "early") else 38 if name == "rescue" else 34,
            )
            self.assertLessEqual(s["max_gap"], 100)

    def test_no_early_permission(self):
        for name, c in self.report.items():
            quiet = c["methods"]["quiet"]
            self.assertTrue(all(14000 <= t < 15000 for t in quiet["times"]))
            if name in ("short", "cut", "lost_cut"):
                self.assertEqual(quiet["state"], "short")
        self.corrupt(
            "cut",
            "quiet",
            lambda l: l["adjust"]["result"].update(
                state="earlier", next=l["open"]["result"]["next"] - 5000
            ),
        )

    def test_lost_revision_and_two_distinct_attempts(self):
        lost = self.report["lost_extend"]["methods"]
        self.assertEqual(lost["adapt"]["state"], "premature")
        self.assertTrue(lost["rescue"]["timely"])
        self.assertEqual(lost["rescue"]["carts"], 2)
        self.assertFalse(self.report["lost_cut"]["methods"]["rescue"]["timely"])
        self.corrupt("lost_extend", "rescue", lambda l: l["checks"].pop())
        self.corrupt(
            "lost_extend", "rescue", lambda l: l["checks"][0].update(next=None)
        )
        self.corrupt(
            "lost_extend",
            "rescue",
            lambda l: l["checks"][0].update(alerts=l["checks"][1]["alerts"]),
        )
        self.corrupt("lost_extend", "rescue", lambda l: l["checks"][1].update(spent=1))

    def test_no_alert_on_replacement_cancellation_or_cap(self):
        for name in ("replace", "cancel", "cap"):
            self.assertFalse(self.report[name]["eligible"])
            for m in self.report[name]["methods"].values():
                self.assertEqual(m["visible"], 0)
        self.corrupt(
            "replace", "adapt", lambda l: l["checks"][0].update(state="checked")
        )
        self.corrupt("cancel", "early", lambda l: l["markup"]["page"].update(sale=True))
        self.corrupt(
            "cap", "first", lambda l: l["checks"][0]["values"].__setitem__(3, 99999)
        )

    def test_manager_records_and_cart_labels(self):
        for field, value in (
            ("first", {"end": 1}),
            ("current", {"fee": 1}),
            ("after", {"unit": 97500}),
            ("last", {"total": 100001}),
        ):
            row = self.row("long")
            row[field]["result"].update(value)
            with self.assertRaises(ValueError):
                verifier.examine("long", row)
        row = self.row("replace")
        row["edit"]["result"]["instance"] = row["first"]["result"]["instance"]
        row["change"]["verified"]["instance"] = row["first"]["result"]["instance"]
        with self.assertRaises(ValueError):
            verifier.examine("replace", row)

    def test_lost_means_after_transport(self):
        row = self.row("lost_cut")
        self.assertEqual(row["change"]["status"], 204)
        self.assertNotIn("adjust", row["lanes"]["adapt"])
        lane = self.data["cases"]["cut"]["lanes"]["adapt"]
        self.corrupt("lost_cut", "adapt", lambda l: l.update(adjust=lane["adjust"]))
        for update in ({"bytes": 0}, {"status": 500}, {"received": row["epoch"]}):
            bad = copy.deepcopy(row)
            bad["change"].update(update)
            with self.assertRaises(ValueError):
                verifier.examine("lost_cut", bad)

    def test_cart_order_and_deadline_proof(self):
        self.corrupt("long", "html", lambda l: l["checks"][0]["traffic"].pop())
        self.corrupt("cut", "first", lambda l: l["checks"][0]["proof"].update(end=0))
        self.corrupt(
            "long",
            "html",
            lambda l: l["markup"]["traffic"][0].__setitem__(
                1, l["checks"][0]["at"] + 1
            ),
        )
        self.corrupt(
            "long", "first", lambda l: l["checks"][0]["traffic"][2].__setitem__(2, 200)
        )
        self.corrupt(
            "long", "first", lambda l: l["checks"][0]["alerts"][0].update(number=True)
        )
        self.corrupt(
            "long", "first", lambda l: l["checks"][0]["alerts"][0].update(total=99999)
        )

    def test_reject_incorrect_or_short_display(self):
        self.corrupt(
            "short", "adapt", lambda l: l["frames"]["states"][1].__setitem__(1, "wrong")
        )
        self.corrupt(
            "short",
            "adapt",
            lambda l: l["frames"]["states"][2].__setitem__(
                0, l["frames"]["states"][1][0] + 1
            ),
        )
        self.corrupt(
            "long",
            "html",
            lambda l: l.update(closed=l["checks"][0]["alerts"][0]["expires"] + 1),
        )
        self.corrupt(
            "long",
            "adapt",
            lambda l: l["frames"]["ticks"].__setitem__(
                1, l["frames"]["ticks"][0] + 101
            ),
        )
        self.corrupt("cancel", "quiet", lambda l: l.update(sent=l["checks"][0]["at"]))

    def test_reject_missing_case_or_unrelated_bundle(self):
        data = copy.deepcopy(self.data)
        data["cases"].pop("cap")
        with self.assertRaises(ValueError):
            verifier.verify(data)
        with self.assertRaises(ValueError):
            verifier.verify(dict(self.data, kit="0" * 64))
        data = copy.deepcopy(self.data)
        data["calibration"][0]["wrong"] = data["calibration"][0]["exact"]
        with self.assertRaises(ValueError):
            verifier.verify(data)

    def test_supplemental_override_requires_refresh(self):
        row = self.row("long")
        live = verifier.examine("long", row)
        scheduled = row["epoch"] + 14000
        with self.assertRaises(ValueError):
            verifier.score(row, "long", "first", live, due=scheduled)
        row["lanes"]["bare"] = row["lanes"].pop("first")
        row["lanes"]["bare"]["refresh"] = {
            "before": row["epoch"] + 7000,
            "completed": row["epoch"] + 7200,
            "result": {"next": scheduled},
        }
        score = verifier.score(row, "long", "bare", live, mode="first", due=scheduled)
        self.assertTrue(score["timely"])

    def test_late_edit_uses_separate_clock(self):
        row = self.row("lost_cut")
        with self.assertRaises(ValueError):
            verifier.examine("late", row)
        for k in ("edit", "change", "current"):
            for stamp in ("before", "drained", "received", "completed"):
                if stamp in row[k]:
                    row[k][stamp] += 5000
        row["change"]["verified"]["read"] += 5
        live = verifier.examine("late", row)
        row["lanes"]["first"]["refresh"] = {
            "before": row["epoch"] + 7000,
            "completed": row["epoch"] + 7300,
            "result": {"next": row["epoch"] + 14000},
        }
        s = verifier.score(row, "late", "first", live, due=row["epoch"] + 14000)
        self.assertEqual(s["state"], "short")
        self.assertFalse(s["timely"])

    def test_receipt_order_and_lead(self):
        self.corrupt(
            "cut", "adapt", lambda l: l["adjust"].update(before=l["open"]["before"])
        )
        self.corrupt(
            "long",
            "quiet",
            lambda l: l["checks"][0].update(at=l["open"]["result"]["next"] - 1),
        )
        self.corrupt(
            "long",
            "early",
            lambda l: l["markup"]["traffic"][0].__setitem__(
                0, l["open"]["result"]["next"] - 1
            ),
        )
        self.corrupt(
            "short",
            "first",
            lambda l: l["checks"][0]["alerts"][0].update(expires=l["closed"] + 2000),
        )
