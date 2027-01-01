"""Small exhaustive witnesses for private fulfillment and allowances."""

import itertools
import unittest

from optional import catch_renew_frontier as f


def enumerate_winner(rows, gap, mode, voucher, denied):
    options = []
    for r in rows:
        fee = f.tariff(r.sku)[mode]
        if fee is None or r.sku == denied or r.when <= 10 - gap:
            continue
        unit = (4 * r.price + 4) // 5 if r.sku == voucher else r.price
        options.append((unit + fee, r.sku, r))
    return min(options)[2] if options else None


class Frontier(unittest.TestCase):
    def test_minimum_rows_by_complete_enumeration(self):
        # Every retained row must have a witness, even with ties or exclusions.
        for values in itertools.product((100, 120, 300), repeat=3):
            for stamps in itertools.product((1, 5, 9), repeat=3):
                rows = [
                    f.p.Proof(v, i, 500, s)
                    for i, (v, s) in enumerate(zip(values, stamps, strict=True), 1)
                ]
                public, per_mode = f.bundles(rows, 10, 3)
                expected = {k: set() for k in ("gross", "private", "reserve", "age")}
                partial = [{"mode": set(), "both": set()} for _ in f.WAYS]
                for gap, m, voucher, deny in itertools.product(
                    f.GAPS, range(4), range(4), range(4)
                ):
                    winner = enumerate_winner(rows, gap, m, voucher, deny)
                    if not winner:
                        continue
                    expected["reserve"].add(winner)
                    if not deny:
                        expected["private"].add(winner)
                        partial[m]["mode"].add(winner)
                        if not voucher:
                            expected["gross"].add(winner)
                        if gap == 7:
                            expected["age"].add(winner)
                            partial[m]["both"].add(winner)
                for key, items in expected.items():
                    self.assertEqual(public[key], items)
                self.assertEqual(per_mode, partial)

    def test_single_coupon_reverses_order(self):
        p = f.p.Proof
        rows = [p(100, 1, 200, 9), p(120, 2, 200, 9), p(150, 3, 200, 9)]
        s, _ = f.bundles(rows, 10, 7)
        self.assertEqual(s["price"], {rows[0]})
        self.assertEqual(f.rank(s["price"], 7, 0, 2), (100, 1))
        self.assertEqual(f.rank(s["private"], 7, 0, 2), (96, 2))
        self.assertIsNone(f.inside(f.rank(s["price"], 7, 0, 2), 98))
        self.assertEqual(f.rank(s["reserve"], 7, 0, 3, 1), (120, 2))
        self.assertEqual(f.rank(rows, 7, 0, 3), (100, 1))
        self.assertEqual(f.reference(rows, 0, 2, 98), [(96, 2)])

    def test_tariff_and_wire(self):
        self.assertEqual(f.code(None), 31)
        self.assertEqual(f.code(750), 30)
        for fee in (-25, 3, 775):
            with self.assertRaises(ValueError):
                f.code(fee)
        for code in (b"\x01", b"\x80\x00", b"\x00\x00\x00"):
            with self.assertRaises(ValueError):
                f.decode_vector(code)
        self.assertEqual(f.decode_vector(b"\x7f\xff"), (0, None, None, None))
        for sku in range(1, 250):
            self.assertEqual(f.tariff(sku), f.decode_vector(f.vector(sku)))
        rows = [f.p.Proof(10, 1, 4095, 9), f.p.Proof(400, 4, 4096, 7)]
        for mode, size in [(None, 14), (0, 10), (3, 12)]:
            self.assertEqual(f.wire(10, (1, 2, 3, 4), rows, mode), size)
        curr = {1: ((10, 20, 9, 255),), 2: ((5, 12, 8, 2),)}
        full, old = f.snapshot(10, curr)
        self.assertEqual(full - old, 8)
        change, prior = f.snapshot(10, {1: curr[1]}, curr)
        self.assertEqual(change - prior, 4)

    def test_inference_and_metadata(self):
        q = f.p.Query(0, 0, 3, 20, tuple(range(1, 17)))
        history = [{} for _ in range(11)]
        history[3] = {k: 20 if k <= 8 else 30 for k in q.keys}
        self.assertEqual(f.exposure(history, 10, q), (True, True))
        history[7] = {k: 20 if k <= 8 else 22 for k in q.keys}
        self.assertEqual(f.exposure(history, 10, q), (False, True))
        history[0] = {k: 19 if k <= 8 else 20 for k in q.keys}
        self.assertEqual(f.exposure(history, 10, q), (False, False))
        keys = set()
        for gap, way, coupon in itertools.product(f.GAPS, range(4), range(17)):
            for route in f.METHODS:
                body = f.disclose(route, gap, way, coupon, 5000)
                self.assertEqual(len(body), f.OVER[route])
                if route == "delegate":
                    self.assertEqual(int.from_bytes(body[2:], "big"), 5000)
                    keys.add(body[:2])
        self.assertEqual(len(keys), 3 * 4 * 17)
        with self.assertRaises(ValueError):
            f.disclose("coupon", 7, 0, 17, 50)

    def test_saved(self):
        doc = f.verify()
        sample = doc["samples"]["wide"]["4096"]
        case = sample["cases"]["door"]["coupon"]
        self.assertEqual(case["counts"]["target"], 22438)
        self.assertEqual(case["routes"]["price"]["miss"], 3111)
        self.assertEqual(case["routes"]["price"]["other"], 2600)
        self.assertEqual(case["routes"]["private"]["sent"], 94647)
        self.assertEqual(
            f.cost(sample, "door", "coupon", "private", 1, 512), (190293, 28487956)
        )
        self.assertEqual(
            f.cost(sample, "door", "coupon", "direct", 1, 512), (28227134, 28227134)
        )
        for obj, k in [
            (sample["origin"]["4"], 1),
            (case["routes"]["private"], "miss"),
            (case["counts"], "outside"),
            (sample["meta"], "proofs"),
        ]:
            obj[k] += 1
            with self.assertRaises(ValueError):
                f.validate(doc)
            obj[k] -= 1


if __name__ == "__main__":
    unittest.main()
