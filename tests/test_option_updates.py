import unittest
from copy import deepcopy

from optional import fresh_panel as panel
from tools import option_updates as u
from tools import variants as v
from tools import woo_sizes as w

EX = panel.ROOT / "examples/option-updates"
NOW = "2030-02-10T02:59:00Z"


class OptionUpdates(unittest.TestCase):
    def setUp(self):
        self.history = v.read(EX / "history.json")
        self.before, self.current = self.history[0], self.history[-1]
        self.local = v.read(EX / "local.json")
        self.event = u.build(self.history)

    def test_three_changes(self):
        self.assertEqual(self.before, v.read(EX / "base.json"))
        self.assertEqual(self.current, v.read(EX / "current.json"))
        latest = u.build(self.history[-2:])
        for name, msg in (("last", latest), ("three", self.event)):
            html = (EX / (name + ".html")).read_text()
            self.assertEqual(html, u.encode(msg) + "\n")
            self.assertEqual(u.decode(html.rstrip()), msg)
            for field in (
                "ceiling",
                "coupon_applied",
                "synthetic_approved",
                "preference",
            ):
                self.assertNotIn(field, html)
        self.assertEqual(u.resolve(self.before, latest), ("need_snapshot", None))
        self.assertEqual(
            u.resolve(self.before, latest, lambda: self.current),
            ("recovered", self.current),
        )
        for old in self.history[:-1]:
            self.assertEqual(
                u.resolve(old, self.event, lambda: self.fail()),
                ("merged", self.current),
            )
        self.assertEqual(
            u.plan(self.local, self.before, self.event, NOW)["checks"], ["SIZE-1"]
        )
        self.assertEqual(u.resolve(self.current, self.event), ("repeat", self.current))
        self.assertEqual(
            u.resolve(self.current, u.build(self.history[:2]))[0], "behind"
        )
        self.assertEqual(
            u.resolve(None, self.event, lambda: self.before), ("lagging", None)
        )
        self.assertEqual(
            u.resolve(None, self.event, lambda: self.current),
            ("recovered", self.current),
        )
        self.assertEqual(
            u.plan(self.local, self.before, self.event, self.event["until"])["status"],
            "expired",
        )

    def test_drift_can_force_a_newer_public_read(self):
        new = self.before | {"revision": 5}
        self.assertEqual(
            u.plan(self.local, self.before, self.event, NOW, lambda: new)["checks"],
            ["SIZE-1"],
        )
        checked = u.plan(
            self.local, self.before, self.event, NOW, lambda: new, verify=True
        )
        self.assertEqual(checked, {"revision": 5, "status": "verified", "checks": []})
        self.assertEqual(
            u.plan(self.local, new, self.event, NOW, lambda: self.current, verify=True)[
                "status"
            ],
            "lagging",
        )
        for old in [self.current, new]:
            self.assertEqual(
                u.plan(
                    self.local, old, self.event, NOW, lambda old=old: old, verify=True
                )["status"],
                "repeat",
            )
        with self.assertRaises(ValueError):
            u.plan(
                self.local,
                self.before,
                self.event,
                NOW,
                lambda: self.current | {"group": "OTHER"},
                verify=True,
            )

    def test_rollback_and_changing_common_shipping(self):
        reverted = deepcopy(self.before)
        reverted["revision"] = 5
        reverted["terms"]["before_coupon"] = False
        msg = u.build(self.history + [reverted])
        self.assertEqual(len(msg["edits"]), 3)
        for prior in self.history:
            self.assertEqual(u.resolve(prior, msg)[1], reverted)
        self.assertEqual(u.resolve(self.before, msg | {"edits": []})[1], reverted)
        self.assertEqual(
            u.resolve(self.current, msg | {"edits": []})[0], "need_snapshot"
        )
        self.assertEqual(
            u.resolve(self.current, msg | {"edits": []}, lambda: reverted)[0],
            "recovered",
        )

    def test_conflicting_or_malformed(self):
        bad = self.event | {"edits": self.event["edits"][:-1]}
        self.assertEqual(u.resolve(self.before, bad), ("need_snapshot", None))
        with self.assertRaises(ValueError):
            u.resolve(
                self.before,
                bad,
                lambda: self.current | {"terms": self.current["terms"] | {"fee": 1}},
            )
        other = self.before | {"group": "OTHER"}
        with self.assertRaises(ValueError):
            u.resolve(other, self.event)
        with self.assertRaises(ValueError):
            u.build([self.before, self.current])
        with self.assertRaises(ValueError):
            u.build(
                [self.before, self.history[1] | {"items": self.before["items"][::-1]}]
            )
        for bad in [
            {"edits": self.event["edits"] * 2},
            {"from": True},
            {"revision": 1},
            {"check": "null"},
            {"terms": None},
            {"group": "<script>"},
        ]:
            with self.assertRaises(ValueError):
                u.encode(self.event | bad)
        text = u.encode(self.event)
        for raw in [
            text + "\n",
            text[:-2],
            text * 2,
            text.replace('{"check":', '{"check":1,"check":'),
            text.replace("SIZE-1", "</p>"),
        ]:
            with self.assertRaises(ValueError):
                u.decode(raw)
        with self.assertRaises(ValueError):
            u.plan(
                self.local | {"synthetic_approved": False}, self.before, self.event, NOW
            )

    def test_woo_actual_rows(self):
        spec = w.load(EX / "roster.json")
        info = w.load(EX / "terms.json")
        rows = w.load(EX / "after.json")
        self.assertEqual(w.snapshot(rows[::-1], spec, info), self.current)
        self.assertEqual(
            w.project(w.load(EX / "before.json"), spec, 24, 1), self.before["items"]
        )
        self.assertNotIn("SIZE-1", w.path(spec))
        self.assertNotIn("max_price", w.path(spec))
        for patch in [
            {"id": 20},
            {"sku": "WRONG"},
            {"parent": 19},
            {"variation": "size: 2"},
            {"type": "simple"},
            {"is_in_stock": 1},
            {"is_on_backorder": True},
            {"customer": 42},
        ]:
            with self.assertRaises(ValueError):
                w.snapshot([rows[0] | patch] + rows[1:], spec, info)
        for patch in [
            {"price": "1.00"},
            {"currency_code": "USD"},
            {"currency_minor_unit": False},
            {"price_range": {}},
            {"price": 1},
        ]:
            row = rows[0] | {"prices": rows[0]["prices"] | patch}
            with self.assertRaises(ValueError):
                w.snapshot([row] + rows[1:], spec, info)
        for patch in [{"pages": 2}, {"total": 25}, {"total": True}]:
            with self.assertRaises(ValueError):
                w.snapshot(rows, spec, info | patch)
        with self.assertRaises(ValueError):
            w.snapshot(rows[:-1], spec, info)

    def test_fresh_price_after_unrelated_message(self):
        for case in panel.PLAN:
            docs = panel.publications(panel.data(case), 1896922800)
            sent = docs[: case[1] + 1]
            for width in (1, 2, 3, 4, 5):
                msg = u.build(sent[-width - 1 :])
                for prev in sent[:-1]:
                    state, merged = u.resolve(prev, msg, lambda docs=docs: docs[-1])
                    self.assertEqual(
                        merged, sent[-1] if state == "merged" else docs[-1]
                    )
                    self.assertEqual(
                        state,
                        "merged" if prev["revision"] >= msg["from"] else "recovered",
                    )
