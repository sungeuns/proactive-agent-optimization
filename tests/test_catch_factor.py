"""Replay real client evidence against the hourly shortcut, including unknown prices."""

import itertools
import unittest
from copy import deepcopy

from optional import catch_factor as f
from tools import lantern_latch_pulse_gap_window_overlap_run as client


def real_client(p, slots, mode):
    style = "run" if mode in ("three", "four") else mode
    width = {"html": 1, "json": 1, "three": 3, "four": 4}[mode]
    config = {
        "mode": style,
        "series": "Shop",
        "cap": 100,
        "sku": "Book",
        "stop": len(p) * 3600,
        "wait": True,
    }
    old = None
    found = set()
    unsupported = 0
    prev = 0
    first = short = 0
    for t in [1, *sorted(slots)]:
        tables = [
            (h * 3600, {"Book": p[h]} if p[h] else {})
            for h in range(max(1, t - width + 1), t + 1)
        ]
        body = client.publish(style, "Shop", tables)
        old, reply = client.decide(old, config, t * 3600, t * 3600, body)
        if reply["status"] == "review":
            if reply["total"] != p[t] or not 0 < p[t] <= 100:
                raise AssertionError("wrong delivered total")
            start = t
            while start > prev and 0 < p[start - 1] <= 100:
                start -= 1
            if start <= prev or p[start - 1] <= 100:
                unsupported += 1
            else:
                if start in found:
                    raise AssertionError("repeat")
                found.add(start)
                first += start == t
                short += start + 1 == len(p) or not 0 < p[start + 1] <= 100
        prev = t
    return found, unsupported, first, short


class Factor(unittest.TestCase):
    def test_shortcuts_agree_with_packets_and_client_state(self):
        patterns = {
            frozenset(x) for _, _, a, b in f.paths.scenarios(6) for x in (a, a | b)
        }
        for tail in itertools.product([0, 100, 120], repeat=5):
            p = [0, *tail]
            indexed = f.index([[(100, p)]], 6)
            for slots in patterns:
                results, identities = f.evaluate(indexed, slots)
                for mode in f.MODES:
                    expected = real_client(p, slots, mode)
                    ids = {indexed[0][i][0] for i in identities[mode]}
                    row = results[mode]
                    self.assertEqual(
                        (ids, row["unsupported"], row["first"], row["one_observation"]),
                        expected,
                        (p, slots, mode),
                    )

    def test_failure_modes_are_kept_separate(self):
        records = [
            [0, 120, 100, 100, 100],  # three loses old high
            [0, 100, 120, 100, 100],  # current loses middle high
            [0, 120, 0, 100, 100],  # unsupported
            [0, 0, 120, 100, 100],  # never activated
            [0, 120, 100, 120, 120],  # unreachable
        ]
        panel = f.aggregate([[(100, p) for p in records]], 5)
        row = panel["pairs"]["2_2_4"]
        self.assertEqual(panel["target"], 4)
        a = row["a"]
        self.assertEqual(
            [a["last_absent"], a["offline"], a["no_overlap_three"]], [1, 1, 2]
        )
        self.assertEqual(row["paired"]["a_html_three"], {"gained": 0, "lost": 1})
        self.assertEqual([a["html"]["unsupported"], a["three"]["unsupported"]], [1, 0])
        self.assertEqual([a[m]["valid"] for m in f.MODES], [1, 1, 0, 2])
        self.assertEqual([row["ab"][m]["valid"] for m in f.MODES], [4] * 4)
        self.assertEqual([row[k]["attempts"] for k in f.LINKS], [4, 6])

    def test_gaining_a_blank_receipt_can_postpone_the_next_review(self):
        p = [0, 120, 0, 120, 100]
        self.assertEqual(real_client(p, {4}, "four")[0], {4})
        self.assertEqual(real_client(p, {2, 4}, "four")[0], set())
        row = f.aggregate([[(100, p)]], 5)["pairs"]["2_2_3"]
        self.assertEqual(row["paired"]["four_a_ab"], {"gained": 0, "lost": 1})
        self.assertEqual(row["ab"]["last_absent"], 1)

    def test_pinned_totals_and_tampering(self):
        doc = f.read()
        for fields in [
            ("a", "three", "valid"),
            ("a", "html", "unsupported"),
            ("ab", "attempts"),
            ("paired", "four_a_ab", "lost"),
            ("ab", "four", "one_observation"),
        ]:
            changed = deepcopy(doc)
            row = changed["panels"]["2014"]["pairs"]["2_0_4"]
            for key in fields[:-1]:
                row = row[key]
            row[fields[-1]] += 1
            with self.assertRaises(ValueError):
                f.check(changed)
