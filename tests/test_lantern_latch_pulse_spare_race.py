"""Competing local checks of one offer. Markers stand in for display calls."""

import json
import os
import select
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import lantern_latch_pulse_gate as gate
from tools import lantern_latch_pulse_pace_direct as sparse

ROOT = Path(__file__).resolve().parents[1]
REQUEST = {
    "series": "Example",
    "through": 2,
    "deadline": 13000,
    "carts": {
        "BOOK": {
            "sku": "BOOK",
            "unit": 95000,
            "fee": 4000,
            "total": 99000,
            "quantity": 1,
            "stock": True,
            "currency": "KRW",
            "at": 10500,
            "end": 10800,
            "until": 13000,
        }
    },
}


def worker(path, mode):
    """Run inside a fresh interpreter. Exit abruptly only in these children."""
    permissions = iter([mode != "denied", mode != "revoke"])

    def emit(items, limit):
        if mode == "before":
            os._exit(71)
        record = json.dumps([os.getpid(), items, limit]) + "\n"
        with open("display.log", "ab", buffering=0) as output:
            output.write(record.encode())
            os.fsync(output.fileno())
        if mode == "after":
            os._exit(72)
        return mode != "no_ack"

    # Freeze only the domain clock so process startup cannot stale the cart.
    with patch.object(gate.f, "now", return_value=11000):
        print("ready", flush=True)
        sys.stdin.buffer.read(1)
        result = sparse.deliver(path, REQUEST, emit, allowed=lambda: next(permissions))
        print(result["status"])


class ProcessClaims(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.device = self.prepare("shared.db")

    def prepare(self, name):
        path = self.root / name
        old = {"BOOK": 105000}
        with patch.object(sparse.p.f, "now", return_value=11000):
            sparse.enroll(path, "Example", {"BOOK": 100000}, 1, 9000, old)
            raw = sparse.encode(2, 10000, 13000, old, {"BOOK": 99000})
            reply = sparse.receive(path, "Example", 2, raw)
        self.assertEqual(
            reply["pending"], {"BOOK": {"origin": 2, "through": 2, "total": 99000}}
        )
        return path

    def state(self):
        with sparse.p.locked(self.device, "agent") as state:
            return state

    def markers(self):
        log = self.root / "display.log"
        entries = (
            [json.loads(line) for line in log.read_bytes().splitlines()]
            if log.exists()
            else []
        )
        for pid, items, limit in entries:
            self.assertNotEqual(pid, os.getpid())
            self.assertEqual(items, [["BOOK", 99000]])
            self.assertEqual(limit, 12100)
        return [row[0] for row in entries]

    def compete(self, *paths, mode="accept", withdraw=False):
        # All children inherit the same pipe. Closing its only writer releases
        # them together after every interpreter has loaded the production gate.
        code = (
            "import sys; sys.path.insert(0,sys.argv[1]); "
            "from tests.test_lantern_latch_pulse_spare_race import worker; "
            "worker(*sys.argv[2:])"
        )
        with ExitStack() as stack:
            read_fd, write_fd = os.pipe()
            stack.callback(os.close, read_fd)
            writer = stack.enter_context(os.fdopen(write_fd, "wb"))
            children = []
            try:
                for path in paths:
                    proc = stack.enter_context(
                        subprocess.Popen(
                            [
                                sys.executable,
                                "-I",
                                "-B",
                                "-c",
                                code,
                                str(ROOT),
                                str(path),
                                mode,
                            ],
                            cwd=self.root,
                            stdin=read_fd,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                        )
                    )
                    children.append(proc)
                for child in children:
                    self.assertTrue(select.select([child.stdout], [], [], 10)[0])
                    self.assertEqual(child.stdout.readline(), b"ready\n")
                if withdraw:
                    self.assertEqual(
                        sparse.p.withdraw(self.device)["status"], "withdrawn"
                    )
                writer.close()
                statuses = []
                for child in children:
                    out, err = child.communicate(timeout=10)
                    self.assertEqual(
                        child.returncode, {"before": 71, "after": 72}.get(mode, 0), err
                    )
                    self.assertEqual(err, b"")
                    statuses.append(out.decode().strip())
                return statuses
            finally:
                for child in children:
                    if child.poll() is None:
                        child.kill()

    def test_two_processes_share_one_claim_when_the_owner_database_is_shared(self):
        self.assertCountEqual(
            self.compete(self.device, self.device), ["accepted", "empty"]
        )
        self.assertEqual(self.state()["handoffs"], {"BOOK": [2, 99000, 2, "accepted"]})
        self.assertEqual(self.state()["pending"], {})
        self.assertEqual(self.compete(self.device), ["empty"])
        self.assertEqual(len(self.markers()), 1)

    def test_two_databases_for_the_same_offer_allow_a_duplicate(self):
        other = self.prepare("independent.db")
        self.assertEqual(self.compete(self.device, other), ["accepted", "accepted"])
        pids = self.markers()
        self.assertEqual(len(pids), 2)
        self.assertEqual(len(set(pids)), 2)

    def test_crash_after_claim_before_display_loses_one_offer(self):
        self.compete(self.device, mode="before")
        self.assertEqual(self.state()["handoffs"], {"BOOK": [2, 99000, 2, "uncertain"]})
        self.assertEqual(self.state()["pending"], {})
        self.assertEqual(self.compete(self.device), ["empty"])
        self.assertEqual(self.markers(), [])

    def test_display_before_crash_is_not_repeated_on_reopen(self):
        self.compete(self.device, mode="after")
        self.assertEqual(self.state()["handoffs"]["BOOK"][-1], "uncertain")
        self.assertEqual(self.compete(self.device), ["empty"])
        self.assertEqual(len(self.markers()), 1)

    def test_missing_ack_after_display_is_not_retried(self):
        self.assertEqual(self.compete(self.device, mode="no_ack"), ["uncertain"])
        self.assertEqual(self.compete(self.device), ["empty"])
        self.assertEqual(len(self.markers()), 1)

    def test_permission_denial_and_withdrawal_before_claim(self):
        self.assertEqual(self.compete(self.device, mode="denied"), ["denied"])
        self.assertIn("BOOK", self.state()["pending"])
        self.assertNotIn("handoffs", self.state())
        self.assertEqual(
            self.compete(self.device, self.device, withdraw=True),
            ["withdrawn", "withdrawn"],
        )
        self.assertEqual(self.state(), {"closed": True, "head": [2]})
        self.assertEqual(self.markers(), [])

    def test_permission_revocation_after_claim_suppresses_emission(self):
        self.assertEqual(self.compete(self.device, mode="revoke"), ["uncertain"])
        self.assertEqual(self.compete(self.device), ["empty"])
        self.assertEqual(self.markers(), [])
