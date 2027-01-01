"""Independent small histories, protocol roundtrips and aggregate consistency."""

import itertools
import unittest

from optional import catch_renew_locality as m


class Locality(unittest.TestCase):
    def test_latest_normal(self):
        for seq in itertools.product((-50, -20, 0, 30), repeat=5):
            rows = [{1: 30}] + [{1: p} if p else {} for p in seq]
            panel = m.evidence(rows, 5)
            for j in (0, 2):
                q = m.Query(0, 0, j, 30, (1,))
                negative = [(i, -seq[i - 1]) for i in range(j + 1, 5) if seq[i - 1] < 0]
                expected = None
                if seq[-1] == 30 and negative and negative[-1][1] > 30:
                    expected = m.Proof(30, 1, 50, negative[-1][0])
                self.assertEqual(m.direct(rows, 5, q), expected)
                self.assertEqual(m.candidate(panel, q), expected)
        self.assertEqual(m.evidence([{1: -50}] + [{}] * 9 + [{1: 10}], 10), {})

    def test_bitmasks_and_ties(self):
        rows = {k: m.Proof(35, k, 100, 9) for k in range(1, 130)}
        tables = [dict(rows) for _ in range(8)]
        tables[-1][1] = m.Proof(35, 1, 90, 9)
        del tables[-2][1]
        self.assertEqual(m.tagged(range(8), tables)[rows[1]], 63)
        self.assertEqual(m.tagged(range(8), tables)[tables[-1][1]], 128)
        self.assertEqual(m.tagged(range(8), tables)[rows[2]], 255)
        cat = m.Catalog(10, tables)
        for keys, cap, lead, more in [
            ((129, 128), 35, rows[128], False),
            ((129,), 35, None, True),
            ((129,), 34, None, False),
            ((130,), 35, None, True),
        ]:
            self.assertEqual(cat.first(m.Query(0, 0, 1, cap, keys)), (lead, more))
        self.assertEqual(m.publish(10, [0], {0: {}}), 0)
        with self.assertRaises(ValueError):
            m.publish(10, [0, 0], tables)
        with self.assertRaises(ValueError):
            m.publish(10, [0], {0: {1: m.Proof(10, 1, 15, 0)}})

    def test_key_boundaries(self):
        r = m.Proof(30, 7, 40, 9)
        cat = m.Catalog(10, [{7: r}] * 8)
        keys = tuple(range(1, 17))
        queries = [
            m.Query(z, c, a, p, keys)
            for z, c, a, p in [
                (0, 0, 1, 35),
                (0, 0, 1, 35),
                (0, 0, 1, 29),
                (0, 0, 3, 35),
                (1, 0, 1, 35),
                (0, 1, 1, 35),
                (0, 2, 1, 35),
            ]
        ]
        for slots, expect in [(1, (5, 3, 48, 1)), (4, (6, 4, 64, 2))]:
            cache = m.Cache(slots)
            for q in queries:
                truth = m.candidate({7: r}, q)
                cache.add(
                    cat,
                    q,
                    truth,
                    False,
                    dict.fromkeys(m.ERRORS, m.outcome(truth, truth)),
                    0,
                )
            result = m.blank()
            cache.save(result, 10, cat)
            counts = result["counts"]
            self.assertEqual(
                (
                    counts["quotes"],
                    counts["lists"],
                    counts["local"],
                    result["cost"]["atlas"][0],
                ),
                expect,
            )
            self.assertEqual(
                (
                    counts["agents"],
                    counts["target"],
                    counts["sku"],
                    counts["store"],
                    counts["channel"],
                ),
                (7, 6, 16, 32, 48),
            )
            self.assertEqual(result["cost"]["delegate"], [7, 7 * 67 + 6 * 9] * 2)

    def test_errors(self):
        r = m.Proof(10, 1, 30, 3)
        for i, v in enumerate(
            [r, r._replace(when=2), None, r._replace(sku=2), r._replace(price=9)]
        ):
            self.assertEqual(m.outcome(r, v), m.CLASSES[i])
        self.assertEqual(m.outcome(None, r), "outside")
        self.assertEqual(m.outcome(None, None), "skip")

    def test_saved(self):
        d = m.verify()
        for path in (
            ("counts", "local"),
            ("cost", "delegate", 1),
            ("loss", "stale", "outside"),
        ):
            r = d["samples"]["four"]["wide"]["64"]["1"]
            for k in path[:-1]:
                r = r[k]
            r[path[-1]] += 1
            with self.assertRaises(ValueError):
                m.validate(d)
            r[path[-1]] -= 1
        self.assertEqual(sum(p["unique"] for p in d["panels"]), 75304)


if __name__ == "__main__":
    unittest.main()
