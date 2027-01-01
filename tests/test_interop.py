import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from pao.demo import offer
from pao.http import Lab, signed


class Interop(unittest.TestCase):
    def test_python_message_in_node(self):
        self.compare_receipts(ceiling=700000, expected=1)

    def test_python_message_above_private_ceiling(self):
        self.compare_receipts(ceiling=699999, expected=0)

    def compare_receipts(self, *, ceiling, expected):
        with tempfile.TemporaryDirectory() as tmp, Lab(tmp, auto=False) as lab:
            lab.publish(offer(1))
            sid = lab.watch(approved=True, ceiling=ceiling)
            watch = lab.agent.watch(sid)
            self.assertEqual(watch["state"], "active")
            updated = offer(2, 700000)
            lab.publish(updated)
            [item] = lab.shop.ready()
            now = lab.clock()
            headers = signed(
                item["secret"], sid, item["event_id"], now, item["body"].encode()
            )
            # The synthetic secret lives only in this process pair and throwaway DB.
            data = {
                "secret": item["secret"],
                "body": item["body"],
                "now": now,
                "scope": {"merchant": "demo", "sku": "Q", "peer": "partner"},
                # Private test input for a newly enrolled agent's first event.
                "watch": {
                    "merchant": "demo",
                    "sku": watch["sku"],
                    "ceiling": watch["ceiling"],
                    "expires": watch["expires"],
                    "seen": watch["version"],
                    "announced": watch["version"],
                    "active": True,
                    "completed": False,
                    "duplicate": lab.agent.seen(sid, item["event_id"]),
                },
                "headers": headers,
                "snapshot": updated,
                "subscription": sid,
                "port": lab.store.server_port,
            }
            result = subprocess.run(
                ["node", str(Path(__file__).with_name("interop.cjs"))],
                input=json.dumps(data),
                text=True,
                capture_output=True,
                check=True,
                timeout=15,
            )
            self.assertEqual(json.loads(result.stdout)["price"], 700000)
            self.assertEqual(lab.agent.receipts(), [])
            lab.flush()
            self.assertEqual(len(lab.agent.receipts()), expected)
