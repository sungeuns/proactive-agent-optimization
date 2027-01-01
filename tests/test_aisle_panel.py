"""Aisle packet geometry, exact response lengths and offline checks."""

import hashlib
import json
import unittest

from optional import aisle_panel as a
from tools.sale_times import Invalid


class Aisle(unittest.TestCase):
    def test_golden_bytes(self):
        self.assertEqual(a.fnv(""), 2166136261)
        self.assertEqual(a.fnv("hello"), 0x4F9F2CAB)
        self.assertEqual([a.bucket(a.fnv("1-2"), k) for k in a.KS], [0, 14, 56, 227])
        self.assertEqual(
            a.wire(16, 64, 0, [["1-2", a.price(120)]]),
            b'[1,"market","MY","MYR","one",16,1382400,1468800,64,0,[["1-2","1.20"]]]',
        )
        self.assertEqual(
            [a.price(v) for v in (None, 1, 101, 1000)], [None, "0.01", "1.01", "10.00"]
        )

    def test_empty_and_padding(self):
        for k in a.KS:
            for keys in ((), ("1-2",), tuple(f"100-{i}" for i in range(250))):
                values = {n: a.price(i + 1) for i, n in enumerate(sorted(keys))}
                hashes = {n: a.fnv(n) for n in keys}
                entries = [(hashes[n], a.row_size(n, p)) for n, p in values.items()]
                r = a.blocks(29, k, values, hashes)
                self.assertEqual(a.local_width(entries, a.sizes(29, k), k), r["width"])
                self.assertEqual(
                    r["empty"], k - len({a.bucket(v, k) for v in hashes.values()})
                )
                self.assertEqual(r["compressed"] % 64, 0)

    def test_group_substitution(self):
        blocks = [
            a.wire(16, 16, i, [["1-2", "1.20"]] if i == 14 else []).ljust(127, b" ")
            + b"\n"
            for i in range(16)
        ]
        data = b"".join(blocks)
        self.assertEqual(a.recover(data, 16, 16), {"1-2": "1.20"})
        with self.assertRaises(Invalid):
            a.recover(data[:-1], 16, 16)
        with self.assertRaises(Invalid):
            a.recover(data.replace(b"1-2", b"2-1"), 16, 16)
        with self.assertRaises(Invalid):
            a.recover(data, 17, 16)

    def test_exact_batch_length(self):
        items = [["1-2", "1.20"], ["2-3", None], ["3-4", "250.00"]]
        for n in (1, 2, 3):
            self.assertEqual(
                len(a.wire(17, 1, 0, items[:n])),
                len(a.wire(17, 1, 0, [])) - 1 + sum(a.row_size(*r) for r in items[:n]),
            )

    def test_offline(self):
        raw = a.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), a.PIN)
        data = a.verify(json.loads(raw))
        self.assertEqual(data["summary"]["market"]["first"], 45106)
        data["summary"]["watchers"]["stop"]["range256"] += 1
        with self.assertRaises(Invalid):
            a.verify(data)
