import json
import random
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from optional import catch_renew_firstreturn_crash as crash
from optional import catch_renew_firstreturn_inbox as evidence
from tools import offerwatch_renew_firstreturn as agent
from tools import offerwatch_renew_firstreturn_array as adapter
from tools import offerwatch_renew_firstreturn_inbox as inbox


class Inbox(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.path = Path(td.name) / "app.db"
        agent.setup(self.path, **crash.START)
        self.page = agent.publish(**crash.CHANGE)
        self.assertEqual(
            agent.settle(self.path, self.page, crash.QUOTE, 1800), crash.CARD
        )

    def check(self, now=1900, **kw):
        return inbox.review(self.path, self.page, crash.QUOTE, now, **kw)

    def test_parallel_receipt(self):
        row = self.check()
        self.assertEqual(self.check(), row)
        self.assertEqual(self.check(2000), {"status": "expired"})
        with ThreadPoolExecutor(8) as pool:
            done = list(
                pool.map(
                    lambda _: self.check(displayed=row["card"])["status"], range(8)
                )
            )
        self.assertEqual(done.count("recorded"), 1)
        self.assertEqual(done.count("acknowledged"), 7)
        self.assertEqual(self.check(), {"status": "acknowledged"})

    def test_new_total_and_refusal(self):
        for change in (
            {"amount": 109999},
            {"amount": 110001},
            {"amount": None, "status": 400},
        ):
            ans = inbox.review(self.path, self.page, crash.QUOTE | change, 1900)
            self.assertIn(ans["status"], ("unavailable", "changed"))
        with self.assertRaises(ValueError):
            self.check(displayed=self.check()["card"] | {"sku": "other"})
        self.assertEqual(
            inbox.review(
                self.path, agent.publish("demo", "bag", 5, [120000]), crash.QUOTE, 1900
            ),
            {"status": "changed"},
        )
        agent.stop(self.path)
        self.assertEqual(self.check(), {"status": "off"})

    def test_chromium(self):
        self.assertEqual(evidence.frozen()["recovered"], 6)
        doc = json.loads(evidence.test.OUT.read_bytes())
        doc["rows"][0]["repeat"] *= 2
        with self.assertRaises(ValueError):
            evidence.verify(doc)

    def test_array(self):
        raw = json.loads((crash.ROOT / "examples/firstreturn.json").read_bytes())
        self.assertEqual(
            (adapter.size(raw), adapter.size(adapter.compact(raw))), (97, 102)
        )
        self.assertEqual(adapter.choose(raw), raw)
        for change in (
            {"last": 4},
            {"currency": "USD"},
            {"last": True},
            {"prices": [100, True, 110]},
            {"extra": 1},
        ):
            with self.assertRaises(ValueError):
                adapter.compact(raw | change)
        rng = random.Random(35408)
        for n in range(1, 202):
            prices = [rng.randint(70000, 120000) for _ in range(n)]
            full = raw | {"prices": prices, "last": n}
            chosen = adapter.choose(full)
            self.assertLessEqual(adapter.size(chosen), adapter.size(full))
            self.assertEqual(
                adapter.compact(chosen), agent.publish("demo", "OW-D", 1, prices)
            )
        self.assertNotIn(
            "prices", adapter.choose(raw | {"prices": [90000] * 24, "last": 24})
        )
