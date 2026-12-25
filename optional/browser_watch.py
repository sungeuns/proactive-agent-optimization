"""Disposable local personal agent for the browser experiment.

The harness uses process pipes for lab control and wake-up messages. No
listening control endpoint, browser secrets or persistent customer state.
"""

import json
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.openclaw import LocalRelay
from pao.core import require
from pao.demo import offer

BASE = 1800000000
OUT = threading.Lock()


def emit(**data):
    with OUT:
        print(json.dumps(data), flush=True)


class BrowserRelay(LocalRelay):
    def __init__(self, folder):
        super().__init__(folder)
        self.now = BASE
        self.clock = self.agent.clock = self.shop.clock = lambda: self.now
        self.auto = True
        self.processed = threading.Event()
        self.sid = None
        self.last_revision = 1

    def post_hint(self, body, headers, *, verification=False):
        status, result = super().post_hint(body, headers, verification=verification)
        if not verification and status == 200:
            if self.pending and self.pending[0]["event_id"] == headers["webhook-id"]:
                emit(wake=True)
            self.processed.set()
        return status, result

    def forward(self, port, token, row):
        # LocalRelay.drain performs a final authenticated MCP read and checks
        # revision equality, exact amount, consent, expiry and revocation.
        return {k: row[k] for k in ("sku", "currency", "total", "version")}

    def execute(self, request):
        command = request["op"]
        if command == "approve":
            require(self.sid is None and request["approved"] is True)
            require(
                request["proposal"]
                == {
                    "merchant": "demo",
                    "sku": "Q",
                    "currency": "KRW",
                    "version": 1,
                    "state": "proposal",
                }
            )
            self.sid = self.watch(approved=True, ttl=60)
            return "active"
        if command == "stop":
            require(self.sid is not None)
            self.revoke(self.sid)
            return "stopped"
        if command == "expire":
            self.now = BASE + 60
            return "elapsed"
        if command == "drain":
            return self.drain(None, None)
        if command == "count":
            return {
                "reads": self.counts["offer_reads"],
                "webhooks": self.counts["attempts"],
                "verified": self.counts["verified"],
                "receipts": len(self.agent.receipts()),
            }
        require(command == "publish")
        total, stock, sku = {
            "sale": (650000, True, "Q"),
            "sold_out": (650000, False, "Q"),
            "corrected": (820000, True, "Q"),
            "sibling": (450000, True, "K"),
            "at_limit": (700000, True, "Q"),
        }[request["event"]]
        self.last_revision += 1
        self.processed.clear()
        queued = self.publish(
            offer(self.last_revision, total, sku=sku, stock=stock, until=self.now + 120)
        )
        # Synchronize the test only. Delivery is started by the transaction's
        # wake signal in the normal background worker, without a manual flush.
        if queued:
            require(queued == 1 and self.processed.wait(10), "no acknowledgement")
        return queued


def main():
    root = Path(__file__).resolve().parents[1] / "artifacts"
    root.mkdir(exist_ok=True)
    with (
        TemporaryDirectory(dir=root, prefix="browser-") as folder,
        BrowserRelay(folder) as lab,
    ):
        lab.publish(offer(1, until=BASE + 120))
        emit(port=lab.store.server_port, clock=BASE)
        for line in sys.stdin:
            request = json.loads(line)
            emit(id=request["id"], result=lab.execute(request))


if __name__ == "__main__":
    main()
