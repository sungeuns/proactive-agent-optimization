"""Reconstruct notices and independently score the empirical two-query comparison."""

import copy
import hashlib
import json
import unittest
from email.message import EmailMessage

from optional import change_controls as controls
from optional import change_evidence as study
from optional.woo import change_mail as mail
from optional.woo import change_trial as run
from tools import shipping_update as pilot


class TrialTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = run.OUT.read_bytes()
        cls.rows = study.verify(json.loads(cls.raw))

    def test_sources_and_displays(self):
        self.assertEqual(
            hashlib.sha256(self.raw).hexdigest(),
            "16fb533c74058620de918c97440c86b74d6bca2e517b54b74cf9a44871cf5a47",
        )
        self.assertEqual(len(self.rows), 28)
        self.assertEqual(
            json.loads(study.EXAMPLE.read_bytes()), study.public_rows(self.rows)
        )
        for i in range(0, 16, 2):
            a, b = self.rows[i : i + 2]
            self.assertEqual(a["case"][1:], b["case"][1:])
            self.assertNotEqual(a["typed"], b["typed"])
            self.assertEqual([len(r["log"]) for r in (a, b)], [2, 4])
            self.assertEqual(study.stats([a, b], "bell")[:4], [3, 1, 0, 1])
            self.assertEqual(study.stats([a, b], "copy")[:4], [2, 2, 0, 2])
        self.assertEqual(study.stats(self.rows[:16], "copy"), [16, 16, 0, 16, 15, 1])
        self.assertEqual(study.stats(self.rows[:16], "bell"), [24, 8, 0, 8, 7, 1])
        self.assertEqual(study.stats(self.rows[:16], "tag"), [16, 16, 0, 16, 16, 0])
        self.assertEqual(study.stats(self.rows[:16], "dense"), [104, 16, 0, 16, 15, 1])
        self.assertEqual(study.stats(self.rows[1:16:2], "copy"), [8, 8, 0, 8, 8, 0])
        self.assertEqual(study.stats(self.rows[1:16:2], "bell"), [16, 0, 0, 0, 0, 0])

    def test_replay_both_inboxes_through_portable_reader(self):
        for r in self.rows:
            for i, reader in enumerate(r["readings"]):
                typed = i == r["typed"]
                events = []
                for event in reader["events"]:
                    if "change" not in event:
                        continue
                    notice = mail.html(event["change"], typed)
                    self.assertEqual(notice, pilot.html("UTC", event["change"], typed))
                    self.assertEqual(pilot.parse("UTC", notice), event["change"])
                    events.append({"read": event["read"], "html": notice})
                plan = pilot.replay(
                    {
                        "sku": "UTC",
                        "discount": 10000,
                        "limit": 100000,
                        "synthetic_approved": True,
                        "active_rule": True,
                        "offset": run.OFFSET,
                        "budget": 2,
                        "revoked": r["revoked"],
                        "until": 10000,
                        "events": events,
                    }
                )
                methods = (
                    {"tag": "plausible"}
                    if typed
                    else {"copy": "plausible", "bell": "all"}
                )
                for key, route in methods.items():
                    lane = r["lanes"][key]
                    expected = [p["at"] // 1000 for p in plan[route]]
                    got = [c["slot"] for c in lane["checks"]]
                    if lane["receipts"]:
                        expected = expected[: len(got)]
                    self.assertEqual(expected, got, (r["n"], key))

    def test_no_time_travel_or_borrowing_budget(self):
        for r in self.rows:
            for key, lane in r["lanes"].items():
                if key != "dense":
                    self.assertLessEqual(len(lane["checks"]), 2)
                idx = r["typed"] if key == "tag" else 1 - r["typed"]
                all_mail = r["readings"][idx]["events"]
                for t in range(10):
                    past = [x for x in all_mail if x["read"] <= 1000 * t + run.OFFSET]
                    attempted = [q for q in lane["checks"] if q["slot"] < t]
                    self.assertEqual(
                        run.decision(key, t, attempted, past),
                        run.decision(key, t, attempted, all_mail),
                    )
        # Both revocations and no-qualification controls stay silent even with notices.
        for r in self.rows[-2:]:
            self.assertFalse(study.eligible(r))
            self.assertFalse(any(x["receipts"] for x in r["lanes"].values()))

    def test_stale_late_duplicate(self):
        for r in self.rows:
            stream = r["readings"][1 - r["typed"]]["events"]
            revisions = [e["change"]["rev"] for e in stream if "change" in e]
            if r["case"][0] == "reversed":
                self.assertEqual(revisions, [2, 1])
                self.assertFalse(r["lanes"]["copy"]["checks"])
            if r["case"][0] == "duplicate":
                self.assertEqual(sorted(revisions), [1, 1, 2, 3, 4])
                self.assertLessEqual(len(r["lanes"]["copy"]["checks"]), 1)

    def test_tamper_rejected(self):
        for key in ("order", "quote", "receipt", "screen", "arrival", "charge"):
            r = copy.deepcopy(self.rows[1])
            if key == "order":
                r["orders"] = 1
            if key == "quote":
                r["controls"][3]["quote"]["total"] += 1
            if key == "receipt":
                r["lanes"]["copy"]["receipts"].clear()
            if key == "screen":
                r["screens"]["copy"]["score"]["confirmed"] = False
            if key == "arrival":
                r["readings"][0]["events"][-1]["read"] = 0
            if key == "charge":
                r["lanes"]["bell"]["checks"].pop()
            with self.subTest(key=key), self.assertRaises(ValueError):
                study.verify_row(r, 1)

    def test_matching_visible_and_machine_values(self):
        record = self.rows[0]["log"][0]["record"]

        def wire(body):
            msg = EmailMessage()
            msg["To"] = "buyer0@example.invalid"
            msg["Subject"] = mail.TITLE
            msg["From"] = mail.OWNER
            msg.set_content(body, subtype="html", charset="utf-8")
            return msg.as_bytes()

        for typed in (True, False):
            fragment = mail.html(record, typed)
            self.assertEqual(mail.extract(wire(fragment), 0, typed), record)
            for bad in (
                fragment * 2,
                fragment + "<p></p>",
                fragment.replace("UTC", "SKU", 1),
                fragment[:-1],
            ):
                with self.assertRaises(ValueError):
                    mail.extract(wire(bad), 0, typed)
            with self.assertRaises(ValueError):
                mail.extract(wire(fragment), 1, typed)
        conflict = mail.html(record, True).replace("before", "after", 1)
        with self.assertRaises(ValueError):
            mail.extract(wire(conflict), 0, True)

    def test_directional_control(self):
        self.assertEqual(
            controls.replay_mail(self.rows[:16]),
            {"eligible": 16, "checks": 24, "hits": 16},
        )
        data = json.loads(controls.REPORT.read_bytes())
        observed = controls.check(data)
        summary = controls.compare(observed)
        for report in summary.values():
            self.assertEqual(report["total"], 2184)
            self.assertEqual(report["candidate"], [report["eligible"]] * 2)
            self.assertLessEqual(report["expand"][0], report["eligible"])
        self.assertLess(summary[10000]["expand"][0], summary[10000]["eligible"])
        self.assertLess(summary[1]["wrong"][0], summary[1]["eligible"])
        data["rows"][0]["quotes"][0]["discount"] = 10
        with self.assertRaises(ValueError):
            controls.check(data)


class FollowTest(unittest.TestCase):
    def test_frozen_holdout(self):
        from optional.woo import change_guard as follow

        raw = follow.OUT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "00860b1ba37f06a7a72d431ab6cd378a56e28fef199f8df60da50bd44c78c6fd",
        )
        self.assertEqual(
            set(follow.CASES).intersection(run.PLAN), {("quiet", 5, 2, 4, 1)}
        )
        rows = study.verify(json.loads(raw), follow.CASES, follow.KEYS)
        public = study.public_rows(rows, follow.KEYS)
        self.assertEqual(
            json.loads(study.EXAMPLE.with_name("guard.json").read_bytes()), public
        )
        self.assertEqual(sum(map(study.eligible, rows)), 14)
        for row in rows:
            for k in follow.KEYS:
                if k != "dense":
                    self.assertLessEqual(len(row["lanes"][k]["checks"]), 2)
                if not study.eligible(row):
                    self.assertEqual(row["lanes"][k]["receipts"], [])
        self.assertEqual(study.stats(rows, "dense")[1], 14)
        self.assertEqual(study.stats(rows, "blend"), [30, 3, 0, 3, 3, 0])
        self.assertEqual(study.stats(rows, "guard"), [27, 6, 0, 6, 6, 0])
        self.assertEqual(study.stats(rows, "standby"), [26, 8, 0, 8, 8, 1])

        def hits(method):
            return {
                r["n"] + 1 for r in rows if r["screens"][method]["score"]["confirmed"]
            }

        self.assertEqual(hits("guard") - hits("blend"), {1, 3, 12})
        self.assertEqual(hits("blend") - hits("guard"), set())
        self.assertEqual(hits("standby") - hits("guard"), {5, 7, 13})
        self.assertEqual(hits("guard") - hits("standby"), {6})

    def test_spare_check_is_a_real_tradeoff(self):
        q = [{"slot": 4, "total": 140000}]
        self.assertTrue(run.decision("guard", 6, q, []))
        self.assertFalse(run.decision("standby", 6, q, []))
        latest = {
            "read": 7100,
            "change": {
                "rev": 1,
                "minimum": 100000,
                "price": 100000,
                "fee": 15000,
                "basis": "before",
            },
        }
        self.assertFalse(run.decision("guard", 7, q * 2, [latest]))
        self.assertTrue(run.decision("standby", 7, q, [latest]))
        for key in ("guard", "standby"):
            self.assertFalse(run.decision(key, 2, [], [latest]))
            self.assertTrue(run.decision(key, 2, [], [latest | {"read": 2360}]))
            self.assertFalse(run.decision(key, 2, [], [latest | {"read": 2361}]))
            self.assertTrue(run.decision(key, 3, [], [{"read": 1220, "hint": 3000}]))
