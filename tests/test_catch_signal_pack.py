"""Check reconstructed prices and byte calculations without a website or merchant."""

from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from optional import catch_signal_pack as p


class Pack(TestCase):
    def test_every_transition_reaches_the_original_verifier(self):
        journal = p.audit.read(False)["journal"].encode("ascii")
        path = Path(self.enterContext(TemporaryDirectory())).resolve() / "history"
        prior = b""
        for line in journal.splitlines(keepends=True):
            current = prior + line
            path.write_bytes(current)
            for base in (prior, current):
                last = None
                if base:
                    meta = p.wire.wake.source.metadata(base, p.SERIES)
                    last = {
                        "size": len(base),
                        "end": meta["end"],
                        "sha256": meta["sha256"],
                    }
                row = p.wire.request(p.SERIES, base)
                expected = p.wire.packet(p.SERIES, path, p.encode(row))
                for method in p.METHODS:
                    kind, body = p.request_body(row, method, last)
                    read = p.restore_request(kind, body, last)
                    self.assertEqual(read, row)
                    kind, body = p.reply_body(expected, read, method, last)
                    self.assertEqual(
                        kind == b"U", base == current and method == "repeat"
                    )
                    restored = p.restore_reply(kind, body, row, last)
                    self.assertEqual(restored, expected)
                    self.assertEqual(p.wire.unpack(base, row, restored)[0], current)
            prior = current
        self.assertEqual(journal, prior)

    def test_wrong_receipt_or_missing_history_cannot_advance(self):
        raw = p.audit.read(False)["journal"].encode("ascii")
        path = Path(self.enterContext(TemporaryDirectory())).resolve() / "history"
        path.write_bytes(raw)
        info = p.wire.wake.source.metadata(raw, p.SERIES)
        last = {"size": len(raw), "end": info["end"], "sha256": info["sha256"]}
        row = p.wire.request(p.SERIES, raw)
        packet = p.wire.packet(p.SERIES, path, p.encode(row))
        tag, body = p.reply_body(packet, row, "repeat", last)
        self.assertEqual(tag, b"U")
        for context in (None, last | {"size": 1}, last | {"sha256": "0" * 64}):
            with self.assertRaises(ValueError):
                p.restore_reply(tag, body, row, context)
        with self.assertRaises(ValueError):
            p.restore_request(b"D", body, None)
        with self.assertRaises(ValueError):
            p.restore_reply(tag, body, p.wire.request(p.SERIES, raw), last)
        stale = p.restore_reply(tag, body, row, last | {"end": info["end"] - 1})
        with self.assertRaises(ValueError):
            p.wire.unpack(raw, row, stale)
        for method in ("packed", "repeat"):
            with self.assertRaises(ValueError):
                p.reply_body(packet, row | {"offset": 0}, method, last)

    def test_packet_framing_rejects_unknown_or_partial_records(self):
        record = p.packet(b"R", b"ok")
        self.assertEqual(p.unpack(record, b"R"), b"ok")
        for invalid in (b"", record[:1], record[:-1], record + b"!", record * 2):
            with self.assertRaises(ValueError):
                p.unpack(invalid, b"R")
        with self.assertRaises(ValueError):
            p.unpack(record, b"S")
        with self.assertRaises(ValueError):
            p.packet(b"A", b"x" * 16382)

    def test_boundaries_by_direct_enumeration(self):
        for period in p.PERIODS:
            pulses = sorted([30000] + list(range(2500, 60000, period * 1000)))
            waits = []
            for at in range(60000):
                later = next((t for t in pulses if t >= at), 60000 + pulses[0])
                waits.append(later - at)
            self.assertEqual(
                p.sensitivity(period),
                {"possible": sum(d < 1370 for d in waits), "max_wait": max(waits)},
            )

    def test_frozen_totals_and_balanced_controls(self):
        record = p.read()
        groups = p.grade(record)
        self.assertEqual(len(groups), 30)
        for method in p.METHODS:
            for n in (1, 10):
                control = groups[f"{method}/poll-{n}/0"]["bytes"]
                sequence = [groups[f"{method}/echo-{n}/{s}"] for s in p.PERIODS]
                self.assertEqual(len({k["opening"] for k in sequence}), 1)
                self.assertEqual(len({k["checks"] for k in sequence}), 1)
                self.assertEqual(len({k["sync"] for k in sequence}), 1)
                self.assertTrue(
                    all(x["bytes"] > y["bytes"] for x, y in pairwise(sequence))
                )
                for row in sequence:
                    self.assertEqual(row["matched"], control)
                    self.assertEqual(row["hundred"], 100 * row["bytes"] <= control)
                    self.assertEqual(row["ten"], 10 * row["bytes"] <= control)
                    self.assertFalse(row["hundred"])
                    self.assertFalse(row["vs_prior_100"])
        entry = record["cases"]["repeat/echo-10/5"]["devices"][2]
        entry["advance"] -= 1
        with self.assertRaises(ValueError):
            p.grade(record)
