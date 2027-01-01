"""Two fixed checks versus a local subscription, including failed displays."""

import copy
import json
import unittest

from optional import catch_renew_reopen_retry as lab


def case(trial, scene):
    return next(c for c in trial["cases"] if c["scene"] == scene)


def lane(c, mode):
    return next(x for x in c["lanes"] if x["mode"] == mode)


class Retry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(lab.OUT.read_bytes())
        cls.rows = lab.verified()
        cls.totals = lab.totals(cls.rows)

    def test_denominators_and_carts(self):
        self.assertEqual(len(self.rows), 250)
        self.assertEqual(sum(r["wrong"] for r in self.rows), 0)
        expected = {
            "front": (4, 32, 4),
            "middle": (4, 32, 6),
            "back": (6, 32, 8),
            "html": (0, 30, 0),
            "text": (10, 30, 12),
            "marked": (10, 30, 12),
        }
        for mode, (hits, reads, carts) in expected.items():
            values = self.totals["base"][mode]
            self.assertEqual((values["eligible"], values["samples"]), (10, 4869))
            self.assertEqual(
                (values["hit"], values["reads"], values["carts"]), (hits, reads, carts)
            )
        self.assertEqual(self.totals["shift"]["pair"]["hit"], 10)
        self.assertEqual(self.totals["shift"]["marked"]["hit"], 10)
        self.assertEqual(self.totals["extra"]["pair"]["hit"], 0)
        self.assertEqual(self.totals["extra"]["marked"]["hit"], 4)
        self.assertEqual(self.totals["extra"]["close"]["hit"], 4)

    def test_matched_overdue_and_short_control(self):
        for rep in (0, 1):
            main = [r for r in self.rows if r["rep"] == rep and not r["shift"]]
            self.assertEqual(
                {r["mode"] for r in main if r["scene"] == "overdue" and r["hit"]},
                {"middle", "back", "text", "marked"},
            )
            self.assertEqual(
                {r["mode"] for r in main if r["scene"] == "short" and r["hit"]},
                {"front", "text", "marked"},
            )
            self.assertTrue(all(r["reads"] == 2 for r in main if r["eligible"]))
            # Validate the control independently against the blind old response.
            c = case(self.doc["trials"][rep], "overdue")
            before, after = lane(c, "front")["reads"], lane(c, "middle")["reads"]
            self.assertLess(before[-1][2], c["published"])
            self.assertGreaterEqual(after[-1][0], c["published"])
            self.assertEqual(after[-1][1] - before[-1][1], 1)

    def test_peers_do_not_share_a_cart_or_budget(self):
        for trial in self.doc["trials"]:
            for c in trial["cases"]:
                for x in c["lanes"]:
                    self.assertLessEqual(len(x["reads"]), 2)
                    self.assertEqual(x.get("decision") == "ask", "guest" in x)
                    if "guest" in x:
                        self.assertGreaterEqual(x["guest"]["begin"], x["decided"])
                        self.assertLessEqual(x["guest"]["finish"], x["quoted"])
                        self.assertEqual(x["guest"]["cart"], c["truth"]["cart"])
                    if c["scene"] == "silent" and "guest" in x:
                        self.assertEqual(x["quote"], "skip")
                    if c["scene"] == "revoked":
                        self.assertEqual(x["reads"], [])
                        self.assertNotIn("mcp", x)
                    if c["scene"] in ("revoked", "silent", "repeat", "missing"):
                        self.assertEqual([k for k, _ in x["frames"]], ["blank"])

    def test_rejected_visible_card(self):
        x = lane(case(self.doc["trials"][2], "short"), "spend")
        self.assertEqual(x["quote"], "ready")
        self.assertEqual(x["ack"], "insufficient")
        ts = x["frames"][1][1]
        self.assertEqual(ts[-1] - ts[0], 912)
        self.assertNotIn("proof", x)
        self.assertFalse(any(r["hit"] and r["visible"] < 1000 for r in self.rows))

    def test_checkout_and_dismissal_time(self):
        trials = self.doc["trials"]
        first, second = (case(d, "brief") for d in trials[4:])
        withheld = lane(first, "best")
        self.assertEqual(withheld["decision"], "ask")
        self.assertEqual(withheld["quote"], "hold")
        self.assertEqual(first["cut"] + 1700 - withheld["quoted"], 977)
        brief = lane(second, "best")
        self.assertEqual(brief["ack"], "insufficient")
        points = brief["frames"][1][1]
        self.assertEqual(points[-1] - points[0], 915)
        self.assertFalse(
            any(
                r["hit"]
                for r in self.rows
                if r["mode"] == "best" and r["scene"] in ("brief", "gap")
            )
        )
        self.assertEqual(
            sum(r["insufficient"] for r in self.rows if r["mode"] == "spend"), 2
        )

    def test_best_case_fixed_visits(self):
        trials = self.doc["trials"]
        self.assertEqual(
            [lab.ceiling(trials, extra=False, attempts=n) for n in (1, 2, 3)],
            [8, 10, 10],
        )
        self.assertEqual(
            [lab.ceiling(trials, extra=True, attempts=n) for n in (1, 2, 3)],
            [8, 12, 14],
        )
        with self.assertRaises(ValueError):
            lab.ceiling(trials, extra=True, attempts=0)
        # The three disjoint eligible intervals each require a separate visit.
        for trial in trials[2:]:
            starts = [
                case(trial, s)["published"] - case(trial, s)["cut"]
                for s in ("brief", "gap", "tail")
            ]
            self.assertLess(starts[0], 700)
            self.assertTrue(700 < starts[1] < 2100 < starts[2] < 4000)

    def inconsistent(self, trial, scene, op):
        doc = copy.deepcopy(self.doc)
        current = doc["trials"][trial]
        op(case(current, scene))
        # Recompute the integrity digest to exercise the semantic checks.
        doc["raw"][trial] = lab.base.raw_hashes(current)
        with self.assertRaises(ValueError):
            lab.audit(doc)

    def test_reject_backdated_publication(self):
        self.inconsistent(0, "overdue", lambda c: c.update(published=c["cut"] + 750))

    def test_reject_other_schedule(self):
        def move(c):
            lane(c, "middle")["reads"][1][0] = c["cut"] + 1550

        self.inconsistent(0, "overdue", move)

    def test_reject_ghost_signal(self):
        self.inconsistent(0, "missing", lambda c: lane(c, "marked").update(mcp=[1, 1]))

    def test_reject_substituted_evidence(self):
        self.inconsistent(
            0, "short", lambda c: c["pages"].update(text=c["pages"]["html"])
        )

    def test_reject_silent_cart_change(self):
        self.inconsistent(
            0,
            "silent",
            lambda c: lane(c, "text")["guest"].update(cart=[201, 96000, 4000, 100000]),
        )

    def test_reject_false_confirmation(self):
        self.inconsistent(
            2, "short", lambda c: lane(c, "spend").update(ack="confirmed")
        )

    def test_reject_omitted_silence(self):
        self.inconsistent(0, "revoked", lambda c: c["lanes"].pop())

    def test_reject_duplicate_receipt(self):
        self.inconsistent(
            0, "early", lambda c: lane(c, "back").update(duplicate="ready")
        )

    def test_reject_wrong_card_and_times(self):
        self.inconsistent(
            0, "early", lambda c: lane(c, "front")["card"].update(total=100001)
        )

        def scramble(c):
            t = lane(c, "text")["frames"][1][1]
            t[1] = t[0]

        self.inconsistent(0, "early", scramble)


if __name__ == "__main__":
    unittest.main()
