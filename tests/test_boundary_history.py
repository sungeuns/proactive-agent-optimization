"""Offline controls for the archived price scan experiment."""

import hashlib
import json
import unittest
from collections import Counter
from itertools import product

from optional import boundary_history as history


class HistoryTests(unittest.TestCase):
    def test_registration_and_no_retroactive_read(self):
        times = [(0, 60), (3600, 4000), (86460, 86520), (2 * 86400, 2 * 86400 + 1)]
        choices = history.policies(times, (3600, 2 * 86400))
        self.assertEqual(choices["fixed24"], [0, 2])
        self.assertEqual(choices["calendar"], [0, 1, 3])
        self.assertEqual(choices["cap24"], [0, 1, 3])
        self.assertEqual(choices["delayed24"], [0, 2, 3])
        self.assertEqual(choices["union24"], [0, 1, 2, 3])
        for i in range(1, len(times)):
            for key, reads in history.policies(times[:i], (3600, 2 * 86400)).items():
                self.assertEqual(reads, [r for r in choices[key] if r < i])

    def test_market_packing_unknowns_and_eligibility(self):
        keys = [i * 8 for i in range(1, 102)] + [9]
        scans = [dict.fromkeys(keys, 100), {9: 81, 17: 50}, {9: 80, 8: 79}]
        patterns, info = history.opportunities(scans, 20)
        self.assertEqual(
            info, {"missing": [101, 100], "preceded_by_gap": 1, "prior_gap": 1}
        )
        result = history.score([0, 1, 2], patterns)
        self.assertEqual(result["on_time"], 2)
        self.assertEqual(result["requests"], {"1": 306, "20": 21, "100": 9, "0": 6})

    def test_all_short_paths_against_direct_simulation(self):
        # Four possible follow-up scans, each qualifying, nonqualifying or unknown.
        paths = list(product((80, 81, None), repeat=4))
        scans = [dict.fromkeys(range(8, len(paths) + 8), 100)]
        scans.extend(
            {k: p[t] for k, p in enumerate(paths, 8) if p[t] is not None}
            for t in range(4)
        )
        patterns, _ = history.opportunities(scans, 20)
        for read in product((False, True), repeat=4):
            chosen = [0] + [i for i, yes in enumerate(read, 1) if yes]
            expected = Counter()
            pending = set(scans[0])
            for t in chosen:
                outstanding = Counter(k % 8 for k in pending)
                for w in history.WIDTHS:
                    expected[w] += sum(
                        1 + (n - 1) // (w or n) for n in outstanding.values()
                    )
                pending.difference_update(
                    k for k, price in scans[t].items() if price == 80
                )
            for path in paths:
                if 80 not in path:
                    continue
                first = path.index(80)
                if read[first]:
                    expected["on_time"] += 1
                    continue
                later = [
                    p for p, yes in zip(path[first:], read[first:], strict=True) if yes
                ]
                expected["late" if 80 in later else "missed"] += 1
                state = (
                    {80: "eligible", 81: "above", None: "unknown"}[later[0]]
                    if later
                    else "no_read"
                )
                expected[state] += 1
            result = history.score(chosen, patterns)
            for k in ("on_time", "late", "missed"):
                self.assertEqual(result[k], expected[k])
            self.assertEqual(result["next"], {k: expected[k] for k in history.NEXT})
            self.assertEqual(
                result["requests"], {str(w): expected[w] for w in history.WIDTHS}
            )

    def test_hour_cost_cap_and_fallback(self):
        def arm(hits, cost):
            return {"on_time": hits, "requests": {"100": cost}}

        arms = {f"utc{i}": arm(40, 3) for i in range(24)}
        arms.update(cap24=arm(50, 2), utc8=arm(35, 2), utc13=arm(35, 2))
        self.assertEqual(
            history.select_hour(arms),
            {"hour": 8, "within_cap": True, "posthoc_unrestricted_hour": 0},
        )
        arms["cap24"] = arm(50, 1)
        self.assertEqual(
            history.select_hour(arms),
            {"hour": 8, "within_cap": False, "posthoc_unrestricted_hour": 0},
        )

    def test_frozen_report(self):
        raw = history.REPORT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "dedf22635cba3074dfd06a443d3c639034be2e927c693999295b2bf695ffdd1e",
        )
        data = json.loads(raw)
        history.verify(data)
        self.assertEqual(
            data["fixed_control"],
            {"hour": 12, "within_cap": True, "posthoc_unrestricted_hour": 15},
        )
        panels = data["panels"]
        self.assertEqual(sum(sum(p["registrations"]) for p in panels.values()), 610605)
        winter = panels["winter"]["cuts"]["20"]["arms"]
        self.assertEqual(winter["cap24"]["on_time"], 163066)
        self.assertEqual(winter["fixed24"]["missed"] - winter["cap24"]["missed"], 8)
        bf = panels["black_friday"]["cuts"]["20"]["arms"]
        self.assertEqual(
            bf["cap24"]["next"]["above"] - bf["union24"]["next"]["above"], 177
        )
        winter["cap24"]["requests"]["100"] -= 1
        with self.assertRaises(ValueError):
            history.verify(data)


if __name__ == "__main__":
    unittest.main()
