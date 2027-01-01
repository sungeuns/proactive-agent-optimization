"""Check JSON billing and the overlapping retry schedules by direct simulation."""

import copy
import random
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_firstlist_cost as model

sim = model.sim


class FileTests(unittest.TestCase):
    def test_json(self):
        self.assertEqual(sim.body(65), b'{"run":"0123456789abcdef","end":65}')
        self.assertEqual(
            sim.body(65, [42, 42, 1]),
            b'{"run":"0123456789abcdef","end":65,"ids":[42,42,1]}',
        )
        self.assertEqual(
            sim.body(0, []), b'{"run":"0123456789abcdef","end":0,"ids":[]}'
        )

    def test_exact_boundaries_and_deleted_pages(self):
        book = sim.Book()
        for i in range(4096):
            book.add(i + 1)
        self.assertEqual(book.fetch(0)[0], 64)
        self.assertEqual(book.fetch(4032, inline=64), (0, 0, False))
        book.add(1)
        self.assertEqual(book.fetch(63), (0, 0, True))
        self.assertEqual(book.fetch(63, inline=64), (0, 0, True))
        self.assertEqual(book.fetch(64)[0], 64)
        self.assertEqual(book.fetch(64, inline=64)[0], 63)
        self.assertEqual(book.fetch(4096), (1, len(sim.body(4097, [1])), False))
        self.assertEqual(book.fetch(4097), (0, 0, False))
        with self.assertRaises(ValueError):
            book.fetch(4098)

    def test_random_file_sizes(self):
        rand = random.Random(357)
        book = sim.Book()
        ids = []
        for _ in range(150):
            for _ in range(rand.randrange(70)):
                n = rand.randrange(1, 999999)
                book.add(n)
                ids.append(n)
            cursor = rand.randrange(len(ids) + 1)
            inline = rand.choice([0, 1, 2, 16, 64])
            parts = {j // 64 for j in range(cursor, len(ids) - inline)}
            size = 0
            for j in parts:
                stop = min(len(ids), 64 * (j + 1))
                size += len(sim.body(stop, ids[64 * j : stop]))
            dropped = any(j < (len(ids) - 1) // 64 - 63 for j in parts)
            expected = (0, 0, True) if dropped else (len(parts), size, False)
            self.assertEqual(book.fetch(cursor, inline=inline), expected)

    def test_seller_and_reader_count_different_things(self):
        events = [
            (0, "interest", 1, 1, 0),
            (1, "down", 1, 0, 0),
            (1, "target", 1, 11, 20),
            (19, "up", 1, 0, 0),
        ]
        result = sim.replay(events, 10, 20)
        self.assertEqual(result["seller"]["records"], 2)
        self.assertEqual(result["audit"]["polledEvents"], 1)
        self.assertEqual(result["hits"]["short0"], 1)
        self.assertEqual(result["hits"]["short1"], 0)
        self.assertEqual(result["faults"]["wrongRunPage"][1]["unrecoveredAtEnd"], 1)
        self.assertEqual(result["faults"]["wrongRunPage"][1]["long0"], 0)


class ReplayTests(unittest.TestCase):
    def test_duplicate_ids_count_as_events(self):
        events = [
            (0, "interest", 1, 1, 0),
            (1, "down", 1, 0, 0),
            (1, "target", 1, 12, 20),
        ]
        events.extend([(2, "up", 2, 0, 0)] * 64)
        first = sim.replay(events, 10, 20)
        self.assertEqual(first["unsafeLoss"]["short0"], 1)
        self.assertEqual(first["traffic"]["unsafeTail"]["productReads"], 0)
        self.assertEqual(first["traffic"]["tailFull"]["fullRepairs"], 1)
        self.assertEqual(first["traffic"]["headPages"]["pages"], 2)
        self.assertEqual(first["traffic"]["tailPages"]["pages"], 1)
        events.append((3, "down", 1, 0, 0))
        second = sim.replay(events, 10, 20)
        self.assertEqual(second["unsafeLoss"], {})
        self.assertEqual(second["traffic"]["unsafeTail"]["productReads"], 1)
        self.assertEqual(first["audit"]["unique"], second["audit"]["unique"])

    def test_100_per_request_and_no_truth_input(self):
        events = [(0, "interest", i, 1, 0) for i in range(1, 102)]
        events.extend((1, "down", i, 0, 0) for i in range(1, 102))
        got = sim.replay(events, 10, 20)
        self.assertEqual(got["traffic"]["headPages"]["priceRequests"], 2)
        self.assertEqual(got["traffic"]["headPages"]["productReads"], 101)
        with_truth = sim.replay([*events, (1, "target", 7, 19, 20)], 10, 20)
        self.assertEqual(got["traffic"], with_truth["traffic"])
        self.assertEqual(got["seller"], with_truth["seller"])

    def test_recovery_rechecks_active_interest(self):
        events = [
            (0, "interest", 1, 1, 0),
            (1, "down", 1, 0, 0),
            (1, "target", 1, 12, 12),
            (12, "interest", 1, -1, 0),
            (13, "interest", 2, 1, 0),
            (13, "down", 2, 0, 0),
            (13, "target", 2, 22, 25),
        ]
        d = sim.replay(events, 10, 30)
        lost = d["faults"]["lostHead"][1]
        self.assertEqual(lost["productReads"], 1)
        self.assertEqual(lost["short0"], 1)
        self.assertEqual(lost["short3"], 0)
        self.assertEqual(d["faults"]["badPrice"][1]["productReads"], 2)

    def test_hourly_gap_full_recovery(self):
        events = [(0, "interest", 1, 1, 0), (0, "interest", 2, 1, 0)] + [
            (1, "up", 1, 0, 0)
        ] * 4097
        got = sim.replay(events, 3600, 7200)
        normal = got["traffic"]["headPages"]
        self.assertEqual(
            (normal["pages"], normal["productReads"], normal["fullRepairs"]), (0, 2, 1)
        )
        self.assertEqual(got["faults"]["wrongRunPage"][1]["held"], 0)
        row = got["reconnectHours"]["1"]
        self.assertEqual(
            (row["peakPagesNeeded"], row["fullRepairs"], row["idealReads"]), (65, 1, 1)
        )

    def test_faults_match_direct_replay_in_all_phases(self):
        rng = random.Random(2357)
        active = set(range(1, 135))
        events = [(0, "interest", x, 1, 0) for x in sorted(active)]
        rounds = []
        for tick in range(61):
            rows = (
                []
                if tick % 4 == 0
                else [
                    rng.randrange(1, 301)
                    for _ in range(rng.choice([1, 2, 63, 64, 99, 350]))
                ]
            )
            events.extend((tick, "up", x, 0, 0) for x in rows)
            rounds.append(rows)
        d = sim.replay(events, 1, len(rounds))
        for case, phases in d["faults"].items():
            for phase, got in enumerate(phases):
                ids = []
                old = calls = reads = payload = 0
                for i, items in enumerate(rounds):
                    failed = i % 10 == phase
                    last = len(ids)
                    ids.extend(items)
                    calls += 1
                    if failed and case == "lostHead":
                        continue
                    if failed and case == "staleHead":
                        payload += len(sim.body(last))
                        continue
                    payload += len(sim.body(len(ids)))
                    for page in sorted({x // 64 for x in range(old, len(ids))}):
                        calls += 1
                        stop = min(len(ids), 64 * (page + 1))
                        payload += len(sim.body(stop, ids[page * 64 : stop]))
                    if failed and case == "wrongRunPage":
                        continue
                    n = len(active.intersection(ids[old:]))
                    calls += (n + 99) // 100
                    reads += n
                    if not (failed and case == "badPrice" and n):
                        old = len(ids)
                self.assertEqual(got["requests"], calls, (case, phase))
                self.assertEqual(got["productReads"], reads, (case, phase))
                self.assertEqual(
                    got["bytesAt32"], 32 * calls + 12 * reads + payload, (case, phase)
                )

    def test_pressure_matches_normal_replay_if_every_row_signals(self):
        events = [(0, "interest", x, 1, 0) for x in range(1, 151)]
        rng = random.Random(357)
        for tick in range(31):
            for _ in range(rng.choice([0, 1, 65, 120, 128])):
                events.append((tick, "down", rng.randrange(1, 251), 0, 0))
        rows = sim.replay(events, 1, 30)["traffic"]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.tsv"
            path.write_text(
                "".join(
                    f"{t} {('+' if kind == 'interest' else 'P')} {item} 0 0\n"
                    for t, kind, item, x, y in events
                )
            )
            pressure = model.pressure.replay(path, 1, 30)
        for k, row in pressure["pooled"].items():
            self.assertEqual(
                row, {**sim.cost(rows[k]), "fullRepairs": rows[k]["fullRepairs"]}
            )

    def test_frozen_reference_and_consistency(self):
        data = copy.deepcopy(model.frozen())
        data["observations"]["150"]["traffic"]["headPages"]["priceRequests"] += 1
        rebuilt = model.assemble(data["observations"], data["pressure"])
        with self.assertRaises(ValueError):
            model.validate(rebuilt)


if __name__ == "__main__":
    unittest.main()
