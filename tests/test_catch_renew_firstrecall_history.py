"""Validate the source cross-checks and enumerate all 7-edition reachability traces."""

import itertools
import unittest
from collections import Counter

from optional import catch_renew_firstrecall_history as study

src, replay, gap = study.src, study.replay, study.gap
BITS = tuple(itertools.product([False, True], repeat=7))


class Source(unittest.TestCase):
    def test_frozen(self):
        out = study.check()
        self.assertEqual(out["all"]["alerts"], 161988)
        self.assertEqual(out["all"]["policies"]["resume"]["checks"], 49839)
        self.assertEqual(out["all"]["policies"]["lostProbe"]["wrongTail"], 0)
        self.assertEqual(out["all"]["policies"]["lostPause"]["lost"], 138812)
        self.assertEqual(out["duration"]["days"], 1841280)
        self.assertEqual(out["byMarket"]["colesLate-205"]["alerts"], 0)

    def test_nonmonotone(self):
        offer = src.prior.Offer(5000, 5000, 5300, False)
        lines = [[3000, 2999, 3000, 1000], [2000, 2000, 2100, 1000]]
        pulses = [[0] * 5 for _ in range(3)]
        self.assertEqual(src.follow(lines, 0, offer, 3, pulses), "BSV")
        self.assertEqual(pulses, [[1, 1, 1, 1, 1], [2, 1, 1, 0, 0], [2, 1, 1, 1, 0]])

    def test_missing_and_off(self):
        offer = src.prior.Offer(5000, 5000, 5000, False)
        lines = [[3000, -2, 0, 3000], [2000, -1, 2000, 2000]]
        pulses = [[0] * 5 for _ in range(3)]
        self.assertEqual(src.follow(lines, 0, offer, 3, pulses), "OUV")
        self.assertEqual([s[3] for s in pulses], [1, 0, 1])

    def test_basket_change_without_total(self):
        offer = src.prior.Offer(5000, 5000, 5000, False)
        pulses = [[0] * 5]
        self.assertEqual(
            src.follow([[3000, 1000], [2000, 4000]], 0, offer, 1, pulses), "V"
        )
        self.assertEqual(pulses, [[2, 1, 0, 0, 0]])

    def test_private_budget_does_not_alter_pulses(self):
        results = []
        for b in (5000, 6000):
            pulses = [[0] * 5]
            offer = src.prior.Offer(5000, 5000, b, False)
            result = src.follow([[5000, 5700]], 0, offer, 1, pulses)
            results.append((result, pulses))
        self.assertEqual([r[0] for r in results], ["B", "S"])
        self.assertEqual(results[0][1], results[1][1])

    def test_paths(self):
        self.assertEqual(len(BITS), 128)
        self.assertEqual(len(src.STATES), 5)
        with self.assertRaises(ValueError):
            replay.evaluate("QQQQQQQ")

    def test_injected_signal(self):
        row = {
            "reasons": [0, 1, 0, 0],
            "patterns": {"VB": 1},
            "signals": [[0, 0, 0, 0, 0], [1, 1, 1, 0, 0]],
        }
        with self.assertRaises(ValueError):
            study.reconcile(row, 2, {})
        row["signals"][-1][3] = 1
        dest = {"reasons": [], "paths": Counter(), "cheaper": 0}
        study.reconcile(row, 2, dest)
        self.assertEqual(dest["paths"], {"VB": 1})

    def test_bad_plan(self):
        raw = study.frozen()
        raw["sources"]["plan"] = "revised"
        with self.assertRaises(ValueError):
            study.summarize(raw)

    def test_earlier_reference(self):
        raw = study.frozen()
        row = next(iter(raw["markets"].values()))["stores"]
        first = next(iter(row.values()))[0]["2"]
        first["reasons"][0] += 1
        with self.assertRaises(ValueError):
            study.summarize(raw)


class Display(unittest.TestCase):
    def test_recoveries(self):
        for bits in BITS:
            mask, spent, times = replay.policy("resume", bits)
            self.assertEqual(mask, bits)
            count = sum(a != b for a, b in itertools.pairwise((True,) + bits))
            self.assertEqual(spent, count // 2)
            self.assertEqual(times, count)
            self.assertEqual(replay.policy("edge", bits), (bits, count, count))
            self.assertEqual(replay.policy("every", bits), (bits, 7, count))
            self.assertEqual(replay.policy("sender", bits), (bits, 0, count))

    def test_resume_lower_bound(self):
        # A hidden -> shown transition can only be made on a checked edition.
        for bits in BITS:
            _, best, _ = replay.policy("resume", bits)
            need = [
                i
                for i, (a, b) in enumerate(itertools.pairwise((True,) + bits))
                if b and not a
            ]
            legal = [sum(p) for p in BITS if all(p[i] for i in need)]
            self.assertEqual(best, min(legal))

    def test_known_gap(self):
        for mask in BITS:
            hold = replay.policy("lostFrame", mask)
            self.assertEqual(hold, replay.policy("lostProbe", mask))
            self.assertEqual(hold[0], mask[:2] + (mask[1],) * 2 + mask[4:])
            pause = replay.policy("lostPause", mask)
            self.assertEqual(pause[0], mask[:2] + (False,) * 2 + mask[4:])

    def test_periods(self):
        for mask in BITS:
            for k in (2, 3):
                actual, check, _ = replay.policy(f"poll{k}", mask)
                expected = tuple(((True,) + mask)[i // k * k] for i in range(1, 8))
                self.assertEqual((actual, check), (expected, 7 // k))

    def test_prefix_independent(self):
        for mode in replay.MODES:
            for mask in BITS:
                for k in range(7):
                    self.assertEqual(
                        replay.policy(mode, mask[:k])[0],
                        replay.policy(mode, mask)[0][:k],
                    )

    def test_sticky_after_vanished_pulse(self):
        mask = (True, True, False, False, False, False, False)
        self.assertTrue(all(replay.policy("lostEdge", mask)[0]))
        self.assertEqual(replay.policy("lostProbe", mask)[0][-3:], (False,) * 3)

    def test_expansion(self):
        for p in map("".join, itertools.product("VSOU", repeat=7)):
            bits = tuple(x == "V" for x in p)
            for name, v in replay.evaluate(p).items():
                trace, checks, changes = replay.actions(bits)[name]
                shown = [c for c, a in zip(p, trace, strict=True) if a]
                wrong = sum(k in "SBO" for k in shown)
                self.assertEqual(
                    v[:5],
                    (
                        checks,
                        wrong,
                        shown.count("U"),
                        p.count("V") - shown.count("V"),
                        changes,
                    ),
                )

    def test_duration(self):
        sample = replay.Sample()
        sample.append(
            {"patterns": {"VVVVVVB": 1}, "signals": [[0] * 5] * 6 + [[1, 1, 1, 1, 0]]},
            2,
        )
        report = sample.days()
        self.assertEqual(report["days"], 14)
        self.assertEqual(report["prior"]["keep"]["wrong"], 0)
        self.assertEqual(report["current"]["keep"]["wrong"], 2)


class Backup(unittest.TestCase):
    def test_cuts(self):
        for key, span in gap.GAPS.items():
            for bits in BITS:
                r = gap.direct(bits, key)
                self.assertEqual(r["all"][0], len(span))
                self.assertEqual(r["all"][2], 0)
                self.assertEqual(r["none"][2], sum(bits[i - 1] for i in span))
                self.assertLessEqual(r["sweep"][2], r["visible"][2])
                self.assertGreaterEqual(r["sweep"][0], r["visible"][0])
                if key != "lag":
                    i = span[0] - 1
                    state = bits[i - 1] if i else True
                    self.assertEqual(r["latest"][0], int(state) * 2)
                    self.assertEqual(r["sweep"][2], int(not state and bits[i]))

    def test_quota(self):
        self.assertEqual(gap.quota({2: [4, 4], 1: [2, 0], 0: [2, 1]}, 5), 2)
        self.assertEqual(gap.quota({0: [8, 6]}, 4), 3)
        self.assertEqual(gap.quota({}, 0), 0)

    def test_fixed_equal_ties(self):
        rows = gap.groups({"VVVVVVV": 2, "VBVVVVV": 1, "VUBBBBB": 2})
        for step in range(1, 8):
            _, _, quota, r = gap.fixed(rows, step, 0)
            self.assertEqual(r["recent"], r["distance"])
            self.assertEqual(r["distance"], r["random"])
            self.assertEqual(quota, 2)

    def test_no_lookahead(self):
        before = gap.groups({"VVBVVVV": 2, "VVVBBBB": 1})
        after = gap.groups({"VVBBOUU": 2, "VVVVOUU": 1})
        for j in range(1, 4):
            self.assertEqual(gap.fixed(before, j, j - 1), gap.fixed(after, j, j - 1))

    def test_quota_enumerate(self):
        paths = [
            (True, False),
            (False, True),
            (False, True),
            (True, True),
            (True, True),
            (True, False),
        ]
        hits = []
        for p in itertools.permutations(paths):
            ordered = sorted(p, key=lambda row: not row[0])
            hits.append(sum(row[1] for row in ordered[:3]))
        mean = gap.fixed(Counter(paths), 2, 1)[3]
        self.assertEqual(mean["recent"], sum(hits) / len(hits))
        self.assertEqual(mean["oracle"], 3)
