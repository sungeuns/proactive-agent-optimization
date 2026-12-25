"""Optional official JavaScript SDK check. Run from the repository root."""

import json
import subprocess
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pao.cloudevents import SOURCE, decode, wrap
from pao.demo import offer
from pao.http import Lab, signed, unique_fields

HERE = Path(__file__).resolve().parent
WORK = HERE.parents[1] / "artifacts" / "interop"


def exchange(item, now, original, headers):
    # The synthetic secret and signatures stay in this local process pair.
    payload = {
        "body": item["body"],
        "headers": headers,
        "secret": item["secret"],
        "envelope": wrap(original, now),
    }
    result = subprocess.run(
        ["node", str(HERE / "sdk.cjs")],
        text=True,
        input=json.dumps(payload),
        capture_output=True,
        check=False,
        timeout=15,
    )
    if result.returncode:
        # Keep request data out of logs even if an SDK prints a diagnostic.
        raise RuntimeError("SDK check failed. Verify the pinned packages and clock.")
    return json.loads(result.stdout, object_pairs_hook=unique_fields)


class OfficialSDKs(unittest.TestCase):
    def exercise(self, cloud_first):
        # The webhook SDK uses the system clock. Freeze the lab at the same second.
        now = int(time.time())
        with (
            TemporaryDirectory(dir=WORK) as folder,
            Lab(folder, clock=lambda: now, auto=False) as lab,
        ):
            lab.publish(offer(1))
            sid = lab.watch(approved=True)
            reads = lab.counts["offer_reads"]
            lab.publish(offer(2, 700000))
            [item] = lab.shop.ready()
            body = item["body"].encode()
            original = json.loads(body, object_pairs_hook=unique_fields)
            headers = signed(item["secret"], sid, item["event_id"], now, body)
            result = exchange(item, now, original, headers)

            # The SDK checks the original bytes, then signs the same JSON plus one space.
            changed = body + b" "
            changed_status = lab.post_hint(changed, headers)[0]
            self.assertEqual(changed_status, 403)
            older_status = lab.post_hint(changed, result["older"])[0]
            self.assertEqual(older_status, 403)
            self.assertEqual(lab.agent.receipts(), [])
            self.assertEqual(lab.counts["offer_reads"], reads)

            # The operator pins the synthetic sender. The envelope cannot authenticate it.
            sdk_event = json.loads(
                result["structured"], object_pairs_hook=unique_fields
            )
            self.assertEqual(sdk_event["time"], original["timestamp"][:-1] + ".000Z")
            restored = decode(sdk_event, now, authenticated_source=SOURCE)
            self.assertEqual(restored, original)

            def webhook():
                return lab.post_hint(changed, result["fresh"])

            def structured():
                return lab.consider(sid, restored)

            routes = (structured, webhook) if cloud_first else (webhook, structured)
            for route in routes:
                self.assertEqual(route()[0], 200)
                self.assertEqual(len(lab.agent.receipts()), 1)
            lab.flush()  # Deliver the original PAO outbox entry over loopback as well.
            self.assertEqual(lab.counts["attempts"], 1)
            verification_reads = lab.counts["offer_reads"] - reads
            self.assertEqual(verification_reads, 1)
            receipts = lab.agent.receipts()
            [receipt] = receipts
            self.assertEqual(receipt["sub"], sid)
            self.assertEqual(receipt["total"], 700000)
            return {
                "sdks": result["versions"],
                "first": routes[0].__name__,
                "changed_bytes": changed_status,
                "signed_120s_ago": older_status,
                "verification_reads": verification_reads,
                "receipts": len(receipts),
            }

    def test_each_delivery_order(self):
        if not (WORK / "node_modules").is_dir():
            self.fail("Install the optional packages as shown in research/interop.md")
        print(json.dumps([self.exercise(True), self.exercise(False)]))


if __name__ == "__main__":
    unittest.main()
