"""Offline replay. No mail accounts or local services required."""

import base64
import copy
import json
import unittest

from optional import digest_imap as d
from optional import digest_imap_pack as p


class DigestIMAP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.log = json.loads(d.REPORT.read_bytes())
        cls.study = d.verify(cls.log)
        cls.packed = json.loads(p.REPORT.read_bytes())
        cls.later = p.verify(cls.packed)

    def test_public_results(self):
        self.assertEqual(d.canonical(self.log), d.REPORT.read_bytes())
        self.assertEqual(d.canonical(self.packed), p.REPORT.read_bytes())
        self.assertEqual(self.study["totals"]["messages"], 129)
        self.assertEqual(self.study["totals"]["fetch"], 632)
        self.assertEqual(len(self.packed["rows"]), 44)
        self.assertEqual(sum(len(r) - 1 for r in self.packed["rows"]), 204)
        for size, group in self.study["by_size"].items():
            for shape in d.SHAPES:
                for mode in ("row", "block"):
                    result = group[shape + "-" + mode]
                    self.assertEqual(result["calls"], 10)
                    self.assertEqual(result["seen"], 10 * len(d.positions(size, shape)))
            self.assertEqual(group["late-prefix"]["seen"], 10 if size == 48 else 0)

    def test_published_costs(self):
        first = self.study["by_size"][4096]
        self.assertEqual(
            [first[k]["bytes"] for k in ("table", "gzip", "late-row", "setup")],
            [618404, 336113, 4694, 61838],
        )
        self.assertEqual(first["late-row"]["calls"], first["gzip"]["calls"])
        self.assertGreater(
            self.study["by_size"][48]["sixteen-row"]["bytes"],
            self.study["by_size"][48]["gzip"]["bytes"],
        )
        self.assertEqual(self.later[4096]["smtp"] + self.later[4096]["late"], 232410)
        self.assertLess(self.later[48]["all"], self.later[48]["sixteen"])

    def test_shorter_or_edited_proof_not_accepted(self):
        for key in ["seen", "other"]:
            bad = copy.deepcopy(self.log)
            bad[key] = 1
            with self.assertRaises(ValueError):
                d.verify(bad)
        bad = copy.deepcopy(self.log)
        bad["rows"][1]["all"]["calls"][0][0] += 1
        with self.assertRaises(ValueError):
            d.verify(bad)
        bad = copy.deepcopy(self.log)
        bad["rows"][2]["four-row"]["values"][0] = 0
        with self.assertRaises(ValueError):
            d.verify(bad)
        bad = copy.deepcopy(self.packed)
        bad["rows"][1]["near"][1] += 1
        with self.assertRaises(ValueError):
            p.verify(bad)

    def test_only_same_uid_fallback(self):
        cases = self.study["exceptions"]
        for case in ("reorder", "transfer", "old", "damaged"):
            target = cases[case]["all"][2]
            self.assertEqual(target is None, case in ("old", "damaged"))
            for kind in ("late-row", "late-block"):
                count, amount, observed = cases[case][kind]
                self.assertEqual(observed, target)
                self.assertEqual(count, 2)
                self.assertGreater(amount, cases[case]["all"][1])

    def test_partial_cannot_clear_unseen_conflict(self):
        conflict = self.study["exceptions"]["conflict"]
        self.assertIsNone(conflict["all"][2])
        self.assertEqual(conflict["late-row"][2], 361631)
        self.assertEqual(conflict["late-block"][2], 361631)
        self.assertEqual(conflict["late-row"][0], 1)

    def test_ranges_skip_search_and_merge_neighbors(self):
        for width in (1, 16):
            parts = d.intervals(192, [0, 1, 1, 2, 191], width)
            self.assertEqual(len(parts), 3)
            req = d.request(parts)
            self.assertNotIn("S00001", req)
            self.assertNotIn("SEARCH", req)
            self.assertEqual(req.count("BODY.PEEK"), 4)
        for want in ([-1], [192], [False], [], [1] * 33):
            with self.assertRaises(ValueError):
                d.intervals(192, want, 1)
        for size in d.SIZES:
            spans = p.lines(size, [0, 1, 2], False)
            self.assertEqual(spans, [])
            for shape in d.SHAPES:
                self.assertEqual(p.lines(size, d.positions(size, shape), False), spans)
            self.assertEqual(p.lines(size, [0, 1, 2], True), [(0, 130)])

    def test_short_or_wrong_slice(self):
        m = d.Mail(48, 2)
        headers, text, _ = m.build()
        spans = d.slices(48, [45], "row")
        good = [text[s : s + length] for s, length in spans]
        self.assertIsNotNone(d.extract(m, headers, good, spans))
        for invalid in (
            [],
            good[:1],
            [good[0], good[1][:-1]],
            [good[0], good[1].replace(b"S00045", b"S00046")],
        ):
            self.assertIsNone(d.extract(m, headers, invalid, spans))

    def test_packed_price_and_scope_limits(self):
        for i, amount in ((0, 100000), (4095, 999999)):
            word = int.from_bytes(p.cell(i, amount), "big")
            self.assertEqual((word >> 20, word & 0xFFFFF), (i, amount))
        for args in ((-1, 100000), (4096, 100000), (1, 99999), (2, 1000000)):
            with self.assertRaises(ValueError):
                p.cell(*args)
        for size in d.SIZES:
            text, _ = p.make(size, 2)
            self.assertEqual(len(p.parse(size, 2, p.MIME, [], [text])), size)
            for index in (0, 1, 11, 12, size - 3, size - 1):
                spans = p.lines(size, [index], True)
                fields = p.parse(
                    size, 2, p.MIME, spans, [text[o : o + c] for o, c in spans]
                )
                self.assertEqual(fields[index], d.catalog(size, 2)[d.sku(index)])

    def test_packed_damaged_unsampled_row(self):
        whole, _ = p.make(192, 2)
        rows = whole.split(b"\r\n")
        spans = p.lines(192, [190], True)
        bad = rows.copy()
        raw = base64.b64decode(rows[1])
        bad[1] = base64.b64encode(p.cell(190, 999999) + raw[4:])
        conflict = b"\r\n".join(bad)
        view = [conflict[a : a + c] for a, c in spans]
        self.assertEqual(p.parse(192, 2, p.MIME, spans, view)[190], 361631)
        for issue in (
            conflict,
            whole[:-4],
            whole[:-66],
            whole.replace(rows[1], rows[2]),
            whole[:80] + b"!" + whole[81:],
        ):
            with self.assertRaises(ValueError):
                p.parse(192, 2, p.MIME, [], [issue])
        for version, mime in ((3, p.MIME), (2, d.mime(False, True))):
            with self.assertRaises(ValueError):
                p.parse(192, version, mime, spans, view)
