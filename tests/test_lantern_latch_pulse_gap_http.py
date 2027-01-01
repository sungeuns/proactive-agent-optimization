"""Socket-free checks against the pinned HTTP/1.1 exchange."""

import unittest
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_http as lab


class GapTransportTest(unittest.TestCase):
    def test_pinned_http_matches_offline_exchange_without_any_socket(self):
        saved = lab.read()
        with patch.object(
            lab.socket, "socket", side_effect=AssertionError("unexpected network")
        ):
            self.assertEqual(lab.measure(), saved)
        self.assertEqual(
            (saved["contacts"], saved["items"], saved["events"]), (145, 20, 109)
        )
        self.assertEqual(sum(row["requests"] for row in saved["arms"].values()), 1160)
        with patch.object(lab, "PIN", "0" * 64), self.assertRaises(ValueError):
            lab.read()

    def test_unchanged_current_table_loses_a_valid_same_price_return(self):
        changes = tuple(lab.events())[:2]
        final = lab.advance(lab.OPENING, changes, 0, 0, 60)
        self.assertEqual(final, lab.OPENING)
        self.assertEqual(lab.detect(100000, lab.OPENING, final, None), {})
        self.assertEqual(lab.detect(100000, lab.OPENING, final, changes), {0: 30})
        for mode, expected in (
            ("current_html", 304),
            ("history_html", 200),
            ("journal_json", 200),
            ("range_json", 206),
        ):
            kind, _ = lab.profile(mode)
            old = lab.render(kind, lab.OPENING, ())
            header, data = lab.offline(lab.request(mode, None, 0), kind, 0, old)
            status, tag, raw = lab.receive(mode, None, b"", header, data)
            self.assertEqual((status, raw), (200, old))
            packet = lab.request(mode, tag, len(old))
            self.assertIn(b"If-None-Match: ", packet)
            self.assertTrue(
                packet.startswith(f"GET {lab.PATHS[kind]} HTTP/1.1\r\n".encode())
            )
            self.assertNotIn(b"?", packet)
            newest = lab.render(kind, final, changes)
            header, data = lab.offline(packet, kind, 60, newest)
            status, new_tag, body = lab.receive(mode, tag, raw, header, data)
            self.assertEqual((status, body), (expected, newest))
            self.assertEqual(tag == new_tag, mode == "current_html")
            if status == 304:
                self.assertEqual(data, b"")
            if status == 206:
                self.assertEqual(data, newest[len(old) :])

    def test_range_cannot_reconstruct_overwritten_prefix_or_wrong_offset(self):
        old = lab.render("journal_json", lab.OPENING, ())
        updated = lab.render("journal_json", None, tuple(lab.events())[:2])
        tag = lab.etag(old)
        packet = lab.request("range_json", tag, len(old))
        header, data = lab.offline(packet, "journal_json", 60, updated)
        self.assertIn(b"206 Partial Content", header)
        self.assertEqual(lab.receive("range_json", tag, old, header, data)[2], updated)
        for prefix, payload in (
            (old[:-1], data),
            (old.replace(b"week-1", b"week-2"), data),
            (old, data[:-1]),
            (old, b"x" + data[1:]),
        ):
            with self.assertRaises(ValueError):
                lab.receive("range_json", tag, prefix, header, payload)
        bad = updated.replace(b"week-1", b"week-2")
        bad_header, suffix = lab.offline(packet, "journal_json", 60, bad)
        self.assertEqual(suffix, data)
        with self.assertRaises(ValueError):
            lab.receive("range_json", tag, old, bad_header, suffix)
        unchanged = lab.request("range_json", lab.etag(updated), len(updated))
        header, data = lab.offline(unchanged, "journal_json", 120, updated)
        self.assertIn(b"304 Not Modified", header)
        self.assertFalse(data)

    def test_disappearing_at_visit_and_multiple_reentries(self):
        rows = tuple(lab.events())
        active, truth = lab.oracle(rows, 100000)
        self.assertNotIn(3, active.get(240, {}))
        self.assertEqual(active[420][4], 390)
        self.assertEqual(
            (
                truth["episodes"],
                truth["reachable"],
                truth["vanished"],
                truth["blackout"],
            ),
            (44, 28, 14, 2),
        )
        self.assertEqual(len(active[97 * 60]), 5)
        self.assertEqual(active[97 * 60][18], 3 * 1440 + 1020)
        self.assertEqual(active[97 * 60][19], 3 * 1440 + 1320)
        self.assertEqual([t for t in lab.VISITS if 72 * 60 < t < 97 * 60], [])
        for bad in (
            rows[1:2],
            rows[:1] * 2,
            ((1, 10, 0, 99999, 102000),),
            ((1, 61, 0, 99000, 102000),),
        ):
            with self.assertRaises(ValueError):
                lab.advance(lab.OPENING, bad, 0, 0, 60)

    def test_charge_all_header_bytes_and_exclude_unreachable_entries(self):
        doc = lab.read()
        arms = doc["arms"]
        current = arms["current_html"]
        suffix = arms["range_json"]
        self.assertEqual((current["cached"], current["cached_roundtrips"]), (107, 17))
        self.assertEqual(
            (suffix["full"], suffix["partial"], suffix["cached"]), (1, 54, 90)
        )
        self.assertEqual(
            suffix["body"], len(lab.render("journal_json", None, tuple(lab.events())))
        )
        self.assertEqual(
            (suffix["request_bytes"], suffix["response_headers"], suffix["body"]),
            (30295, 34803, 2899),
        )
        self.assertEqual(current["total"] - suffix["total"], 60)
        for mode, arm in arms.items():
            self.assertEqual(
                arm["total"],
                sum(arm[k] for k in ("request_bytes", "response_headers", "body")),
            )
            self.assertEqual(arm["scores"]["98000"]["found"], 19)
            for cap in ("100000", "101000"):
                hit = arm["scores"][cap]
                self.assertEqual(hit["wrong"] + hit["duplicates"], 0)
                self.assertEqual(
                    hit["found"], 13 if mode.startswith("current_html") else 28
                )
                self.assertEqual(
                    hit["catchup"], 1 if mode.startswith("current_html") else 5
                )
        for mode in lab.PATHS:
            self.assertGreater(arms[mode + "_always"]["total"], arms[mode]["total"])
            self.assertEqual(arms[mode + "_always"]["scores"], arms[mode]["scores"])
