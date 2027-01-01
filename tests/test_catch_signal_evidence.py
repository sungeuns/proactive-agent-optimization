"""Independent offline controls for measured clocks, evidence and comparisons."""

import base64
import os
import zlib
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from optional import catch_signal as verify
from optional import catch_signal_load as load
from optional import catch_signal_portal as portal


def pack(raw):
    return base64.b64encode(zlib.compress(raw)).decode("ascii")


class Evidence(TestCase):
    def test_publication_overlapping_a_read_has_no_partial_success(self):
        # A controlled way to get a 400 from a sound request. A station's
        # aggregate 400 count alone cannot identify this particular cause.
        raw = portal.kit.signal_examples()["Store.jsonl"]
        prior = raw.splitlines(keepends=True)[0]
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        public = root / "history"
        updated = root / "next"
        public.write_bytes(prior)
        updated.write_bytes(raw)
        app = load.wire.application("Store", public)
        request = load.wire.request("Store", prior)
        message = load.wire.wake.encode(request)
        before = public.stat()
        fstat = os.fstat
        statuses = []

        def during_read(fd):
            result = fstat(fd)
            if os.path.samestat(before, result) and updated.exists():
                os.replace(updated, public)
            return result

        def get():
            return b"".join(
                app(
                    load.environ(message),
                    lambda code, headers: statuses.append(code.split()[0]),
                )
            )

        with patch.object(os, "fstat", during_read):
            self.assertEqual(get(), b"")
        self.assertEqual(statuses, ["400"])
        complete, _ = load.wire.unpack(prior, request, get())
        self.assertEqual(statuses, ["400", "200"])
        self.assertEqual(complete, raw)

    def test_one_complete_canonical_trace(self):
        raw = verify.canonical({"cells": [1, 2]})
        self.assertEqual(verify.expand(pack(raw)), {"cells": [1, 2]})
        invalid = [
            "",
            "b!",
            pack(b"{}\n\n"),
            pack(b'{"k":1,"k":1}\n'),
            pack(b"[]\n"),
            pack(b"x" * (verify.BOUND + 1)),
            base64.b64encode(zlib.compress(raw)[:-1]).decode(),
            base64.b64encode(zlib.compress(raw) * 2).decode(),
            pack(raw) + "\n",
        ]
        for value in invalid:
            with (
                self.subTest(length=len(value)),
                self.assertRaises((ValueError, AssertionError)),
            ):
                verify.expand(value)

    def test_cadence_charges_skips_and_preserves_phase(self):
        valid = [(i * 300 + 25, i * 300 + 30) for i in range(1000)]
        verify.cadence(valid, 25, 0)
        crossing = [*valid[:-1], (299725, 300385)]
        self.assertEqual(verify.cadence(crossing, 25, 2), 2)
        with self.assertRaises((ValueError, AssertionError)):
            verify.cadence(valid, 25, 2)
        verify.cadence([(25, 440), *valid[2:]], 25, 1)
        for rows, start, skip in (
            (valid, 26, 0),
            (valid[2:], 25, 0),
            ([(25, 25)] * 1000, 25, 0),
            ([(25, 400), *valid[1:]], 25, 0),
        ):
            with (
                self.subTest(first=rows[0]),
                self.assertRaises((ValueError, AssertionError)),
            ):
                verify.cadence(rows, start, skip)

    def test_registration_read_timing_and_outage(self):
        row = {
            "enroll": [10, 0, "armed", 12],
            "reads": [
                [10 + sec * 1000, "repair", 0, 12 + sec * 1000]
                for sec in (30, 90, 150, 210, 270)
            ],
            "ticks": [],
            "changes": [],
            "skip": 0,
        }
        wave = {"start": 10, "round": 1, "down": 149990, "up": 152000}
        stats = Counter()
        self.assertEqual(verify.timeline(row, "echo", wave, stats, 0, {}), ([], 0))
        self.assertEqual((stats["failed_during_outage"], stats["repairs"]), (1, 5))
        for item in (
            [11, "open", 0, 20],
            [21, "repair", 0, 30],
            [30, "change", 1, 31],
            [30, "timer", 0, 40],
        ):
            with (
                self.subTest(item=item),
                self.assertRaises((ValueError, AssertionError)),
            ):
                clone = deepcopy(row)
                clone["reads"][0] = item
                clone["changes"] = [{}] if item[2] else []
                verify.timeline(
                    clone, "event", wave, Counter(), 0, {1: {"prepared": 32}}
                )
        stats = Counter()
        verify.timeline(row | {"reads": []}, "echo", wave, stats, 0, {})
        self.assertEqual(stats["missed_repairs"], 5)
        stat = {"sync": 4, "busy": 1, "bad": 0}
        verify.reconcile(stat, Counter(success=3))
        loss = Counter(success=2, failed_during_outage=1)
        verify.reconcile(stat, loss)
        self.assertEqual((loss["unconfirmed_min"], loss["unconfirmed_max"]), (1, 1))
        ambiguous = Counter(success=2, failed_during_outage=1)
        verify.reconcile(stat | {"bad": 1}, ambiguous)
        self.assertEqual(
            (ambiguous["unconfirmed_min"], ambiguous["unconfirmed_max"]), (0, 1)
        )
        with self.assertRaises((ValueError, AssertionError)):
            verify.reconcile(stat | {"bad": 1}, Counter(success=1))
        for e in (
            Counter(success=4),
            Counter(success=2),
            Counter(success=1, failed_during_outage=1),
        ):
            with self.assertRaises((ValueError, AssertionError)):
                verify.reconcile(stat, e)

    def test_comparisons_use_integer_costs_and_safety_veto(self):
        def group(count, size):
            return {
                "timely": count,
                "bytes": size,
                "wrong": 0,
                "duplicates": 0,
                "unsafe": 0,
            }

        test = {
            "poll-one": group(110, 1200),
            "poll-ready": group(111, 900),
            "echo-one": group(110, 100),
        }
        paired = verify.compare(test, "echo-one", ["poll-one"])
        all_controls = verify.compare(test, "echo-one", ["poll-one", "poll-ready"])
        self.assertTrue(paired["ten"])
        self.assertFalse(all_controls["ten"])
        self.assertEqual(all_controls["best_count"], 111)
        for cost, ten, hundred in [
            (120, True, False),
            (121, False, False),
            (12, True, True),
            (13, True, False),
        ]:
            test["echo-one"] = group(112, cost)
            verdict = verify.compare(test, "echo-one", ["poll-one"])
            self.assertEqual((verdict["ten"], verdict["hundred"]), (ten, hundred))
        for flag in ("wrong", "duplicates", "unsafe"):
            test["echo-one"] = group(112, 3) | {flag: 1}
            verdict = verify.compare(test, "echo-one", ["poll-one"])
            self.assertFalse(verdict["match"] or verdict["ten"] or verdict["hundred"])

    def test_added_delay_is_strict_at_claim_and_start(self):
        # The observation clock is truncated to seconds. The stored price
        # reached the seller 250ms after that second began.
        wave = {"start": 1, "drop": {"saved": 10250, "sale": 40000}}
        card = {
            "end": 10,
            "received": 10500,
            "watch": {"claimed_ms": 11250},
            "quote": {"start_before_ms": 11620},
        }
        score = {"timely": True, "margin_ms": 320}
        frame = {"sends": [[11400, 1, 11401]], "clear": 14930}
        self.assertEqual(portal.delay_boundary(card, wave, score, frame), 120)
        card["watch"]["claimed_ms"] = 10600
        self.assertEqual(portal.delay_boundary(card, wave, score, frame), 220)
        frame["clear"] = 15249
        self.assertEqual(
            portal.delay_boundary(card, wave, score | {"margin_ms": 1}, frame), 1
        )
        self.assertEqual(portal.delay_boundary(None, wave, {"timely": False}, {}), 0)

    def test_recompute_both_hours(self):
        for ready, total in [(False, 528), (True, 480)]:
            doc = verify.read(ready)
            audited = portal.summaries(doc, ready)
            groups = audited["groups"]
            self.assertEqual(sum(g["opportunities"] for g in groups.values()), total)
            self.assertEqual(len(audited["matched"]), 2 if ready else 0)
            for key, group in groups.items():
                rows = [r for case in group["runs"] for r in case]
                self.assertEqual(sum(r["timely"] for r in rows), group["timely"])
                self.assertEqual(
                    sum(r["timely"] and not r["unknown"] for r in rows),
                    group["strict_clear"],
                )
                self.assertEqual(group["bytes"], group["rx"] + group["tx"])
                self.assertEqual(group["open"], 0)
                if key in audited["matched"]:
                    self.assertEqual(
                        audited["matched"][key],
                        verify.compare(groups, key, [key.replace("echo", "poll")]),
                    )
                for row in rows:
                    self.assertEqual(row["timely"], row["boundary"] > 0)
                    if row["timely"]:
                        self.assertEqual(row["status"], "local_card")
                        self.assertLessEqual(row["received"], row["first_ms"])
            with verify.staged.layout() if ready else verify.nullcontext():
                wave = deepcopy(doc["waves"][0])
                label = next(iter(wave["scores"]))
                wave["scores"][label]["timely"] = not wave["scores"][label]["timely"]
                with self.assertRaises((ValueError, AssertionError)):
                    verify.frames(wave)
                if ready:
                    meta = verify.audit.merchant(doc)
                    commits = [doc["initial"]] + [
                        w[key]
                        for w in doc["waves"]
                        for key in ("rise", "drop")
                        if "receipt" in w[key]
                    ]
                    doc["preparation"]["poll-ready"]["rows"][0]["ready"] = doc[
                        "finished"
                    ]
                    with self.assertRaises((ValueError, AssertionError)):
                        verify.prep(doc, meta, dict(enumerate(commits, 1)))
        self.assertEqual(len(verify.run.LABELS), 44)
