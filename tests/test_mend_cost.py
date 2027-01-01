"""Calendar transport, date boundaries and offline ledger checks."""

import json
import unittest
import zlib
from datetime import date

from optional import mend_cost as m
from optional.change_history import Offer


def day(i):
    return date(2026, 12, i)


def offer(end, terms=b"stable"):
    return Offer(day(1), day(end), terms)


class CalendarDelivery(unittest.TestCase):
    def test_ambiguous_key_does_not_overwrite_accepted_terms(self):
        collector = m.Prices()
        base = {
            "chainid": "9",
            "storeid": "1",
            "promotionid": "0",
            "promotionstartdate": "2026-12-10",
            "promotionenddate": "2026-12-12",
            "promotionupdatetime": "2026-12-09",
            "promotionitems": "valid",
        }
        collector.add(base)
        collector.add(dict(base, promotionupdatetime="2026-12-10"))
        self.assertEqual(len(collector), 1)
        collector.add(dict(base, promotionitems="mismatch"))
        self.assertCountEqual(collector.values(), ["valid", "mismatch"])

    def test_add_drop_reorder_and_resume(self):
        prior = {"a": [1, 2], "b": [2, 3], "z": [4, 9]}
        expected = {"b": [2, 3], "c": [6, 8], "z": [4, 8]}
        base = b"fresh"
        patch = m.frame(base, prior, expected, False)
        self.assertEqual(json.loads(patch)[3], [[1, 6, 8], [2, 4, 8]])
        self.assertEqual(m.restore(base, list(expected), prior, patch), expected)
        for received, state in ((b"stale", prior), (base, {}), (base, {"b": [2, 7]})):
            with self.assertRaises(ValueError):
                m.restore(received, list(expected), state, patch)
        self.assertEqual(
            m.restore(base, list(expected), {}, m.frame(base, {}, expected, True)),
            expected,
        )
        self.assertEqual(prior["z"], [4, 9])

    def test_reject_missing_duplicate_and_malformed_rows(self):
        expected = {"a": [1, 2], "b": [3, 4]}
        prior = {"a": [1, 2], "b": [3, 5]}
        base = b"v2"
        patch = json.loads(m.frame(base, prior, expected, False))
        for rows in (
            [],
            [[1, 3, 4]] * 2,
            [[True, 3, 4]],
            [[2, 3, 4]],
            [[-1, 3, 4]],
            [[1, 4, 3]],
            [[1, 3]],
            [[]],
            None,
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                m.restore(base, list(expected), prior, m.pack(patch[:3] + [rows]))
        with self.assertRaises(ValueError):
            m.restore(base, ["b", "a"], prior, m.pack(patch))
        for pair in ([1, 1], [1, True], [0, 3], [1, date.max.toordinal() + 1]):
            with self.assertRaises(ValueError):
                m.restore(base, ["x"], {}, m.frame(base, {}, {"x": pair}, True))

    def test_calendar_must_remain_stable_until_read(self):
        a = {k: offer(9) for k in "abcde"}
        b = {
            "a": offer(6),
            "b": offer(5),
            "c": offer(7),
            "d": offer(4, b"other"),
            "e": offer(3),
        }
        c = {"a": offer(6), "b": offer(5), "c": offer(7, b"other")}
        d = {"b": offer(5), "c": offer(7)}
        # Changed terms, boundary date or a gap disqualify later observations.
        self.assertEqual(
            m.windows([(day(2), a), (day(3), b), (day(5), c), (day(6), d)]),
            [{}, {"2": 1, "1": 2}, {}, {}],
        )

    def test_bundled_stream_is_one_gzip_decoding_to_identical_json(self):
        key = ("1", "2", "3")
        prices = {key: "상품 가격"}
        row, current = m.measure(day(2), {key: offer(7)}, prices, [])
        raw = m.pack([str(day(2)), [[*key, b"stable".hex(), prices[key]]]])
        payload = m.frame(raw, {}, current, True)
        expected = m.pack([json.loads(raw), json.loads(payload)])
        for variant in ("in_full", "reset_full"):
            stream = zlib.compressobj(level=6, wbits=31)
            output = stream.compress(b"[" + raw + b",")
            if variant == "reset_full":
                output += stream.flush(zlib.Z_FULL_FLUSH)
            output += stream.compress(payload + b"]") + stream.flush()
            self.assertEqual(zlib.decompress(output, 31), expected)
            self.assertEqual(row[variant], [len(expected), len(output)])

    def test_poll_phase_price_file_and_recovery_accounting(self):
        rows = []
        prior = []
        key = ("chain", "branch", "promotion")
        for i in range(4):
            row, current = m.measure(
                day(i + 1), {key: offer(10 - i)}, {key: "price"}, prior
            )
            prior.append(current)
            row["until"] = {"1": 1} if i == 1 else {}
            rows.append(row)
        report = m.analyze(rows)
        self.assertEqual(report["poll"]["2/0"]["timely"], 0)
        self.assertEqual(report["poll"]["2/1"]["timely"], 1)
        self.assertEqual([x["missed_waiting"] for x in report["repair"]], [0, 1, 0, 0])
        self.assertEqual(
            report["poll"]["1/0"]["best_lag_gzip"], report["bytes"]["best"][1]
        )
        self.assertEqual(
            report["demand"]["512"]["side_per_1000"]["10"],
            10 * (4 * 512 + report["bytes"]["best"][1]),
        )

    def test_aggregates_and_raw_measurement_pin(self):
        report = m.verify(json.loads(m.OUT.read_bytes()))
        for record in report["shops"].values():
            self.assertEqual(
                record["poll"]["1/0"]["best_lag_gzip"], record["bytes"]["best"][1]
            )
        rows = report["shops"]["bareket"]["editions"]
        rows[-1]["patch"][0] += 1
        with self.assertRaises(ValueError):
            m.verify(report)
