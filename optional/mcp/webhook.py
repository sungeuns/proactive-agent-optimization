"""Black-box SDK subscription check over two real loopback HTTP connections."""

import json
import subprocess
import threading
import unittest
from queue import Queue
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from optional.mcp.check import HERE, WORK
from pao.core import require
from pao.demo import offer
from pao.http import Lab, _request


class SDKShop(Lab):
    """Only the child process can supply a loopback listener port. No URL input."""

    def attach(self, port, fault):
        require(type(port) is int and 0 < port <= 65535)
        self.peer = SimpleNamespace(server_port=port)
        self.callback = f"http://127.0.0.1:{port}/events"
        self.delivered = Queue()
        self.fault = fault
        self.verified = 0

    def merchant_route(self, method, path, headers, msg, raw):
        if path == "/mcp":
            params = msg.get("params", {})
            if msg.get("method") in {"events/subscribe", "events/unsubscribe"}:
                require(
                    params["arguments"]
                    in ({"sku": "Q", "grant": "first"}, {"sku": "Q", "grant": "second"})
                )
                require(
                    set(params) <= {"_meta", "name", "arguments", "delivery", "cursor"}
                )
            require(
                b":700000," not in raw
                and b":700000}" not in raw
                and b'"700000"' not in raw
            )
            if self.fault and msg.get("method") == "events/unsubscribe":
                # One unavailable endpoint. Observe the client and publisher separately.
                self.fault = False
                return 503, {"error": "fixture unavailable"}
        return super().merchant_route(method, path, headers, msg, raw)

    def post_hint(self, body, headers, *, verification=False):
        status, result = _request(
            self.peer, "POST", "/events", body, headers, expect_json=verification
        )
        if verification:
            self.verified += 1
        else:
            self.delivered.put((status, body, headers))
        return status, result

    def live(self):
        with self.shop.transaction() as db:
            return [
                r[0] for r in db.execute("SELECT id FROM subscriptions WHERE live=1")
            ]


class OfficialWebhook(unittest.TestCase):
    def exercise(self, fault):
        manifest = WORK / "node_modules/@modelcontextprotocol/client/package.json"
        self.assertEqual(json.loads(manifest.read_text())["version"], "2.6.0")
        with (
            TemporaryDirectory(dir=WORK) as folder,
            SDKShop(folder) as lab,
            subprocess.Popen(
                ["node", str(HERE / "subscriber.cjs")],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            ) as child,
        ):
            timer = threading.Timer(25, child.kill)
            timer.start()

            def read():
                line = child.stdout.readline()
                self.assertTrue(line, "SDK child exited before checkpoint")
                return json.loads(line)

            def send(item):
                print(json.dumps(item), file=child.stdin, flush=True)

            def publish(revision, total, expect=200):
                self.assertEqual(lab.publish(offer(revision, total)), 1)
                status, body, headers = lab.delivered.get(timeout=5)
                self.assertEqual(status, expect)
                self.assertEqual(json.loads(body)["data"]["version"], revision)
                return body, headers

            try:
                lab.attach(read()["localPort"], fault)
                lab.publish(offer(1))
                send(
                    {"port": lab.store.server_port, "key": lab.user_key, "fault": fault}
                )
                if not fault:
                    self.assertEqual(read(), {"phase": "active"})
                    self.assertEqual(lab.verified, 2)
                    self.assertEqual(len(lab.live()), 1)
                    self.assertEqual(lab.publish(offer(1, 520000, sku="S")), 0)
                    body, headers = publish(2, 650000)
                    # Mutating the body must fail, even with an already seen ID.
                    changed = body.replace(b'"version":2', b'"version":8')
                    self.assertNotEqual(changed, body)
                    checks = [
                        _request(
                            lab.peer,
                            "POST",
                            "/events",
                            data,
                            headers,
                            expect_json=False,
                        )[0]
                        for data in (changed, body)
                    ]
                    self.assertEqual(checks, [401, 200])
                    publish(3, 900000)
                    send("updated")
                    self.assertEqual(read(), {"phase": "correction"})
                    publish(4, 680000)
                    send("eligible")
                    self.assertEqual(read(), {"phase": "received"})
                    publish(5, 620000)
                    send("further")
                self.assertEqual(read(), {"phase": "stopped"})
                outstanding = lab.live()
                self.assertEqual(len(outstanding), int(fault))
                if fault:
                    # SDK cancellation returned, but the merchant never got a successful stop.
                    publish(2, 650000, expect=503)
                    send("retry")
                    self.assertEqual(read(), {"phase": "retried"})
                self.assertEqual(lab.live(), [])
                self.assertEqual(lab.publish(offer(6, 550000)), 0)
                # Inspect even entries whose retry deadline is still in the future.
                with lab.flush_lock, lab.shop.transaction() as db:
                    queue = dict(
                        db.execute("SELECT state, count(*) FROM outbox GROUP BY state")
                    )
                    stored = db.execute(
                        "SELECT count(*) FROM subscriptions WHERE secret IS NOT NULL"
                    ).fetchone()[0]
                self.assertEqual(queue, {"cancelled": 1} if fault else {"accepted": 4})
                self.assertEqual(stored, 0)
                send("confirmed")
                report = read()
                self.assertEqual(child.wait(timeout=5), 0)
                self.assertEqual(report["stops"], [not fault, True])
                self.assertEqual(report["reads"], lab.counts["offer_reads"])
                self.assertEqual(lab.verified, 1 if fault else 2)
                self.assertEqual(
                    report["inbox"], [] if fault else [{"version": 4, "total": 680000}]
                )
                self.assertEqual(report["revisions"], [] if fault else [2, 3, 4, 5])
                self.assertEqual(report["polls"], 0)
                self.assertEqual(report["a2a_calls"], 0 if fault else 4)
                return {
                    "synthetic": True,
                    "fault": fault,
                    "outbox": queue,
                    "stored_secrets_after_cleanup": stored,
                    "verified_callbacks": lab.verified,
                    "subscriptions_after_client_cancel": len(outstanding),
                    "post_cancel_callback_status": 503 if fault else None,
                    "explicit_sdk_stop_retry": fault,
                    "subscriptions_after_cleanup": len(lab.live()),
                    "revised_body_status": None if fault else checks[0],
                    "duplicate_status": None if fault else checks[1],
                    **report,
                }
            finally:
                timer.cancel()
                if child.poll() is None:
                    child.terminate()

    def test_official_webhook(self):
        print(json.dumps(self.exercise(False), sort_keys=True))

    def test_missed_remote_cancel(self):
        print(json.dumps(self.exercise(True), sort_keys=True))


if __name__ == "__main__":
    unittest.main()
