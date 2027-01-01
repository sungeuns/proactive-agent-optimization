"""Offline reconstruction from the saved WP-CLI samples. No live store required."""

import copy
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_clerk as proof
from tools import offerwatch_renew_clerk as host

pocket = proof.pocket


def collect(path, action, row, at=None):
    with patch.object(
        host.time,
        "time_ns",
        return_value=(at if at is not None else row[3]) * 1_000_000,
    ):
        return host.ledger(path, action, proof.encode(row))


class ClerkTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = proof.read()
        cls.raw = cls.record["raw"]
        cls.frames = cls.raw["frames"]
        cls.first = cls.frames[0]["zones"][0]["sample"]

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.path = self.dir / "history.db"

    def test_record(self):
        self.assertEqual(proof.main(["--rebuild"]), proof.OUT.read_bytes())
        self.assertEqual(proof.encode(proof.package(self.raw)), proof.OUT.read_bytes())
        self.assertEqual(json.loads(proof.main([]))["samples"], 24)
        self.assertEqual(proof.audit(self.record)["taken_once"], 3)
        for zone in proof.ZONES:
            self.assertEqual(
                proof.main(["--csv", zone]), self.raw["csv"][zone].encode()
            )
            self.assertEqual(
                proof.main(["--csv", zone, "4"]).decode(),
                proof.prefix(self.raw["csv"][zone], 4),
            )
        with self.assertRaises(ValueError):
            proof.main(["--csv", "04524", "0"])
        with self.assertRaises(SystemExit):
            proof.main(["--csv", "4524"])

    def test_isolated_cli(self):
        def command(action, raw=b""):
            return subprocess.run(
                [sys.executable, "-I", "-B", "-S", host.__file__, action, self.path],
                input=raw,
                capture_output=True,
                cwd=self.dir,
                timeout=10,
                check=False,
            )

        # Current synthetic data keep this CLI test independent of the archived clock.
        now = time.time_ns() // 1_000_000
        raw = proof.encode(["Example", "X-10", "04524", now, 10, 0, 1, now + 30000])
        created = command("init", raw)
        self.assertEqual((created.returncode, created.stderr), (0, b""))
        self.assertEqual(
            pocket.parse(created.stdout.decode())[1],
            [[1, now, 10, 0, True, now + 30000]],
        )
        for action in ("collect", "export"):
            result = command(action, raw)
            self.assertEqual((result.returncode, result.stdout), (0, created.stdout))
        for action in ("collect", "export"):
            refused = command(action, b"invalid")
            self.assertEqual(
                (refused.returncode, refused.stdout, refused.stderr),
                (2, b"", b"Clerk: hold\n"),
            )

    def test_exact_host_input_reconstructs_every_row_and_private_decision(self):
        self.assertEqual(self.roundtrip(False), [4839, 0, 0, 0])

    def test_sparse_then_full_recovery(self):
        self.assertEqual(self.roundtrip(True), [4839, 1254, 3157, 5])

    def roundtrip(self, sparse):
        csv_bytes = compact_bytes = recovery_bytes = repairs = 0
        for j, zone in enumerate(proof.ZONES):
            ledger = self.dir / (zone + ".db")
            account = self.dir / (zone + ".watch")
            for n, frame in enumerate(self.frames, 1):
                event = frame["zones"][j]
                row = event["sample"]
                at = event["client_at"]
                history = collect(ledger, "init" if n == 1 else "collect", row, at)
                self.assertEqual(history, proof.prefix(self.raw["csv"][zone], n))
                self.assertEqual(len(history), event["bytes"])
                self.assertEqual(collect(ledger, "collect", row, at), history)
                with patch.object(host.time, "time_ns", return_value=at * 1000000):
                    self.assertEqual(host.ledger(ledger, "export"), history)
                if n not in (1, 4, 7, 9, 12):
                    self.assertIsNone(event["sync"])
                    continue
                with patch.object(pocket, "now", return_value=at):
                    if n == 1:
                        result = pocket.start(account, history, 100000, True)
                    else:
                        csv_bytes += len(history)
                        if sparse:
                            payload = proof.postage.p.pack(
                                proof.postage.publish(history)
                            )
                            compact_bytes += len(payload)
                            result = pocket.sync(account, payload)
                            if result["status"] == "incomplete":
                                self.assertEqual(event["sync"], "skip")
                                recovery_bytes += len(history)
                                repairs += 1
                                result = pocket.sync(account, history)
                        else:
                            result = pocket.sync(account, history)
                self.assertEqual(result["status"], event["sync"])
                if result["status"] == "ask":
                    g = event["guest"]
                    code, unit, fee, total = g["cart"]
                    self.assertEqual((code, total), (201, unit + fee))
                    with patch.object(pocket, "now", return_value=g["finish"]):
                        verdict = pocket.confirm(
                            account,
                            {
                                "ticket": result["ticket"],
                                "scope": row[:3],
                                "revision": n,
                                "checked": g["finish"],
                                "unit": unit,
                                "fee": fee,
                                "available": True,
                                "until": row[-1],
                            },
                        )
                        self.assertEqual(
                            [verdict, pocket.take(account), pocket.take(account)],
                            event["receipt"],
                        )
            pocket.revoke(account)
        return [csv_bytes, compact_bytes, recovery_bytes, repairs]

    def test_missing_known_row_vs_missed_observation(self):
        csv = self.raw["csv"]["63122"]
        complete = proof.prefix(csv, 4)
        lines = complete.splitlines()
        incomplete = "\n".join(lines[:3] + lines[4:]) + "\n"
        scope, rows = pocket.parse(incomplete)
        self.assertEqual(
            proof.replay(rows), {"status": "incomplete", "missing": 1, "next": 3}
        )
        for n in (1, 2, 4):
            sample = self.frames[n - 1]["zones"][0]["sample"]
            output = collect(self.path, "init" if n == 1 else "collect", sample)
        # If never called, the host cannot detect the missing excursion itself.
        key, renumbered = pocket.parse(output)
        self.assertEqual(key, scope)
        self.assertEqual(renumbered[-1][0], 3)
        self.assertEqual(proof.replay(renumbered), {"status": "skip"})
        self.assertEqual(
            proof.replay(pocket.parse(complete)[1]), {"status": "ask", "revision": 4}
        )

    def test_rejections_stop_even_after_good_input(self):
        row = self.first
        other = self.frames[1]["zones"][0]["sample"]
        for i, raw in enumerate(
            [
                b"",
                b"x" * 513,
                b"null\n",
                b"[]\n",
                b"secret\n" + proof.encode(row),
                proof.encode(row) + proof.encode(other),
                proof.encode([*row[:5], -1, *row[6:]]),
                proof.encode([*row[:6], True, row[-1]]),
                proof.encode([*row[:5], 10, *row[6:]]),
                proof.encode([*other[:2], "04524", *other[3:]]),
                proof.encode([*row[:3], row[3] - 1, *row[4:7], row[-1] - 1]),
            ]
        ):
            with self.subTest(i=i):
                file = self.dir / f"halt-{i}"
                collect(file, "init", row)
                with patch.object(
                    host.time, "time_ns", return_value=other[3] * 1000000
                ):
                    with self.assertRaises(ValueError):
                        host.ledger(file, "collect", raw)
                    with self.assertRaises(ValueError):
                        host.ledger(file, "export")
                    with self.assertRaises(ValueError):
                        host.ledger(file, "collect", proof.encode(other))

    def test_expiry_and_clock_bounds(self):
        row = self.first
        self.assertTrue(collect(self.path, "init", row, row[-1] - 1001))
        for t in (row[3] - 1, row[-1] - 1000, row[-1], row[-1] + 1):
            with (
                patch.object(host.time, "time_ns", return_value=t * 1000000),
                self.assertRaises(ValueError),
            ):
                host.ledger(self.path, "export")
        for i, end in enumerate((row[3] + 1000, row[3] + 30001)):
            with self.assertRaises(ValueError):
                collect(self.dir / f"too-long-{i}", "init", row[:-1] + [end])

    def test_path_and_gap_guards(self):
        row = self.first
        collect(self.path, "init", row)
        with self.assertRaises(FileExistsError):
            collect(self.path, "init", row)
        link = self.dir / "link"
        link.symlink_to(self.path)
        with self.assertRaises(ValueError):
            collect(link, "collect", row)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            collect(self.path, "collect", row)
        self.path.chmod(0o600)
        con = sqlite3.connect(self.path)
        try:
            con.execute("UPDATE history SET rev=2")
            con.commit()
        finally:
            con.close()
        with self.assertRaises(ValueError):
            collect(self.path, "collect", row)
        shared = self.dir / "shared"
        shared.mkdir()
        shared.chmod(0o755)
        with self.assertRaises(ValueError):
            collect(shared / "state", "init", row)

    def test_tampered_observations_rejected_without_file_hash(self):
        for target, value in [
            (("frames", 2, "zones", 0, "sample", 5), 4000),
            (("frames", 3, "zones", 0, "sync"), "skip"),
            (("frames", 5, "zones", 0, "guest", "cart"), [201, 96000, 4000, 100000]),
            (("frames", 6, "edit", "counts"), [1, 1, 1]),
            (("frames", 8, "zones", 1, "receipt", 2), {"status": "ready"}),
            (("frames", 11, "zones", 0, "client_at"), self.first[3]),
            (("end", 1), 1),
            (("rejections", 0, 2), 1),
            (("stopped", 1, 0), 0),
        ]:
            with self.subTest(target=target):
                d = copy.deepcopy(self.raw)
                p = d
                for key in target[:-1]:
                    p = p[key]
                p[target[-1]] = value
                with self.assertRaises(ValueError):
                    proof.assess(d)


if __name__ == "__main__":
    unittest.main()
