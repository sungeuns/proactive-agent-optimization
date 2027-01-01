"""Reconstruct all observed outcomes, including overspend and negative controls."""

import json
from unittest import TestCase

from optional import catch_renew_sift as lab
from tools import offerwatch_renew_sift as signal


class PublicSift(TestCase):
    def test_interest_and_amount(self):
        watch = {10: ("CL-01", 100000)}
        for i, (rows, expected) in enumerate(
            (
                ([], [False] * 4),
                ([[11, "CL-02", 85000]], [True, False, False, False]),
                ([[10, "CL-01", 100001]], [True, True, False, False]),
                ([[10, "CL-X", 99999]], [True, True, False, False]),
                ([[10, "CL-01", 100000], [11, "CL-02", 83000]], [True] * 4),
            ),
            1,
        ):
            for kind, want in zip(("any", "id", "html", "json"), expected, strict=True):
                wire = signal.event(kind, i, rows)
                self.assertEqual(signal.match(kind, wire, i, watch), want)
                self.assertEqual(
                    signal.match(kind, wire, i, {}), kind == "any" and bool(rows)
                )

    def test_seller_only_emits_bounded_ordered_rows(self):
        for invalid in (
            [[1, "<em>", 1]],
            [[1, "CL-01", True]],
            [[2, "B", 1], [1, "A", 1]],
            [[2, "A", 1], [2, "B", 1]],
            [[i + 1, str(i), 1] for i in range(301)],
        ):
            with self.assertRaises(ValueError):
                signal.event("html", 1, invalid)

    def test_noncanonical_or_lost_frames(self):
        valid = signal.event("json", 2, [[10, "CL-01", 100000]])
        for bad in (
            valid[:-1],
            valid + valid,
            valid.replace(b"id: 2", b"id: 3"),
            valid.replace(b"100000", b"true"),
            valid.replace(b"10,", b"10.0,"),
            valid.replace(b"CL-01", b"no spaces"),
            valid.replace(b"100000", b"0"),
            valid.replace(b"]]", b'],[10,"CL-01",99000]]'),
            b"x" * 65537,
        ):
            with self.assertRaises(ValueError):
                signal.match("json", bad, 2, {10: ("CL-01", 100000)})

    def test_html_requires_the_defined_table(self):
        wire = signal.event("html", 1, [[10, "CL-01", 100000]])
        for bad in (
            wire.replace(b"<td>", b"<th>"),
            wire.replace(b"<table>", b"prefix<table>"),
            wire.replace(b"CL-01", b"<em>CL-01</em>"),
        ):
            with self.assertRaises(ValueError):
                signal.match("html", bad, 1, {10: ("CL-01", 100000)})

    def test_all_trials(self):
        data = lab.digest()
        self.assertEqual(data, json.loads(lab.OUT.read_bytes()))
        self.assertEqual(
            [data["pooled"][k]["shown"] for k in lab.LANES], [4, 3, 7, 11, 12]
        )
        self.assertEqual({r["gets"] for r in data["pooled"].values()}, {36})
        self.assertEqual(sum(r["shown"] for r in data["controls"].values()), 0)

    def test_recheck_uses_first_matching_event(self):
        for key, fake in (("any", 3), ("id", 1), ("html", 2), ("json", 0)):
            data = lab.raw("first")
            data["rows"][0]["logs"][key]["trigger"] = fake
            with self.assertRaises(ValueError):
                lab.audit("first", data)

    def test_missing_or_altered_stream_evidence(self):
        for mutate in (
            lambda log: log["events"].pop(1),
            lambda log: log["events"][0].__setitem__(1, "id: 1\ndata: []\n\n"),
            lambda log: log["events"][1].__setitem__(2, True),
            lambda log: log.update(close=log["enrolled"]),
            lambda log: log["reads"].append(log["reads"][-1]),
        ):
            data = lab.raw("first")
            mutate(data["rows"][0]["logs"]["json"])
            with self.assertRaises(ValueError):
                lab.audit("first", data)

    def test_invalid_offer_or_leaking_personal_header(self):
        for mutate in (
            lambda d: d["rows"][0]["saves"][0][1]["items"][0].__setitem__(4, 0),
            lambda d: d["audit"][0][3].append("cookie"),
            lambda d: d["rows"][0]["logs"]["html"]["submit"].__setitem__(3, 99999),
            lambda d: d["rows"][0]["changes"][0][-1].update(id=10),
        ):
            data = lab.raw("first")
            mutate(data)
            with self.assertRaises(ValueError):
                lab.audit("first", data)

    def test_unobserved_interval_and_late_display(self):
        data = lab.raw("first")
        row = data["rows"][0]
        for frame in row["frames"]:
            frame[5] = "blank"
        self.assertFalse(lab.audit("first", data)[0]["lanes"]["json"]["shown"])
        row["frames"][-1][5] = "exact"
        with self.assertRaises(ValueError):
            lab.audit("first", data)

    def test_no_notice_when_withdrawn_or_cancelled(self):
        for key in ("withdraw", "cancel", "other_only", "sold", "over_only"):
            data = lab.raw("silent")
            row = next(r for r in data["rows"] if r["case"] == key)
            row["logs"]["json"]["submit"] = [0, 10, "CL-01", 100000, 0, True]
            with self.assertRaises(ValueError):
                lab.audit("silent", data)

    def test_batch_scope_and_local_revocation(self):
        data = lab.raw("batch")
        batches = lab.cohort(data)
        self.assertEqual([r["on_time"] for r in batches], [28, 100, 100, 30, 25, 0])
        self.assertEqual([r["rechecks"] for r in batches], [100, 1, 1, 100, 1, 1])
        for mutate in (
            lambda d: d["rows"][1]["batches"][0][1].pop(),
            lambda d: d["rows"][4]["batches"][0][1][1][3].append(
                [10, "CL-01", 100000, 0]
            ),
            lambda d: d["rows"][0]["batches"][0][1][0].__setitem__(0, 1),
            lambda d: d["audit"].pop(),
        ):
            data = lab.raw("batch")
            mutate(data)
            with self.assertRaises(ValueError):
                lab.cohort(data)
