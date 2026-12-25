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

    def test_whole_second_sdk_serialization(self):
        now = 1893456000
        reference = {
            "eventId": "evt_001",
            "name": "offer.changed",
            "timestamp": "2030-01-01T00:00:00Z",
            "data": {"merchant": "demo", "sku": "Q", "version": 2},
        }
        envelope = wrap(reference, now)
        seconds = "2030-01-01T00:00:00"
        sdk = {**envelope, "time": seconds + ".000Z"}
        restored = decode(sdk, now + 299, authenticated_source=SOURCE)
        self.assertEqual(restored, reference)
        self.assertEqual(sdk["time"], seconds + ".000Z")
        self.assertEqual(wrap(restored, now), envelope)
        with self.assertRaises(ValueError):
            decode(sdk, now, authenticated_source="https://other.example")
        with self.assertRaises(ValueError):
            decode(sdk, now + 300, authenticated_source=SOURCE)
        with self.assertRaises(ValueError):
            wrap({**reference, "timestamp": sdk["time"]}, now)
        for suffix in [".001Z", ".999Z", ".00Z", ".0000Z", ".000+00:00", ".000z"]:
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                decode(
                    {**sdk, "time": seconds + suffix}, now, authenticated_source=SOURCE
                )

    def test_different_currency_at_registration(self):
        with tempfile.TemporaryDirectory() as tmp, Lab(tmp, auto=False) as lab:
            lab.publish(offer(1, currency="USD"))
            with self.assertRaises(ValueError):
                lab.watch(approved=True, ceiling=700000)
            self.assertEqual(lab.publish(offer(2, 650000)), 0)
