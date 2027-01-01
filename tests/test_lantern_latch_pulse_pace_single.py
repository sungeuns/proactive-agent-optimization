"""Independent rotating-watch schedules, traffic and frozen follow-up counts."""

import json
import unittest
from collections import Counter
from copy import deepcopy
from unittest.mock import Mock, patch

from optional import lantern_latch_pulse_pace_single as single

TICKS = range(6, 26)


def fixture(index, watched):
    rows = [[100] * 25 for _ in range(10)]
    rows[index % 10] = [100] * 5 + watched
    # This unwatched path generates a public message at every tick.
    rows[(index + 1) % 10] = [100] + [120] * 4 + list(range(119, 99, -1))
    return index, rows


def history_size(block, t):
    """Full suffix maxima for this fixture fit in 40 slots without eviction."""
    records = []
    for path in block:
        pairs = [
            [p, j + 1]
            for j, p in enumerate(path[:t])
            if p > max(path[j + 1 : t], default=0)
        ]
        records.append([0, pairs])
    if sum(len(r[1]) for r in records) > 40:
        raise ValueError("Fixture exceeded the protected history capacity")
    return len(json.dumps(records, separators=(",", ":")))


def truth(index, block):
    path = block[index % 10]
    starts = [t for t in TICKS if path[t - 2] > 95 >= path[t - 1]]
    ends = {t: next((k for k in range(t, 25) if path[k] > 95), 25) for t in starts}
    falls = [t for t in TICKS if path[t - 2] > path[t - 1]]
    # The width is ceil(100/12) = 9, so the occupied cap bucket is [90,98].
    events = {
        "bell": list(TICKS),
        "items": falls,
        "band": [t for t in falls if path[t - 1] <= 98 and path[t - 2] > 90],
        "range": starts,
        "late": [t + 1 for t in starts if t < 25],
        "lost": [t for t in starts if t not in (15, 25)],
    }
    visits = {"periodic": [10, 15, 20, 25], "trained": [9, 15, 20, 25]}
    for arm, hits in events.items():
        fill = [t for t in reversed(TICKS) if t not in hits]
        visits[arm] = sorted((hits + fill)[:4])
    coverage = {
        arm: {t for t in starts if any(t <= v <= ends[t] for v in times)}
        for arm, times in visits.items()
    }
    per_drop = {"items": 1, "band": 2, "range": 3, "lost": 3, "late": 3}
    result = {}
    baseline = coverage["periodic"]
    for arm, found in coverage.items():
        # Every index and price fits in one byte in this synthetic catalog.
        hint_bytes = 0
        if arm == "bell":
            hint_bytes = 40
        elif arm in per_drop:
            hint_bytes = 20 * 3 + per_drop[arm] * (20 + len(falls))
        result[arm] = Counter(
            found=len(found),
            missed=len(starts) - len(found),
            wrong=0,
            reads=4,
            signals=20 if arm in events else 0,
            bytes=sum(history_size(block, t) for t in visits[arm]),
            hint_bytes=hint_bytes,
            discarded={"lost": 2, "late": 1}.get(arm, 0),
            early=len(found.intersection(visits[arm])),
            worse=int(len(found) < len(baseline)),
            better=int(len(found) > len(baseline)),
            won=len(found - baseline),
            lost=len(baseline - found),
        )
    return len(starts), result


class RotatingWatch(unittest.TestCase):
    def test_selection_wrap_floor_and_pack_boundaries(self):
        block = [[101 + i] * 25 for i in range(10)]
        for index in (0, 1, 8, 9, 10, 19, 20, 31, 32, 33, 99, 100):
            actual = single.limits("single", index, block)
            self.assertEqual(
                [i for i, v in enumerate(actual) if v is not None], [index % 10]
            )
            self.assertEqual(actual[index % 10], (101 + index % 10) * 95 // 100)
        for sample, pct in (("all", 95), ("low", 90)):
            self.assertEqual(
                single.limits(sample, 32, block),
                tuple(p[0] * pct // 100 for p in block),
            )
        for sample, bad in (
            ("unknown", block),
            ("single", block[:-1]),
            ("single", block + block),
        ):
            with self.assertRaises(ValueError):
                single.limits(sample, 0, bad)

    def test_measure_rotates_before_date_grouping_and_resets_each_panel(self):
        def rows(start, stop):
            data = []
            for index in range(start, stop):
                block = [[100] * 25 for _ in range(10)]
                block[index % 10][-1] = 95
                data.extend(block)
            return data

        # One interleaved mask, an incomplete tail, and more than 32 peers.
        groups = {
            ("A", 1): rows(0, 9) + [[100] * 25],
            ("B", 2): rows(9, 10),
            ("C", 1): rows(10, 36),
        }
        with (
            patch.object(single.field.field.d, "daily", return_value=object()),
            patch.object(
                single.field.field.panel, "cohorts", return_value=({}, groups)
            ),
        ):
            evidence = single.measure()
        for panel in evidence["panels"].values():
            self.assertEqual(panel["support"]["groups"], 36)
            self.assertEqual(panel["results"]["single"]["episodes"], 36)
            self.assertEqual(panel["results"]["low"]["episodes"], 0)
            self.assertEqual(panel["results"]["all"]["arms"]["pool_range"]["reads"], 36)

    def test_four_local_reads_including_delayed_and_dropped_broadcasts(self):
        pack = [
            fixture(9, [95, 100] * 10),
            fixture(10, [110, 99, 97, 96, 99, 98, 105, 101, 98, 95] * 2),
            fixture(32, [100] * 19 + [95]),
            fixture(33, [100] * 20),
        ]
        packets = [single.field.wires(block) for _, block in pack]
        measured = single.blank("single")
        single.score(measured, "single", pack, packets)
        comparisons = [truth(i, b) for i, b in pack]
        self.assertEqual(measured["episodes"], sum(n for n, _ in comparisons))
        self.assertEqual(set(measured["arms"]), set(comparisons[0][1]))
        for arm, actual in measured["arms"].items():
            expected = Counter()
            for _, data in comparisons:
                expected.update(data[arm])
            with self.subTest(arm=arm):
                self.assertEqual(actual, dict(expected))

    def test_monthly_and_primary_counts_keep_sensitivity_runs_separate(self):
        doc = single.read()
        for name, expected in {
            "may25": (3717, 1618, 400, 409, 8),
            "mar26": (206, 144, 36, 32, 1),
        }.items():
            panel = doc["panels"][name]
            row = panel["results"]["single"]
            self.assertEqual(
                (
                    panel["support"]["groups"],
                    row["episodes"],
                    *(
                        row["arms"][arm]["missed"]
                        for arm in ("periodic", "trained", "range")
                    ),
                ),
                expected,
            )
        data = single.totals(doc)
        self.assertEqual(data["episodes"], 1762)
        order = (
            "periodic",
            "trained",
            "bell",
            "items",
            "band",
            "range",
            "late",
            "lost",
        )
        self.assertEqual(
            [data["arms"][a]["missed"] for a in order],
            [436, 441, 704, 78, 40, 9, 253, 28],
        )
        self.assertEqual(
            data["arms"]["range"],
            {
                "found": 1753,
                "missed": 9,
                "wrong": 0,
                "reads": 15692,
                "signals": 25691,
                "bytes": 3164205,
                "hint_bytes": 276074,
                "discarded": 0,
                "early": 1753,
                "worse": 0,
                "better": 341,
                "won": 434,
                "lost": 7,
            },
        )
        for sample, expected in (
            ("low", (15584, 4199, 4230, 2845, 465)),
            ("all", (18060, 4540, 4576, 3763, 971)),
        ):
            row = single.totals(doc, sample)
            self.assertEqual(
                (
                    row["episodes"],
                    *(
                        row["arms"][arm]["missed"]
                        for arm in ("periodic", "trained", "range", "pool_range")
                    ),
                ),
                expected,
            )

    def test_pin_plan_and_malformed_evidence(self):
        with patch.object(single.field.field.d, "daily", side_effect=AssertionError):
            doc = single.read()
        for raw in (
            single.FILE.read_bytes() + b" ",
            b'{"panels":{},"panels":{}}',
            b"{",
        ):
            source = Mock()
            source.read_bytes.return_value = raw
            with patch.object(single, "FILE", source), self.assertRaises(ValueError):
                single.read()
        plan = Mock()
        plan.read_bytes.return_value = single.PLAN.read_bytes() + b" "
        with patch.object(single, "PLAN", plan), self.assertRaises(ValueError):
            single.read()
        for arm, key in (
            ("range", "found"),
            ("trained", "wrong"),
            ("bell", "signals"),
            ("periodic", "hint_bytes"),
            ("late", "hint_bytes"),
            ("items", "reads"),
            ("band", "discarded"),
            ("lost", "won"),
        ):
            changed = deepcopy(doc)
            changed["panels"]["may25"]["results"]["single"]["arms"][arm][key] += 1
            with self.subTest(arm=arm, key=key), self.assertRaises(ValueError):
                single.check(changed)
