"""Compare a single merged review with committed full and partial file reads."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_board as trial
from tools import lantern_latch_pulse_gap_board as b
from tools import lantern_latch_pulse_gap_cli as cli

g = b.gap
sheets = list(cli.examples())


def line(a, z, series="shop"):
    return g.build(series, a, sheets[a - 1 : z]) + b"\n"


def alter(raw, key, value):
    doc = g._unpack(raw)[0]
    doc["high"][key] = value
    return g._pack(doc) + b"\n"


class Board(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name).resolve()
        self.db = self.enroll("main")

    def enroll(self, name, cap=100000):
        path = self.folder / name
        g.enroll(path, "shop", 1, dict.fromkeys(cli.EXAMPLE_CAPS, cap), sheets[0])
        return path

    def state(self):
        with b.p.locked(self.db, g.ROLE) as state:
            return deepcopy(state)

    def check_rollback(self, token, raw, offset=None):
        before = self.state()
        with self.assertRaises(ValueError):
            b.sync(self.db, token, raw, offset)
        self.assertEqual(self.state(), before)

    def test_canonical_envelopes_only(self):
        raw = line(1, 3)
        for bad in (
            b"",
            raw[:-1],
            raw[:-1] + b"\r\n",
            raw + b"\n",
            b" " + raw,
            b"\xef\xbb\xbf" + raw,
            raw + raw,
            raw + line(3, 4, "other"),
            raw + line(4, 5),
        ):
            with self.assertRaises(ValueError):
                b.seal(bad)
        token = b.seal(raw)
        for bad in (
            None,
            1,
            token + "\n",
            token.upper(),
            "0" + token,
            token.replace(".1.", ".0."),
            token + "0",
            token[:-1],
            "3.0.1." + "a" * 64,
        ):
            self.check_rollback(bad, raw)

    def test_every_partition_same_as_one_review_for_four_budgets(self):
        for mask in range(8):
            cuts = [1] + [i + 2 for i in range(3) if mask & (1 << i)] + [5]
            raw = b"".join(line(a, z) for a, z in pairwise(cuts))
            token = b.seal(raw)
            for cap in (98000, 99000, 100000, 111000):
                db = self.enroll(f"{mask}_{cap}", cap)
                ref = self.enroll(f"ref{mask}_{cap}", cap)
                actual = b.sync(db, token, raw)
                expected = g.review(ref, 5, line(1, 5))
                self.assertEqual(
                    actual | {"receipt": bool(actual["receipt"])},
                    expected | {"receipt": bool(expected["receipt"])},
                )
                with b.p.locked(db, g.ROLE) as state:
                    self.assertEqual(state["stamp"], g._unpack(line(1, 5))[1])
                self.assertNotIn("TEA", actual["new"])
                self.assertEqual(
                    b.sync(db, token, raw), actual | {"status": "duplicate", "new": []}
                )

    def test_changed_prefix_even_with_same_edge_and_size_is_refused(self):
        prefix = line(1, 3)
        b.sync(self.db, b.seal(prefix), prefix)
        changed = alter(prefix, "BOOK", 111000)
        self.assertEqual(len(prefix), len(changed))
        for extra in (b"", line(3, 5)):
            self.check_rollback(b.seal(changed + extra), changed + extra)
            self.check_rollback(b.seal(changed + extra), extra, len(prefix))
        self.assertEqual(
            b.sync(self.db, b.seal(prefix + line(3, 5)), line(3, 5), len(prefix))[
                "new"
            ],
            ["MUG"],
        )

    def test_bad_high_cannot_be_hidden_by_later_maximum(self):
        prefix = line(1, 2)
        b.sync(self.db, b.seal(prefix), prefix)
        tip = b.parse(b.seal(prefix))
        # Two-step range has a self-consistent checksum but understates TEA at its opening.
        bad = alter(line(2, 4), "TEA", 98000)
        self.assertGreater(g._unpack(line(4, 5))[0]["high"]["TEA"], 98000)
        for tail in (bad + line(4, 5), line(2, 4, "other"), line(3, 5)):
            chain = tip.chain
            for raw in tail.splitlines():
                chain = b.p.digest([chain, g._unpack(raw)[1]])
            last = g._unpack(tail.splitlines()[-1])[0]["last"][0]
            forged = b.Tip(last, len(prefix + tail), 1 + len(tail.splitlines()), chain)
            self.check_rollback(forged.token(), tail, len(prefix))
        with self.assertRaises(ValueError):
            b.seal(prefix + bad + line(4, 5))

    def test_limits_apply_across_restarts(self):
        left, right = line(1, 3), line(3, 5)
        raw = left + right
        token = b.seal(raw)
        b.sync(self.db, b.seal(left), left)
        for name, n in (("MAX_RECORDS", 1), ("MAX_BYTES", len(raw) - 1)):
            with patch.object(b, name, n):
                with self.assertRaises(ValueError):
                    b.seal(raw)
                self.check_rollback(token, right, len(left))
        with patch.object(b, "MAX_RECORDS", 2), patch.object(b, "MAX_BYTES", len(raw)):
            self.assertEqual(b.sync(self.db, token, right, len(left))["through"], 5)

    def test_receipt_and_cursor_commit_together(self):
        raw = line(1, 3)
        token = b.seal(raw)
        with patch.object(b.secrets, "token_hex", side_effect=ValueError):
            self.check_rollback(token, raw)
        with ThreadPoolExecutor(3) as workers:
            replies = list(workers.map(lambda _: b.sync(self.db, token, raw), range(3)))
        self.assertEqual(
            sorted(r["status"] for r in replies), ["duplicate", "duplicate", "updated"]
        )
        self.assertEqual(len({r["receipt"] for r in replies}), 1)
        self.assertEqual(b.cursor(self.db)["token"], token)
        self.assertEqual(sum(len(r["new"]) for r in replies), 3)

    def test_checked_application_totals(self):
        doc = trial.read()
        self.assertEqual(doc["normal"]["history"], 51)
        self.assertEqual(doc["outage"]["history"], 46)
        for key in ("suffix_bytes", "history", "updates", "retries"):
            altered = deepcopy(doc)
            altered["normal"][key] += 1
            with self.assertRaises(ValueError):
                trial.check(altered)
