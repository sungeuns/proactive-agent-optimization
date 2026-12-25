"""Exercise the optional official MCP client against a disposable local merchant."""

import json
import subprocess
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pao.demo import offer
from pao.http import Lab

HERE = Path(__file__).resolve().parent
WORK = HERE.parents[1] / "artifacts" / "mcp"


class MerchantClient(unittest.TestCase):
    def test_official_client(self):
        client = "@modelcontextprotocol/client"
        installed = WORK / "node_modules" / client / "package.json"
        self.assertTrue(
            installed.exists(), "See research/mcp-client.md for installation"
        )
        version = json.loads(installed.read_text(encoding="utf-8"))["version"]
        self.assertEqual(version, "2.6.0")
        now = int(time.time())
        with (
            TemporaryDirectory(dir=WORK) as folder,
            Lab(folder, clock=lambda: now, auto=False) as lab,
        ):
            quote = offer(2, 700000, until=now + 60)
            lab.publish(quote)
            lab.publish(offer(2, 700000, sku="STALE", until=now))
            lab.publish(offer(2, 550, sku="USD", currency="USD", until=now + 60))
            result = subprocess.run(
                ["node", str(HERE / "client.cjs")],
                input=json.dumps({"port": lab.store.server_port, "key": lab.user_key}),
                timeout=25,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                result.returncode, 0, result.stderr.replace(lab.user_key, "***")
            )
            observed = json.loads(result.stdout)
            self.assertEqual(observed["noBearer"], 403)
            for mode in ("legacy", "pinned"):
                self.assertEqual(observed[mode]["quote"], quote)
            self.assertIs(observed["pinned"]["eventsSupported"], True)
            self.assertIs(observed["legacy"]["eventsSupported"], False)
            self.assertEqual(lab.agent.receipts(), [])
            print(json.dumps({"sdk": version, **observed}))


if __name__ == "__main__":
    unittest.main()
