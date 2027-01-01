import json
import unittest
from collections import Counter

from optional import catch_renew_handoff as lab
from optional import catch_renew_handoff_sweep as sweep


class HandoffLab(unittest.TestCase):
    def test_published_rows(self):
        raw, report = lab.payload()
        self.assertEqual(lab.OUT.read_bytes(), report)
        self.assertEqual(lab.CSV.read_bytes(), raw)
        self.assertEqual(len(raw.splitlines()), 381)
        data = json.loads(report)
        self.assertEqual(len(data["cases"]), 38)
        for s in data["summary"].values():
            self.assertEqual(s["blocked"], {"revoked": 4, "cart": 4})
            self.assertEqual((s["positive"], s["negative"]), (56, 20))
            self.assertEqual(s["outcomes"]["quiet"], 20)
        self.assertEqual(
            [s["finalPostsPerFormat"] for s in data["summary"].values()],
            [38, 76, 50, 50, 54],
        )
        for leg in data["evaluation"].values():
            self.assertEqual((leg["expected"], leg["negative"]), (28, 10))
            self.assertEqual(sum(a["wrong"] for a in leg["routes"].values()), 0)

    def test_first_attempt_is_preserved(self):
        for mode in lab.PINS:
            rows = lab.audit(lab.read(mode), mode)
            reject = [r for r in rows if r["scene"] == "reject"]
            self.assertEqual(
                Counter(r["csv"].split(",")[7] for r in reject), {"503": 10}
            )
            self.assertEqual(sum(r["rescued503"] for r in reject), 8)
            for scene, success in (
                ("after_commit", {"always", "reopen", "guard"}),
                ("no_start_commit", {"always", "guard"}),
                ("all_commit", {"reopen", "guard"}),
                ("false_ack", {"always"}),
            ):
                self.assertEqual(
                    {r["method"] for r in rows if r["scene"] == scene and r["issued"]},
                    success,
                )

    def test_evidence_integrity(self):
        for scene, change in (
            ("normal", lambda c: c["packets"][0].update(commit=None)),
            ("normal", lambda c: c["packets"][0]["data"].update(prior=[0, 0, 0, 0])),
            ("normal", lambda c: c["drain"][0]["jobs"][0].__setitem__(1, 0)),
            ("normal", lambda c: c["tail"][0]["data"].update(sale_to=0)),
            ("normal", lambda c: c["expired"]["expired"].__setitem__(1, 1)),
            ("normal", lambda c: c["frames"][0][0].__setitem__(0, 0)),
            ("normal", lambda c: c["lanes"][0]["replay"].update(status="claimed")),
            ("stale", lambda c: c["drain"][0]["ack"].__setitem__(1, "RP-01.9")),
            ("stale", lambda c: c["drain"][0]["extra"].update(both=0)),
            ("no_start", lambda c: c["drain"][0]["guard"].__setitem__(1, 0)),
            ("after_commit", lambda c: c["scan"][2].update(reopen=None)),
            ("after_commit", lambda c: c["packets"][2].update(forward=True)),
            ("all_commit", lambda c: c["scan"].__setitem__(0, 1)),
            (
                "false_ack",
                lambda c: c["scan"][2].update(guard=c["packets"][-1]["data"]),
            ),
            ("withdraw", lambda c: c["lanes"][1].update(cart=None)),
            ("fee", lambda c: c["lanes"][2]["claim"].update(status="claimed")),
        ):
            with self.subTest(scene=scene):
                shop = lab.read("first")
                change(next(c for c in shop["runs"] if c["scene"] == scene))
                with self.assertRaises(ValueError):
                    lab.audit(shop, "first")

    def test_clock_ticks_against_enumeration(self):
        for period in range(1, 17):
            for phase in range(period):
                for start in range(1, 30, 3):
                    ticks = [t for t in range(start, 80) if t % period == phase]
                    self.assertEqual(sweep.next_tick(start, phase, period), ticks[0])
                    for end in (start, start + 1, start + 17):
                        self.assertEqual(
                            sweep.calls(start, end, phase, period),
                            sum(t < end for t in ticks),
                        )

    def test_deadline_is_exclusive(self):
        one = [((1, 12), [(2, 7, True), (3, 7, False)], 1)]
        self.assertEqual(sweep.assess(one, 1, 4, 1)["timelyCandidates"]["sum"], 0)
        self.assertEqual(sweep.assess(one, 1, 3, 1)["additionalCandidates"]["sum"], 1)

    def test_calendar(self):
        result = json.loads(sweep.OUT.read_bytes())
        data = result["studies"]["combined"]
        self.assertEqual(data["opportunities"], 28)
        for v in data["usingAllOffsets"]:
            self.assertEqual(v["queries"]["sum"], data["durationMs"])
            self.assertLessEqual(
                v["additionalCandidates"]["maximum"], data["bothMissed"]
            )
            self.assertLessEqual(
                v["additionalCandidates"]["sum"], v["timelyCandidates"]["sum"]
            )
            for key in ("additionalCandidates", "timelyCandidates", "queries"):
                total = sum(
                    next(
                        x[key]["sum"]
                        for x in result["studies"][m]["usingAllOffsets"]
                        if x["periodMs"] == v["periodMs"] and x["lagMs"] == v["lagMs"]
                    )
                    for m in lab.PINS
                )
                self.assertEqual(v[key]["sum"], total)
