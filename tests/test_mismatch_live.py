"""Check the saved trials and compare the three available watch settings."""

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from optional import mismatch_last as final
from optional import mismatch_live as trial
from optional import mismatch_sweep as grid
from optional import mismatch_target as target
from optional import unsignalled_live as lab
from tests.test_unsignalled_live import Guest
from tools import store_clock as c


class Shifted(Guest):
    public = 4000
    style = "line"
    banner = ""

    def __call__(self, *args, **kwargs):
        original = super().__call__(*args, **kwargs)
        if not kwargs.get("html"):
            return original
        # Keep the entire visible body fixed for schema-only changes.
        body = "LEAD-B\n<p>" + self.banner + "</p>"
        if self.style:
            body += c.snippet("LEAD-B", 97500, self.public, self.style)
        return body.encode(), None


class Decisions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve() / "watch"
        self.now = 1_800_000_000_000
        self.p = lab.policy("line", self.now) | {"method": "reconcile"}
        self.guest = Shifted()
        self.enterContext(patch.object(c, "millis", lambda: self.now))
        self.enterContext(
            patch.object(c.memory.time, "time_ns", lambda: self.now * 1000000)
        )

    def visit(self, public, actual):
        self.guest.amount = actual
        self.guest.public = public
        result = c.tick(self.folder, lambda _: self.guest)
        self.now += 7000
        return result

    def test_same_amount_does_not_react_to_text_noise(self):
        c.begin(self.folder, self.p, True)
        self.assertFalse(self.visit(8100, 4000)["alerts"])
        self.assertEqual(c.get(self.folder)["disputed"], 105600)
        self.guest.banner = "new headline"
        self.assertEqual(self.visit(8100, 2500)["state"], "skip")
        self.assertEqual(self.visit(4000, 2500)["alerts"][0]["number"], 1)
        self.assertNotIn("synthetic", (self.folder / "watch.json").read_text())
        c.end(self.folder)
        self.assertEqual(c.memory.current(self.folder), {"stopped": True})

    def test_schema_change_without_html_change_and_recovery(self):
        self.guest.style = "schema"
        c.begin(self.folder, self.p, True)
        self.visit(8100, 4000)
        self.assertEqual(self.visit(7000, 7000)["state"], "checked")
        self.assertIsNone(c.get(self.folder)["disputed"])
        self.assertEqual(self.visit(4000, 2500)["state"], "skip")
        self.assertEqual(self.visit(2500, 2500)["alerts"][0]["number"], 1)
        self.guest.style = None
        # Losing only the script leaves the fallback text unchanged.
        self.assertEqual(self.visit(4000, 4000)["state"], "skip")
        self.guest.banner = "shipping changed"
        self.assertEqual(self.visit(4000, 4000)["state"], "checked")
        self.assertIsNone(c.get(self.folder)["disputed"])
        self.assertEqual(self.visit(2500, 2500)["state"], "done")

    def test_existing_crossing_and_rearm_consume_budget(self):
        c.begin(self.folder, self.p | {"budget": 3}, True)
        self.visit(2500, 4000)
        self.assertEqual(self.visit(2500, 2500)["alerts"][0]["total"], 100000)
        self.visit(9000, 4000)
        self.assertEqual(self.visit(4000, 2500)["state"], "done")

    def test_failed_disputed_confirmation_does_not_rearm(self):
        c.begin(self.folder, self.p | {"budget": 2}, True)
        self.visit(8100, 4000)
        self.guest.available = False
        with self.assertRaises(OSError):
            self.visit(4000, 2500)
        self.assertEqual(c.get(self.folder)["disputed"], 105600)
        self.now += 7000
        self.assertEqual(self.visit(4000, 2500)["state"], "done")
        self.assertEqual(
            c.memory.current(self.folder / "private")["history"]["11"][1], 0
        )

    def test_last_authorized_tick_equality_and_no_later_attempt(self):
        c.begin(
            self.folder,
            self.p | {"method": "last", "until": self.now // 1000 + 21},
            True,
        )
        self.visit(8100, 4000)
        self.assertEqual(self.visit(4000, 2500)["state"], "skip")
        result = self.visit(4000, 2500)
        self.assertEqual(result["alerts"][0]["expires"], self.now)
        count = len(self.guest.calls)
        with self.assertRaises(ValueError):
            self.visit(4000, 2500)
        self.assertEqual(len(self.guest.calls), count)

    def test_last_can_never_override_one_alert(self):
        c.begin(
            self.folder,
            self.p | {"method": "last", "until": self.now // 1000 + 21},
            False,
        )
        self.visit(4000, 4000)
        self.visit(2500, 2500)
        self.assertEqual(self.visit(4000, 2500)["state"], "done")
        self.assertEqual(len(self.guest.calls), 8)

    def test_last_requires_confirmed_above(self):
        c.begin(
            self.folder,
            self.p | {"method": "last", "until": self.now // 1000 + 14},
            True,
        )
        self.visit(2500, 2500)
        self.assertEqual(self.visit(2000, 4000)["state"], "skip")

    def test_last_revoke_after_get(self):
        c.begin(
            self.folder,
            self.p | {"method": "last", "until": self.now // 1000 + 14},
            True,
        )
        self.visit(8100, 4000)
        self.guest.abort = lambda: c.end(self.folder)
        with self.assertRaises(ValueError):
            self.visit(8100, 2500)
        self.assertEqual(len(self.guest.calls), 6)


class Paired(unittest.TestCase):
    def test_hits_and_control(self):
        results = trial.verify(json.loads(trial.OUT.read_bytes()))
        self.assertEqual(
            [s["hits"] for s in results.values()], [2, 2, 1, 2, 2, 2, 1, 2, 2, 2, 2, 2]
        )
        scores = final.verify(json.loads(final.OUT.read_bytes()))
        self.assertEqual(
            [s["hits"] for s in scores.values()], [2, 2, 2, 2, 1, 2, 2, 2, 2, 2, 1, 1]
        )
        for score in list(results.values()) + list(scores.values()):
            self.assertLessEqual(score["quotes"], 4)
            self.assertEqual(score["quotes"], score["hits"] + 2)
            self.assertFalse(score["flags"])

    def test_evidence_bound_to_trace_and_executable(self):
        for module in [trial, final]:
            data = json.loads(module.OUT.read_bytes())
            bad = deepcopy(data)
            bad["program"] = "a" * 64
            with self.assertRaises(ValueError):
                module.verify(bad)
            bad = deepcopy(data)
            bad["screens"][0]["states"][1][1] = "wrong"
            with self.assertRaises(ValueError):
                module.verify(bad)
            bad = deepcopy(data)
            arm = next(iter(module.PAIRS))
            bad["lanes"][arm]["ticks"][0]["reply"]["values"][3] += 5
            with self.assertRaises(ValueError):
                module.verify(bad)
        data["lanes"]["179-30-last"] = data["lanes"]["209-30-last"]
        with self.assertRaises(ValueError):
            final.verify(data)

    def test_publication_sensitivity(self):
        report = target.evaluate()
        self.assertEqual(report, json.loads(target.OUT.read_bytes()))
        self.assertEqual(
            [r["last_contiguous"] for r in report["table"]], [13, 2, 2, -1]
        )
        for r in report["table"]:
            self.assertEqual(len(r["both"]), 61)
            self.assertTrue(all(0 <= v <= 30 for row in r["both"] for v in row))
            self.assertEqual(r["both"][30], [0] * 4)

    def test_every_start_and_budget(self):
        data = grid.experiment(json.loads(grid.base.OUT.read_bytes()))
        self.assertEqual(data, json.loads(grid.OUT.read_bytes()))
        self.assertEqual(len(data["rows"]), 840)
        for _, n, cap, rule, both, a, b, carts, up, down in data["rows"]:
            self.assertLessEqual(both, min(a, b))
            self.assertLessEqual(max(a, b), n)
            self.assertLessEqual(carts, n * cap)
            if rule == "last":
                self.assertEqual(down, 0)
        key = {tuple(r[:4]): r[4] for r in data["rows"]}
        self.assertEqual(
            [
                key[d, 30, 4, r]
                for d in (30, 7, 0)
                for r in ("line", "reconcile", "last")
            ],
            [0, 2, 2, 27, 27, 27, 28, 28, 28],
        )
