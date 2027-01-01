"""Exercise calibrated 300-row fallback and full-size results on the same fixture."""

import json
from unittest import TestCase

from optional import catch_renew_bulletin_wide_native as m
from tools import offerwatch_renew_bulletin as client


class Wide(TestCase):
    def setUp(self):
        self.data = json.loads(m.RAW.read_bytes())

    def event(self, step, arm):
        return next(
            trace
            for trace in self.data["stages"][step]["traces"]
            if trace["arm"] == arm
        )["events"][0]

    def test_report(self):
        results = m.check()["cost"]
        self.assertEqual(
            sum(row["gets"] for v in results.values() for row in v.values()), 45
        )
        for n in [300, 301, 600, 1000]:
            a = results[str(n)]
            self.assertEqual(a["wide"]["gets"], 3)
            self.assertEqual(a["wide"]["rows"], 3 * n)
            self.assertLessEqual(a["wide"]["bodyBytes"], a["catalog"]["bodyBytes"])
            self.assertLessEqual(a["wide"]["bodyBytes"], a["capped"]["bodyBytes"])
        self.assertEqual(
            results["1000"]["wide"]["bodyBytes"],
            results["1000"]["catalog"]["bodyBytes"],
        )

    def test_agent_reconstruction(self):
        for j, n in enumerate([300, 301, 600, 1000]):
            e = self.event(j, "wide")
            terms = m.rows(self.data["ids"], self.data["base"], n)[:n]
            self.assertEqual(m.signature(terms), e["digest"])
            blob = json.dumps(
                {"v": 1, "at": e["at"], "items": terms, "next": None, "more": False},
                separators=(",", ":"),
            ).encode()
            self.assertEqual(e["bytes"], len(blob))
            p = client.parse(blob, client.BULLETIN)
            self.assertEqual(len(p.items), n)
            self.assertEqual(list(p.items), self.data["ids"][:n])

    def test_incomplete(self):
        self.event(1, "wide")["rows"] = 300
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_missing_price(self):
        self.event(2, "wide")["digest"] = m.signature(
            m.rows(self.data["ids"], self.data["base"], 599)[:600]
        )
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_broken_fallback(self):
        self.event(1, "capped")["more"] = False
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_mixed_version(self):
        self.data["inputs"]["widePlugin"] = self.data["inputs"][
            "tools/offerwatch_renew_bulletin_woo.php"
        ]
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_no_store(self):
        self.event(3, "wide")["noStore"] = False
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_same_order(self):
        self.data["stages"][1]["traces"].reverse()
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_session_written(self):
        self.data["stages"][0]["emptySessions"] = False
        with self.assertRaises(ValueError):
            m.derive(self.data)

    def test_invalid_benchmark(self):
        self.event(2, "wide")["metrics"][-1] = -1
        with self.assertRaises(ValueError):
            m.derive(self.data)
