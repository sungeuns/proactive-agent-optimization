"""Three-second paired markup experiment and independent inbox reclassification."""

import csv
import io
import json
import unittest
from collections import defaultdict
from datetime import datetime, timedelta
from itertools import product

from optional import catch_markup_trial as trial


def parse(raw):
    return list(csv.DictReader(io.StringIO(raw)))


def iso(value):
    return datetime.fromisoformat(value)


class MarkupTrial(unittest.TestCase):
    def test_projection_and_commercial_parity(self):
        for case, rev in product(trial.CASES, (1, 2)):
            doc = trial.pages(case, trial.FIRST, rev)
            left, _, tag = doc["B"].partition(b'<script type="application/ld+json">')
            block, _, right = tag.partition(b"</script>")
            self.assertTrue(block)
            self.assertEqual(left + right, doc["A"])
            item = json.loads(block)
            offer = item["offers"]
            self.assertEqual(item["sku"], "Q")
            self.assertEqual(offer["priceCurrency"], "KRW")
            self.assertIn(f"₩{int(offer['price']):,}".encode(), doc["A"])

    def test_projection_rejects_other_interventions(self):
        pair = trial.pages(trial.CASES[0], trial.FIRST, 2)
        a, b = pair["A"], pair["B"]
        for mutated in (
            a,
            b + b" ",
            b.replace(b"700000", b"699999"),
            b.replace(b"KRW", b"USD"),
            b.replace(b"Q", b"R", 1),
            b + b'<script type="application/ld+json">{}</script>',
        ):
            with self.assertRaises(ValueError):
                trial.parity(a, mutated)

    def test_fallback_needs_same_offer_and_stock(self):
        page = trial.pages(trial.Case("renamed"), trial.FIRST, 2)
        self.assertIsNone(trial.read(page["A"], "adaptive"))
        self.assertEqual(trial.read(page["B"], "adaptive"), 700000)
        for bad in (
            page["B"].replace(b"700000", b"650000"),
            page["B"].replace(b"InStock", b"OutOfStock"),
            page["B"].replace(b"KRW", b"USD"),
            page["B"].replace("무료 배송".encode(), "배송비 별도".encode()),
        ):
            self.assertIsNone(trial.read(bad, "adaptive"))
        for body in page.values():
            self.assertEqual(trial.read(body, "visible"), 700000)
        with self.assertRaises(ValueError):
            trial.files("unexpected")

    def test_trace_budget_and_headers(self):
        ledger, reads = trial.files()
        self.assertEqual(
            ledger.splitlines()[0],
            (trial.ROOT / "pilot/observations.csv").read_text().splitlines()[0],
        )
        self.assertEqual(
            reads.splitlines()[0],
            "run_id,ordinal,attempts,read_limit,requested_at_utc,responded_at_utc,revision,visible_key,surface",
        )
        self.assertEqual(len(parse(ledger)), 28)
        self.assertEqual(len(parse(reads)), 56)
        by_run = defaultdict(list)
        for row in parse(reads):
            by_run[row["run_id"]].append(row)
        for result in parse(ledger):
            a, b = by_run.pop(result["run_id"])
            self.assertEqual([a["ordinal"], b["ordinal"]], ["1", "2"])
            self.assertEqual(result["read_count"], "1")
            self.assertEqual(result["read_at_utc"], b["requested_at_utc"])
            t = iso(result["truth_start_utc"])
            self.assertEqual(t, iso(result["visible_at_utc"]))
            self.assertEqual(iso(result["truth_end_utc"]) - t, timedelta(seconds=3))
            self.assertLess(iso(a["requested_at_utc"]), t)
            self.assertGreater(iso(b["requested_at_utc"]), t)
            for attempt in (a, b):
                self.assertEqual(
                    (attempt["attempts"], attempt["read_limit"]), ("2", "2")
                )
                self.assertEqual(
                    iso(attempt["responded_at_utc"]) - iso(attempt["requested_at_utc"]),
                    timedelta(milliseconds=100),
                )
            if result["received_at_utc"]:
                self.assertEqual(b["responded_at_utc"], result["sent_at_utc"])
                self.assertEqual(
                    iso(result["received_at_utc"]) - iso(result["sent_at_utc"]),
                    timedelta(milliseconds=50),
                )
        self.assertFalse(by_run)

    def test_boundary_and_controls(self):
        rows = {r["run_id"]: r for r in parse(trial.files()[0])}
        for pair, delta in (("p02", -1), ("p03", 0), ("p04", 1)):
            for arm in "AB":
                row = rows[pair + arm]
                self.assertEqual(
                    iso(row["received_at_utc"]) - iso(row["truth_end_utc"]),
                    timedelta(microseconds=delta),
                )
        for arm in "AB":
            self.assertEqual(rows["p13" + arm]["evidence_status"], "silent")
            fault = rows["p14" + arm]
            self.assertEqual(fault["qualifies"], "false")
            self.assertEqual(fault["evidence_status"], "received")
            self.assertNotEqual(
                fault["observed_total_krw"], fault["expected_total_krw"]
            )

    def test_independent_matched_counts(self):
        for policy in trial.POLICIES:
            ledger, reads = map(parse, trial.files(policy))
            totals = defaultdict(int)
            for i in range(0, len(ledger), 2):
                a, b = ledger[i : i + 2]
                self.assertEqual(a["pair_id"], b["pair_id"])
                if a["qualifies"] != "true":
                    continue
                left, right = [
                    [
                        tuple(
                            r[k]
                            for k in ("requested_at_utc", "revision", "visible_key")
                        )
                        for r in reads
                        if r["run_id"] == result["run_id"]
                    ]
                    for result in (a, b)
                ]
                if left != right:
                    continue
                hits = [
                    r["arm"]
                    for r in (a, b)
                    if r["received_at_utc"]
                    and r["truth_start_utc"]
                    <= r["received_at_utc"]
                    < r["truth_end_utc"]
                    and r["observed_sku"] == r["sku"]
                    and r["observed_total_krw"] == r["expected_total_krw"]
                ]
                totals["".join(hits)] += 1
            expected = (
                {"AB": 2, "B": 2, "": 4} if policy == "adaptive" else {"AB": 4, "": 4}
            )
            self.assertEqual(totals, expected)
            groups = trial.report()["policies"][policy]["groups"]
            self.assertEqual(groups["matched"]["both"], totals["AB"])
            for name in ("different_revision", "request_skew"):
                self.assertEqual(
                    (groups[name]["A_only"], groups[name]["B_only"]), (1, 1)
                )
        self.assertEqual(trial.files()[1], trial.files("visible")[1])

    def test_only_summary_is_saved(self):
        raw = trial.OUT.read_bytes()
        self.assertEqual(json.loads(raw), trial.report())
        self.assertNotIn(b"p01A", raw)
        self.assertNotIn(b"received_at_utc", raw)
