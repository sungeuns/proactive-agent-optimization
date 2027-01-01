"""Independent small examples and exact cost checks for the relay replay."""

import itertools
import unittest
from collections import Counter

from optional import catch_renew_partition as p


class Partition(unittest.TestCase):
    def test_all_cutoffs(self):
        for prices in itertools.product((1, 2), repeat=3):
            for dates in itertools.product((1, 2, 3), repeat=3):
                rows = [
                    p.Proof(a, i + 1, 3, d)
                    for i, (a, d) in enumerate(zip(prices, dates, strict=True))
                ]
                selected = p.frontier(reversed(rows))
                self.assertEqual(selected, sorted(selected))
                self.assertEqual(
                    [r.when for r in selected], sorted({r.when for r in selected})
                )
                for start, cap in itertools.product(range(4), range(4)):

                    def possible(r, start=start, cap=cap):
                        return r.when > start and r.price <= cap

                    expected = min(filter(possible, rows), default=None)
                    actual = next(filter(possible, selected), None)
                    self.assertEqual(actual, expected)
                for r in selected:
                    # Each surviving price is necessary for some private date and cap.
                    self.assertEqual(min(o for o in rows if o.when >= r.when), r)

    def test_codes_and_price_boundary(self):
        rows = [
            p.Proof(10, 7, 4095, 9),
            p.Proof(22, 263, 4096, 1),
            p.Proof(50000, 1048575, 65535, 5),
        ]
        self.assertEqual(len(p.send(10, [7], 20, rows[:1])), 4)
        self.assertEqual(len(p.send(10, [263], 20, rows[1:2])), 6)
        for b in p.BITS:
            selectors = p.codes([r.sku for r in rows], b)
            packed = p.pack(selectors, b)
            self.assertEqual(p.unpack(packed, b, len(selectors)), selectors)
            body = p.send(10, selectors, b, rows)
            expected = {r.sku: r for r in rows}
            self.assertEqual(p.read(10, selectors, b, body), expected)
            for malformed in (body[:-1], body + body):
                with self.assertRaises(ValueError):
                    p.read(10, selectors, b, malformed)
            with self.assertRaises(ValueError):
                p.unpack(packed + b"x", b, len(selectors))
        with self.assertRaises(ValueError):
            p.unpack(b"\xff\xff", 12, 1)
        with self.assertRaises(ValueError):
            p.unpack(b"\x01\x01", 8, 2)

    def test_collision_and_pruning(self):
        # A collision on the last 8 bits would suppress the real winner.
        outside = p.Proof(1, 1, 9, 8)
        late = p.Proof(2, 257, 9, 2)
        match = p.Proof(5, 513, 9, 7)
        table = {r.sku: r for r in (outside, late, match)}
        q = p.Query(0, 0, 4, 8, (257, 513))
        bodies = {b: p.Index(10, table, b) for b in p.BITS}
        pools = {b: Counter(k % 2**b for k in table) for b in p.BITS}
        s = p.counter()
        p.tally(s, 10, q, table, match, bodies, pools)
        self.assertEqual(s["counts"]["miss"], 1)
        self.assertEqual(s["body"]["8"]["unique"], 0)
        self.assertEqual(s["body"]["8"]["decoy"], 1)
        self.assertEqual(s["body"]["12"]["unique"], 2)
        self.assertEqual(s["body"]["front"]["sent"], 2)
        self.assertEqual(p.frontier(table.values()), [outside])

    def test_replace_and_remove(self):
        old = {1: ((7, 9, 1, 3),), 3: ((5, 9, 2, 1),), 4: ((5, 7, 2, 255),)}
        curr = {
            1: ((5, 7, 3, 2), (7, 9, 1, 1)),
            2: ((4, 8, 3, 4),),
            4: ((5, 7, 2, 255),),
        }
        full = p.snapshot(4, curr)
        changed = p.snapshot(4, curr, old)
        self.assertEqual(p.restore(full, 4), curr)
        self.assertEqual(p.restore(changed, 4, old), curr)
        self.assertEqual(p.restore(p.snapshot(5, curr, curr), 5, curr), curr)
        check = p.expand(curr)
        self.assertEqual(check[1][1].price, 5)
        self.assertEqual(check[0][1].price, 7)
        self.assertNotIn(3, check[0])
        self.assertEqual(p.group(check), curr)
        for packet, t, base in (
            (changed, 4, None),
            (full, 4, old),
            (changed, 5, old),
            (full[:-1], 4, None),
        ):
            with self.assertRaises(ValueError):
                p.restore(packet, t, base)
        self.assertEqual(old[1], ((7, 9, 1, 3),))

    def test_saved(self):
        doc = p.verify()
        pre = p.loc.verify()
        for focus, z, slot in itertools.product(p.FOCI, p.SIZES, p.SLOTS):
            costs = p.costs(doc, focus, z, slot, 512)
            old = pre["samples"]["four"][focus][str(z)][str(slot)]
            for k in ("delegate", "union", "atlas"):
                a, b, c, d = old["cost"][k]
                self.assertEqual(costs[k], (528 * a + b, 528 * c + d if c else None))
            for cap in ("warm", "reset", "full"):
                new = p.costs(doc, focus, z, slot, 0, cap)
                self.assertEqual(new["front"][0], new["public"][0])
                self.assertEqual(new["front"][1] + 12 * z * 512, costs["front"][1])
        s = doc["samples"]["wide"]["64"]
        for row, k in (
            (s["counts"], "target"),
            (s["body"]["8"], "sent"),
            (s["routes"]["1"], "full"),
        ):
            row[k] += 1
            with self.assertRaises(ValueError):
                p.validate(doc)
            row[k] -= 1

    def test_joint_improvements(self):
        doc = p.verify()
        wins = dict.fromkeys(("compact", "delegate", "saved", "atlas"), 0)
        cases = 0
        for focus, z, slots, fee, cache in itertools.product(
            p.FOCI, p.SIZES, p.SLOTS, (0, 128, 512, 2048), ("warm", "reset", "full")
        ):
            costs = p.costs(doc, focus, z, slots, fee, cache)
            origin, device = costs["front"]
            for name in wins:
                a, b = costs[name]
                wins[name] += int(origin < a and device < b)
            for a, b in costs.values():
                if b is not None:
                    self.assertTrue(10 * origin > a or 10 * device > b)
            cases += 1
        self.assertEqual(cases, 576)
        self.assertEqual(
            wins, {"compact": 188, "delegate": 200, "saved": 0, "atlas": 576}
        )
        for slots, thresholds in (
            (1, (64, 256, 4096)),
            (4, (256, 1024, None)),
            (16, (1024, 4096, None)),
        ):
            for factor, first in zip((1, 10, 100), thresholds, strict=True):
                possible = []
                for z in p.SIZES:
                    cost = p.costs(doc, "wide", z, slots, 512)
                    x, y = cost["front"]
                    a, b = cost["compact"]
                    if x * factor <= a and y < b:
                        possible.append(z)
                self.assertEqual(min(possible, default=None), first)


if __name__ == "__main__":
    unittest.main()
