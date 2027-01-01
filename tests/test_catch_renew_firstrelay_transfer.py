"""End-to-end pressure cases for delivery order and a recovered position dictionary."""

from itertools import product
from unittest import TestCase

from optional import catch_renew_firstrelay_transfer as benchmark

source = benchmark.source
pack, relay = source.pack, source.relay


class Transfer(TestCase):
    def test_all_suffixes_new_lower_ids_and_history(self):
        doc, rows, _ = source.generate(18, 6, "growth", 50)
        for policy in source.POLICIES:
            for checkpoint in range(7):
                old = relay.cut(doc, checkpoint) if checkpoint else None
                raw = pack.write(doc, checkpoint, policy)
                self.assertEqual(pack.read(raw, old), doc)
                self.assertEqual(pack.read(raw, doc), doc)
                if checkpoint:
                    with self.assertRaises(ValueError):
                        pack.read(raw)
        self.assertEqual(
            source.truth(rows), relay.decisions(doc, 1, 100000, "either", rows[-1][1])
        )

    def test_boolean_price_invalid_position_and_missing_packet(self):
        doc, _, _ = source.generate(10, 3, "price", 100)
        head = relay.cut(doc, 1)
        wire = pack.write(doc, 1, "changes")
        for index, value in ((0, 0), (0, 11), (0, True), (1, True), (1, -1)):
            msg = pack.decompress(wire)
            msg[-2][0][-1][index] = value
            with self.assertRaises(ValueError):
                pack.read(pack.compress(msg), head)
        msg = pack.decompress(wire)
        msg[-2].pop(0)
        with self.assertRaises(ValueError):
            pack.read(pack.compress(msg), head)

    def test_disagreeing_prefix_and_stale_source(self):
        doc, _, _ = source.generate(10, 3, "mixed", 100)
        earlier = relay.cut(doc, 1)
        short = pack.write(earlier, 0)
        with self.assertRaises(ValueError):
            pack.read(short, doc)
        alternate = relay.cut(relay.decode(relay.encode(doc)), 1)
        alternate["frames"][0][2] += 1
        with self.assertRaises(ValueError):
            pack.read(pack.write(doc, 1), alternate)

    def test_shipping_only_mid_campaign_reentry(self):
        doc, rows, _ = source.generate(9, 3, "fee", 0)
        self.assertTrue(all(not frame[-1] for frame in doc["frames"][1:]))
        for method in source.POLICIES:
            received = pack.read(pack.write(doc, 1, method), relay.cut(doc, 1))
            actual = relay.decisions(received, 1, 100000, "either", rows[-1][1])
            self.assertEqual(actual, source.truth(rows))
            self.assertEqual(len(actual), 6)
            self.assertEqual({row["reason"] for row in actual.values()}, {"discount"})
            self.assertFalse(
                relay.decisions(received, 1, 100000, "either", doc["until"])
            )

    def test_mixed_unknown_and_out(self):
        for first, second in product((None, 0, 94000, 95001), repeat=2):
            doc, rows, _ = source.generate(1, 4, "flat", 0)
            last = 94999
            for j, value in enumerate((first, second, 94999), 1):
                entry = rows[j][-1][0]
                entry[-1] = value
                if value != last:
                    doc["frames"][j][-1].append(entry)
                last = value
            for method in source.POLICIES:
                got = pack.read(pack.write(doc, 0, method))
                actual = relay.decisions(got, 1, 100000, "either", rows[-1][1])
                self.assertEqual(actual, source.truth(rows))
                self.assertEqual(
                    bool(actual), 0 in (first, second) or 95001 in (first, second)
                )

    def test_bounds_and_frozen(self):
        result = benchmark.check()
        self.assertEqual(len(result["cases"]), 15)
        self.assertEqual(result["cases"]["limit"]["inputs"][:2], [1000, 128])
        self.assertEqual(result["cases"]["growth"]["changes"]["new"], 184)
        raw = benchmark.frozen()
        raw["cases"]["limit"]["runs"]["cold"][0]["vectors"] = 129
        with self.assertRaises(ValueError):
            benchmark.summarize(raw)
        raw = benchmark.frozen()
        raw["cases"]["mixed10"]["events"]["price"] += 1
        with self.assertRaises(ValueError):
            benchmark.summarize(raw)
