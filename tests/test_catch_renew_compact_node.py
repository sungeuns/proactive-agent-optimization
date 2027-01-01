"""Node receiver comparisons over real stdout pipes and saved store views."""

import select
import subprocess
import time
import unittest

from optional import catch_renew_compact_node as node


class CompactNode(unittest.TestCase):
    def test_observed_trials(self):
        result = node.check()
        self.assertEqual(result["runs"], 60)
        self.assertEqual(result["compressedRuns"], 15)
        self.assertEqual(result["cli"], 6)
        self.assertEqual(
            result["nodeTests"], {"refused": 61, "splitPoints": 423, "truncated": 155}
        )
        saved = result["samples"]
        live = [saved[k] for k in node.observed.MAIN + node.observed.EXTRA]
        self.assertEqual(
            [sum(r[k] for r in live) for k in ("full", "delta", "holds")], [31, 6, 1]
        )
        self.assertEqual(
            [saved["bulk"][k] for k in ("full", "delta", "views")], [4, 33, 37]
        )
        self.assertEqual(saved["gap"]["views"], 1)
        self.assertEqual(saved["fresh"]["views"], 1)
        self.assertNotEqual(saved["gap"]["hash"], saved["fresh"]["hash"])

    def test_mismatched_prices(self):
        sample = node.Sample("wrong")
        source = node.simulated(0, [node.offer(7, 91000)])
        with node.publisher() as emit:
            sample.append(emit(source), node.simulated(0, [node.offer(7, 90000)]))
        with self.assertRaises(ValueError):
            node.verify([sample])

    def test_expired_row_rejects_batch(self):
        # Seller's clock is 1 second behind. No output, including the unexpired row.
        changed = node.offer(4)
        changed[-1] = node.T + 1
        source = node.simulated(0, [changed, node.offer(5)])
        sample = node.Sample("expired")
        with node.publisher() as emit:
            sample.raw.extend(emit(source))
        sample.dates.append((node.T + 1) * 1000)
        self.assertEqual(node.verify([sample]), 4)

    def test_fragments_hold_and_gap_on_open_pipe(self):
        with (
            node.publisher() as emit,
            subprocess.Popen(
                ["node", node.CLI],
                cwd=node.ROOT,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
            ) as proc,
        ):
            try:

                def transfer(send, expected, channel):
                    self.assertEqual(proc.stdin.write(send), len(send))
                    ready = select.select([proc.stdout, proc.stderr], [], [], 4)[0]
                    self.assertIn(channel, ready)
                    self.assertEqual(channel.readline(), expected)

                at = int(time.time())

                def row(uid, price):
                    return [
                        uid,
                        f"CL-{uid}",
                        120000,
                        price,
                        5000,
                        True,
                        price,
                        at - 2,
                        at + 150,
                    ]

                def msg(price):
                    rows = [row(1, price), row(2, 96000)]
                    payload = emit((None, None, at, None, rows))
                    expected = node.line(
                        {"v": 1, "at": at, "items": rows, "next": None, "more": False}
                    )
                    return payload, expected

                packet, expected = msg(95000)
                self.assertTrue(packet.startswith(b"data: [1,"))
                transfer(packet, expected, proc.stdout)
                packet, expected = msg(94000)
                self.assertTrue(packet.startswith(b"data: [2,"))
                self.assertEqual(proc.stdin.write(packet[:-1]), len(packet) - 1)
                self.assertEqual(
                    select.select([proc.stdout, proc.stderr], [], [], 0.03)[0], []
                )
                transfer(packet[-1:], expected, proc.stdout)
                transfer(emit(None), node.line({"status": "hold"}), proc.stderr)
                packet, expected = msg(93000)
                self.assertTrue(packet.startswith(b"data: [1,"))
                transfer(packet, expected, proc.stdout)
                msg(92000)
                packet, _ = msg(90000)
                self.assertTrue(packet.startswith(b"data: [2,"))
                transfer(packet, node.line({"status": "reconnect"}), proc.stderr)
                self.assertEqual(proc.wait(timeout=4), 2)
                self.assertEqual(proc.stdout.read(), b"")
            finally:
                if proc.poll() is None:
                    proc.kill()
