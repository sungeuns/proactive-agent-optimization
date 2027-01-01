"""Offline checks of the recorded experiment and independent catalog replays."""

import random
import unittest
from collections import Counter
from copy import deepcopy
from itertools import product
from unittest.mock import Mock, patch

from optional import lantern_latch_pulse_pace_field as field
from tools import lantern_latch_pulse_pool as pool
from tools.lantern_latch_pulse_pace import Router

TICKS = range(6, 26)


def intervals(block, caps):
    """Inclusive observed runs, indexed by product and first affordable tick."""
    spans = {}
    for i, (row, cap) in enumerate(zip(block, caps, strict=True)):
        if cap is None:
            continue
        for tick in TICKS:
            if row[tick - 2] > cap >= row[tick - 1]:
                stop = tick
                while stop < 25 and row[stop] <= cap:
                    stop += 1
                spans[i, tick] = stop
    return spans


def impaired(blocks, spans, mode):
    """Rank actual entries directly, independently of quota and hint decoding."""
    queues = {t: [] for t in TICKS}
    counts = []
    for i, block in enumerate(blocks):
        starts = Counter(start for _, start in spans[i])
        drops = [t for t in TICKS if any(row[t - 1] < row[t - 2] for row in block)]
        lost = drops[9::10] if mode == "lost" else [t for t in drops if t == 25]
        counts.append((len(drops), len(lost)))
        for t, n in starts.items():
            if t not in lost:
                queues[t + int(mode == "late")].append((i, n))
    when = [[] for _ in blocks]
    available = 4 * len(blocks)
    for t, waiting in queues.items():
        while available and waiting:
            choice = max(waiting, key=lambda x: (x[1], -len(when[x[0]]), -x[0]))
            waiting.remove(choice)
            when[choice[0]].append(t)
            available -= 1
    return when, counts


class AnalyticalReplay(unittest.TestCase):
    def assert_replay(self, block, caps, spans, frames, visits):
        # Rebuild from observed prices. Use the actual preceding read as anchor
        # instead of the field shortcut of annotating every row relative to 5.
        book = pool.Book(10, 4, "shared")
        prior = 5
        found = set()
        expected = Counter()
        for t, prices in enumerate(zip(*block, strict=True), 1):
            book.push(prices)
            if t not in visits:
                continue
            expected["bytes"] += len(pool.p.encode(book.records()))
            for (i, start), stop in spans.items():
                if prior < start <= t <= stop:
                    expected["possible"] += 1
                    expected["current"] += block[i][prior - 1] > caps[i]
                    if book.query(i, caps[i], prior) == start:
                        found.add((i, start))
                        expected["last"] += start > 20
                        expected["early"] += start == t
            prior = t
        n = len(visits)
        expected.update(
            reads=n,
            fewer=int(n < 4),
            more=int(n > 4),
            zero=int(n == 0),
            found=len(found),
            missed=len(spans) - len(found),
        )
        self.assertEqual(
            field.noted(block, caps, set(spans), frames, visits), (found, expected)
        )

    def test_schedules_and_answers_against_streaming_reads(self):
        rng = random.Random(809)
        blocks = [
            [
                [100] + [rng.choice((87, 95, 96, 100, 140)) for _ in range(24)]
                for _ in range(10)
            ]
            for _ in range(3)
        ]
        blocks += [[[100] * 5 + list(range(95, 75, -1))] * 10, [[100] * 25] * 10]
        packets = [field.wires(block) for block in blocks]
        initials = [packet[0] for packet in packets]
        for width in (1, 10):
            caps = [[95] * width + [None] * (10 - width) for _ in blocks]
            spans = [intervals(b, c) for b, c in zip(blocks, caps, strict=True)]
            frames = []
            for block, wire, cap, runs in zip(
                blocks, packets, caps, spans, strict=True
            ):
                episodes, data = field.annotate(block, wire, cap)
                self.assertEqual(episodes, set(runs))
                frames.append(data)
            for arm, (rule, mode) in field.ARMS.items():
                times = {"periodic": (10, 15, 20, 25), "trained": (9, 15, 20, 25)}.get(
                    arm, ()
                )
                visits, counts = field.schedule(packets, frames, rule, mode, times)
                if mode in ("lost", "late"):
                    reference, signals = impaired(blocks, spans, mode)
                    self.assertEqual(
                        [(c["signals"], c["discarded"]) for c in counts], signals
                    )
                elif mode is None:
                    reference = [list(times)] * len(blocks)
                else:
                    router = Router(initials, caps, mode, 20, 4, rule, start=5)
                    reference = [[] for _ in blocks]
                    for t in TICKS:
                        for i in router.receive(t, [p[2][mode][t] for p in packets]):
                            reference[i].append(t)
                with self.subTest(width=width, arm=arm):
                    self.assertEqual(visits, reference)
                    for i, when in enumerate(visits):
                        signal = "range" if mode in ("late", "lost") else mode
                        cost = (
                            sum(map(len, packets[i][2][signal].values()))
                            if signal
                            else 0
                        )
                        self.assertEqual(counts[i]["hint_bytes"], cost)
                        self.assert_replay(
                            blocks[i], caps[i], spans[i], frames[i], when
                        )

    def evaluate(self, blocks, sample="all"):
        result = field.blank()
        field.assess(
            result, blocks, list(map(field.wires, blocks)), (9, 15, 20, 25), sample
        )
        return result

    def test_existing_or_unwatched_declines_are_not_new_entries(self):
        result = self.evaluate(
            [[[100] * 4 + [95] * 21] + [[100] * 5 + [70] * 20] * 9], "one"
        )
        self.assertEqual(result["episodes"], 0)
        self.assertEqual(result["arms"]["pool_bell"]["reads"], 1)
        self.assertEqual(result["arms"]["pool_range"]["reads"], 0)
        for arm in result["arms"].values():
            self.assertEqual(arm["found"], 0)

    def test_early_singletons_can_consume_the_pool_before_a_bigger_entry(self):
        noisy = [100] * 5 + [95, 100] * 4 + [100] * 12
        result = self.evaluate([[noisy] + [[100] * 24 + [95]] * 9])
        self.assertEqual(result["episodes"], 13)
        self.assertEqual(result["pooled_oracle"], 12)
        arms = result["arms"]
        self.assertEqual(arms["periodic"]["found"], 10)
        self.assertEqual(arms["pool_range"]["found"], 4)
        self.assertEqual(arms["pool_range"]["lost"], 9)
        self.assertEqual(arms["late"]["found"], 0)
        self.assertEqual(arms["late"]["discarded"], 1)

    def test_exact_start_can_be_unknown_despite_current_affordability(self):
        result = self.evaluate([[[100] * 5 + list(range(95, 75, -1))] * 10])
        periodic = result["arms"]["periodic"]
        self.assertEqual(
            (periodic["possible"], periodic["current"], periodic["found"]), (10, 10, 0)
        )
        self.assertEqual(result["arms"]["pool_range"]["found"], 10)

    def test_pool_bound_against_all_small_allocations(self):
        curves = [(0, 6, 9, 12, 14, 15, 16), (0, 8, 9), (0, 2, 4, 6, 8, 10, 12, 14)]
        best = max(
            sum(curve[n] for curve, n in zip(curves, allocation, strict=True))
            for allocation in product(*(range(len(c)) for c in curves))
            if sum(allocation) <= 12
        )
        self.assertEqual(field.pooled_bound(curves), best)


class RecordedResults(unittest.TestCase):
    def test_saved_panels_and_primary_verdict_without_raw_inputs(self):
        with patch.object(field, "groups", side_effect=AssertionError):
            doc = field.read()
        self.assertEqual(
            (doc["trained"], doc["training_hits"]), ([9, 15, 20, 25], 8369)
        )
        for name, values in {
            "feb": (2317, 10345, 8099, 8369, 9924),
            "sep": (1742, 10021, 6941, 6759, 8815),
            "mar": (3165, 15396, 12094, 12333, 14696),
            "may": (1598, 7913, 5131, 5427, 7428),
        }.items():
            panel = doc["panels"][name]
            row = panel["results"]["all"]
            actual = (
                panel["support"]["groups"],
                row["episodes"],
                *(
                    row["arms"][k]["found"]
                    for k in ("periodic", "trained", "pool_range")
                ),
            )
            self.assertEqual(actual, values)
        self.assertEqual(
            field.verdict(doc),
            {"baseline": 5549, "missed": 1185, "ten": False, "hundred": False},
        )
        result = field.totals(doc)
        self.assertEqual(
            (result["oracle"], result["pooled_oracle"], result["final_quarter"]),
            (22383, 23279, 6506),
        )
        arms = result["arms"]
        self.assertEqual(
            [
                arms["pool_range"][key]
                for key in (
                    "reads",
                    "max_reads",
                    "fewer",
                    "more",
                    "zero",
                    "bytes",
                    "signals",
                    "hint_bytes",
                    "won",
                    "lost",
                    "better",
                    "worse",
                    "last",
                    "current",
                    "wrong",
                )
            ],
            [
                16844,
                15,
                2581,
                1420,
                193,
                3430841,
                34647,
                386934,
                5775,
                876,
                2331,
                216,
                5454,
                18499,
                0,
            ],
        )
        self.assertEqual(
            (arms["lost"]["discarded"], arms["late"]["discarded"]), (1327, 1476)
        )
        for sample, values in {
            "all": (23309, 6084, 5549, 1185, 1436, 4186),
            "one": (2114, 690, 647, 0, 77, 416),
            "low": (19990, 5297, 4793, 476, 868, 3347),
            "high": (24467, 6188, 5671, 1603, 1766, 4520),
        }.items():
            row = field.totals(doc, sample=sample)
            self.assertEqual(
                (
                    row["episodes"],
                    *(
                        row["arms"][k]["missed"]
                        for k in ("periodic", "trained", "pool_range", "lost", "late")
                    ),
                ),
                values,
            )

    def test_reject_changed_bytes_plan_and_inconsistent_counts(self):
        doc = field.read()
        changed = deepcopy(doc)
        changed["training_hits"] += 1
        for raw in (
            field.q.canonical(changed),
            field.FILE.read_bytes() + b" ",
            b'{"a":1,"a":2}',
        ):
            source = Mock()
            source.read_bytes.return_value = raw
            with patch.object(field, "FILE", source), self.assertRaises(ValueError):
                field.read()
        plan = Mock()
        plan.read_bytes.return_value = field.PLAN.read_bytes() + b" "
        with patch.object(field, "PLAN", plan), self.assertRaises(ValueError):
            field.read()
        for key in ("found", "missed", "won", "wrong", "early", "signals"):
            changed = deepcopy(doc)
            changed["panels"]["mar"]["results"]["all"]["arms"]["pool_range"][key] += 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                field.check(changed)
