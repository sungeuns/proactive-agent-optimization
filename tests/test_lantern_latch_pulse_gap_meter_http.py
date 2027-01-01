"""Check exact HTTP framing and the pinned small replay without sockets."""

import unittest
from copy import deepcopy
from http.client import HTTPResponse
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_meter_http as replay


class Recorder:
    def __init__(self):
        self.requests = []
        self.responses = []

    def __call__(self, raw):
        if raw.startswith(b"HTTP/"):
            self.responses.append(raw)
            # Independent HTTP/1.1 reader must delimit each response without EOF.
            reader = HTTPResponse(SimpleNamespace(makefile=lambda _: BytesIO(raw)))
            reader.begin()
            if reader.will_close or reader.read() != raw.split(b"\r\n\r\n", 1)[1]:
                raise ValueError("Invalid persistent response framing")
        else:
            self.requests.append(raw)
        return raw


def empty():
    return dict.fromkeys(replay.FIELDS, 0)


class Framing(unittest.TestCase):
    def test_get_reads_every_change_then_sends_only_the_new_suffix(self):
        messages = Recorder()
        row = empty()
        edits = [
            replay.meter.frame(0, 1, 1500, 1480),
            replay.meter.frame(0, 2, 1480, 1500),
            replay.meter.frame(3, 5, 1555, 1500),
        ]
        cursor = 0
        for t, n in ((0, 0), (2, 2), (3, 2), (5, 3)):
            after, data = replay.fetch(row, messages, "/week", t, cursor, edits, n)
            self.assertEqual(after, n)
            self.assertEqual(data, b"".join(edits[cursor:n]))
            self.assertIn(
                f'If-None-Match: W/"{cursor}"'.encode(), messages.requests[-1]
            )
            self.assertIn(b"Host: offers.localhost", messages.requests[-1])
            self.assertEqual(messages.requests[-1].split(b"\r\n\r\n")[1], b"")
            if cursor == after:
                self.assertTrue(messages.responses[-1].startswith(b"HTTP/1.1 304 "))
                self.assertNotIn(b"Content-Length", messages.responses[-1])
            cursor = after
        self.assertEqual((row["requests"], row["unchanged"]), (4, 2))
        self.assertEqual(row["get_request_headers"], sum(map(len, messages.requests)))
        self.assertEqual(
            row["get_response_headers"] + row["get_response_body"],
            sum(map(len, messages.responses)),
        )

    def test_post_round_trip_counts_even_empty_ack_and_gzip_length(self):
        body = b"".join(replay.meter.frame(i, i + 1, 1500, 1480) for i in range(20))
        for html in (False, True):
            messages = Recorder()
            row = empty()
            received = replay.deliver(row, messages, "/week", 30, body, html)
            self.assertEqual(received, body)
            self.assertEqual((row["sent"], row["acks"]), (1, 1))
            request = messages.requests[0]
            self.assertIn(b"Host: device.localhost", request)
            self.assertIn(b"Content-Encoding: gzip", request)
            self.assertIn((replay.HTML if html else replay.BINARY).encode(), request)
            self.assertEqual(
                row["post_request_headers"] + row["post_request_body"], len(request)
            )
            self.assertEqual(row["post_response_headers"], len(messages.responses[0]))
            self.assertTrue(messages.responses[0].startswith(b"HTTP/1.1 204 "))
            self.assertNotIn(b"Content-Length", messages.responses[0])

    def test_expired_or_over_quota_signals_are_still_delivered_and_acknowledged(self):
        at = [1, 3601] + [4000 * i for i in range(1, 17)] + [replay.WEEK]
        frames = [replay.meter.frame(i, t, 1500, 1480) for i, t in enumerate(at)]
        for key, count in (
            ("packet", 18),
            ("packet_html", 18),
            ("weekly", 19),
            ("weekly_html", 19),
        ):
            row = empty()
            visits = list(
                replay.ticks(row, replay.local, "/week", key, frames, [1480] * 20)
            )
            self.assertEqual((row["sent"], row["acks"]), (count, count))
            self.assertEqual((len(visits), visits[-1]), (15, replay.WEEK))
            self.assertEqual(visits[0], 3601 if key.startswith("packet") else 1)

    def test_same_second_item_changes_precede_get_and_reentries_have_new_identity(self):
        start = replay.base.START + 4 * replay.WEEK
        stations = [
            (
                [replay.base.ENROLL, start + 1, start + 1800, start + 2000],
                [1500, 1480, 1500, 1480],
            ),
            ([replay.base.ENROLL, start + 1, start + 1800], [1500, 1480, 1500]),
        ]
        rows = {k: empty() for k in replay.ARMS}
        replay.replay_week(rows, replay.local, replay.local, stations, "2020", 4)
        self.assertEqual(rows["weekly"]["within3h"], 3)
        self.assertEqual(rows["hours_1"]["within3h"], 1)
        self.assertEqual(rows["packet"]["within3h"], 1)
        self.assertEqual(rows["packet_html"]["with_hourly"], 1)
        self.assertEqual(rows["packet"]["with_three"], 1)

    def test_malformed_messages_are_rejected(self):
        for raw in (
            b"HTTP/1.1 304 Not Modified\r\n",
            b"POST / HTTP/1.1\r\nContent-Length: 10\r\n\r\na",
            b"POST / HTTP/1.1\r\nContent-Encoding: custom\r\n\r\n",
            b"GET / HTTP/1.1\r\nHost: a\r\nHost: b\r\n\r\n",
        ):
            with self.assertRaises(ValueError):
                replay.parse(raw)


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(replay.socket, "socket", side_effect=AssertionError):
            cls.doc = replay.read()

    def test_bytes_include_every_header_and_same_on_time_episodes(self):
        for selected, weeks, episodes, hourly, three, received, sent, html in (
            (replay.MAIN, 120, 143, 5253193, 1887461, 324126, 124544, 611524),
            (replay.EXTRA, 40, 37, 1731971, 614487, 81302, 32246, 153938),
        ):
            t = replay.totals(self.doc, selected)
            self.assertEqual((t["weeks"], t["episodes"]), (weeks, episodes))
            arms = t["arms"]
            p = arms["packet"]
            self.assertEqual(p["with_hourly"], arms["hours_1"]["within3h"])
            self.assertEqual(p["with_three"], arms["hours_3"]["within3h"])
            self.assertEqual(
                (p["to_device"], p["to_seller"], p["total"]),
                (received, sent, received + sent),
            )
            self.assertEqual(arms["packet_html"]["total"], html)
            self.assertEqual(arms["hours_1"]["total"], hourly)
            self.assertEqual(arms["hours_3"]["total"], three)
            self.assertLess(three, 10 * p["total"])
            self.assertLess(10 * p["total"], hourly)
            for a in arms.values():
                self.assertEqual(
                    a["total"],
                    sum(v for k, v in a.items() if k.endswith(("_headers", "_body"))),
                )
                self.assertEqual(a["acks"], a["sent"])
                self.assertEqual(a["late"] + a["missed"] + a["within3h"], episodes)

    def test_reject_aggregate_inconsistency(self):
        for k in (
            "get_response_body",
            "get_response_headers",
            "post_response_headers",
            "post_request_body",
            "acks",
            "unchanged",
            "with_three",
        ):
            bad = deepcopy(self.doc)
            bad["panels"]["2020"]["packet"][k] += 1
            with self.subTest(k=k), self.assertRaises(ValueError):
                replay.check(bad)
        for years in ((), ("2018", "2018"), ("2100",)):
            with self.assertRaises(ValueError):
                replay.totals(self.doc, years)
