import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from pao.demo import offer
from pao.http import Lab, signed


class Interop(unittest.TestCase):
    def test_python_message_in_node(self):
        with tempfile.TemporaryDirectory() as tmp, Lab(tmp, auto=False) as lab:
            lab.publish(offer(1))
            sid = lab.watch(approved=True)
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
            self.assertEqual(len(lab.agent.receipts()), 1)
