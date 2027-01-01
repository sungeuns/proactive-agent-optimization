import json
import subprocess
import sys
import unittest
from collections import Counter

from optional import bell_bridge as b


class BellBridge(unittest.TestCase):
    def test_three_cold_runs_and_restart(self):
        data = json.loads(b.REPORT.read_bytes())
        self.assertEqual(data, b.report(data["runs"]))
        stats = data["latency_ms"]
        self.assertEqual(stats["burst"]["lines"], 480)
        for metrics in stats.values():
            self.assertLessEqual(0, metrics["p50"])
            self.assertLessEqual(metrics["p50"], metrics["p95"])
            self.assertLessEqual(metrics["p95"], metrics["max"])
        cases = data["restart_per_run"]
        self.assertEqual(cases["new_only"]["missed"], 6)
        self.assertEqual(cases["all"]["extra"], 185)
        self.assertEqual(cases["resume"], {"missed": 0, "extra": 0, "received": 14})
        for run in data["runs"]:
            burst = run["stdin"]["online"][25:185]
            counts = Counter(h for _, h in burst)
            self.assertEqual(Counter(counts.values()), Counter({1: 96, 2: 32}))
            self.assertEqual(run["ack"], 21985)

    def test_transcript_rejects_swapped_rows_and_changed_checkpoint(self):
        run = json.loads(b.REPORT.read_bytes())["runs"][0]
        run["ack"] += 1
        with self.assertRaises(ValueError):
            b.check_run(run)
        run["ack"] -= 1
        swap = run["stdin"]["resume"]
        swap[0][1], swap[1][1] = swap[1][1], swap[0][1]
        with self.assertRaises(ValueError):
            b.check_run(run)

    def test_real_receiver_keeps_missing_total_and_partial_json_distinct(self):
        lines = [b.wire(b.event(1800000000123, price=flag)) for flag in (True, False)]
        lines.append(b'{"origin":\n')
        proc = subprocess.run(
            [sys.executable, "-IB", b.__file__, "--receive"],
            input=b"".join(lines),
            capture_output=True,
            check=True,
            timeout=5,
        )
        rows = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual([v[3] for v in rows], list(map(len, lines)))
        self.assertEqual(rows[0][2]["total"], 100000)
        self.assertNotIn("total", rows[1][2])
        self.assertIsNone(rows[-1][2])

    def test_utf8_probe_is_not_a_reference_sku(self):
        for run in json.loads(b.REPORT.read_bytes())["runs"]:
            whole, split, escaped, partial = run["probes"]
            self.assertEqual(whole, escaped)
            self.assertEqual(whole["product"][1], "실험-B")
            self.assertNotEqual(whole, split)
            self.assertIn("\ufffd", split["product"][1])
            self.assertIsNone(partial)
