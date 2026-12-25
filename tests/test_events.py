import json
import tempfile
import unittest

from pao.cloudevents import SOURCE, decode, wrap
from pao.demo import offer
from pao.http import Lab


class Events(unittest.TestCase):
    def test_two_routes_one_receipt(self):
        with tempfile.TemporaryDirectory() as tmp, Lab(tmp, auto=False) as lab:
            lab.publish(offer(1))
            sid = lab.watch(approved=True)
            lab.publish(offer(2, 700000))
            [queued] = lab.shop.ready()
            original = json.loads(queued["body"])
            now = lab.clock()
            envelope = wrap(original, now)
            restored = decode(envelope, now, authenticated_source=SOURCE)
            self.assertEqual(restored, original)
            self.assertEqual(lab.consider(sid, restored)[0], 200)
            self.assertEqual(len(lab.agent.receipts()), 1)
            lab.flush()
            self.assertEqual(len(lab.agent.receipts()), 1)
            self.assertEqual(lab.counts["offer_reads"], 3)
            with self.assertRaises(ValueError):
                decode(envelope, now, authenticated_source="https://other.example")
            for change in [
                {"subject": "offers/S"},
                {"source": "https://other.example"},
                {"type": "purchased"},
                {"specversion": "0.3"},
                {"recommendation": "publish"},
            ]:
                with self.assertRaises(ValueError):
                    decode({**envelope, **change}, now, authenticated_source=SOURCE)
            with self.assertRaises(ValueError):
                decode(envelope, now + 300, authenticated_source=SOURCE)

    def test_different_currency_at_registration(self):
        with tempfile.TemporaryDirectory() as tmp, Lab(tmp, auto=False) as lab:
            lab.publish(offer(1, currency="USD"))
            with self.assertRaises(ValueError):
                lab.watch(approved=True, ceiling=700000)
            self.assertEqual(lab.publish(offer(2, 650000)), 0)
