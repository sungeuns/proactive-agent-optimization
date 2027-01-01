"""Replay and mutate the saved fee-change traces. No display, server or active store."""

import json
import unittest
from copy import deepcopy

from optional import notice_check as check


def verify(data, path):
    return check.verify(data, fast=path == check.FAST, window=path == check.WINDOW)


def find(data, case, mode):
    return next(
        r
        for batch in data["batches"]
        for r in batch["rows"]
        if (r["case"], r["mode"]) == (case, mode)
    )


def set_field(root, keys, value):
    for key in keys[:-1]:
        root = root[key]
    root[keys[-1]] = value


class NoticeEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = {
            p: json.loads(p.read_bytes())
            for p in (check.FILE, check.FAST, check.WINDOW)
        }

    def reject(self, changes, *, path=check.FILE, case="steady", mode="notice"):
        for fields, value in changes:
            data = deepcopy(self.data[path])
            row = find(data, case, mode) if case else data
            set_field(row, fields, value)
            with (
                self.subTest(run=path.name, case=case, mode=mode, fields=fields),
                self.assertRaises(ValueError),
            ):
                verify(data, path)

    def test_saved_totals_and_opportunities(self):
        totals = {
            check.FILE: {
                "plain": (4, 7, 6, 58, 0),
                "after": (4, 3, 3, 58, 9),
                "timer": (9, 1, 1, 55, 9),
                "notice": (7, 0, 0, 55, 18),
            },
            check.FAST: {"after": (2, 1, 1, 38, 7), "notice": (5, 0, 0, 38, 13)},
            check.WINDOW: {"pace": (13, 2, 2, 88, 12), "room": (12, 1, 1, 82, 25)},
        }
        for path, expected in totals.items():
            result = verify(self.data[path], path)
            n = len(result["cases"])
            self.assertEqual(
                n * len(expected),
                {check.FILE: 48, check.FAST: 16, check.WINDOW: 36}[path],
            )
            for mode, values in expected.items():
                m = result["total"][mode]
                self.assertEqual(
                    tuple(m[k] for k in ("hit", "wrong", "over", "http", "packets")),
                    values,
                )
                self.assertEqual(m["opportunity"], n - 1)
                self.assertEqual(m["hit"] + m["miss"], m["opportunity"])
                self.assertEqual(
                    m["bytes"],
                    sum(
                        e["size"]
                        for b in self.data[path]["batches"]
                        for r in b["rows"]
                        if r["mode"] == mode
                        for e in r["events"]
                        if e["received"] is not None
                    ),
                )

    def test_identity_and_batches(self):
        first = self.data[check.FILE]["batches"][0]
        self.reject(
            [
                (("host", "tools.notice"), "0" * 64),
                (("handoff",), "0" * 64),
                (("batches", 0, "edits", 0, "transition", "id"), "-" * 36),
                (
                    ("batches", 0, "edits", 0, "transition", "id"),
                    "12345678-1234-1234-9234-123456789abc",
                ),
                (
                    ("batches", 0, "edits", 0, "transition", "id"),
                    "12345678-1234-4234-1234-123456789abc",
                ),
                (("calibration", "A"), "0" * 64),
                (
                    ("batches", 0, "edits", 1, "transition", "id"),
                    first["edits"][0]["transition"]["id"],
                ),
                (
                    ("batches", 0, "edits", 0, "transition", "regular_at"),
                    first["epoch"],
                ),
                (("batches", 1, "edits", 2, "unit"), 97501),
                (("batches", 0, "rows", 0, "mode"), "notice"),
                (("batches", 0, "rows"), first["rows"][:-1]),
                (("batches", 1, "epoch"), first["epoch"]),
            ],
            case=None,
        )
        self.reject(
            [(("host", "tools.notice_window"), "not measured")],
            case=None,
            path=check.WINDOW,
        )
        with self.assertRaises(ValueError):
            check.verify(self.data[check.WINDOW], fast=True, window=True)

    def test_transport_and_cart(self):
        traffic = find(self.data[check.FILE], "steady", "notice")["traffic"]
        t = ("traffic",)
        self.reject(
            [
                (t + (0, "route"), "confirm"),
                (t + (1, "status"), 201),
                (t + (2, "vary"), False),
                (t + (2, "echo"), "absent"),
                (t + (2, "opt"), False),
                (t + (2, "request"), False),
                (t + (2, "panel"), True),
                (t + (3, "quote"), [11, 100000]),
                (t + (3, "status"), 200),
                (t + (4, "headers"), 0),
                (t + (4, "body"), 524289),
                (t + (4, "rates"), False),
                (t + (4, "private"), False),
                (t + (4, "age"), "1"),
                (t + (4, "quote"), [10, 102200]),
                (t + (4, "time"), 1),
                (t + (4, "time"), traffic[3]["time"]),
                (("before", 0), 102200),
                (("actual", 0), 102200),
                (("restart", "alerts"), [{"number": 1}]),
            ]
        )

    def test_owner_and_release(self):
        r = find(self.data[check.FILE], "steady", "notice")
        a = ("result", "alerts", 0)
        self.reject(
            [
                (("gates", 0, 3), False),
                (("gates", 0, 4), r["origin"] + 99),
                (("gates", 1, 0), "wait-ready"),
                (("gates", 1, 3), False),
                (("gates", 1, 4), r["gates"][1][2]),
                (("answered",), r["origin"] - 1),
                (("attempt",), r["answered"] + 149),
                (("sent",), r["attempt"] - 1),
                (("closed",), r["dismissed"] + 101),
                (("delivered",), False),
                (("until",), r["until"] + 1),
                (a + ("checked",), r["traffic"][4]["time"] - 1),
                (a + ("total",), 102200),
                (a + ("sku",), "LEAD-B"),
                (a + ("number",), True),
                (a + ("show_by",), r["until"]),
                (a + ("hide_by",), r["until"]),
                (a + ("expires",), r["until"]),
                (("result", "state"), "empty"),
            ]
        )

    def test_fee_message_loss_phase_and_order(self):
        r = find(self.data[check.FILE], "raise", "notice")
        self.reject(
            [
                (("events", 0, "phase"), "saved"),
                (("events", 0, "received"), None),
                (("events", 1, "received"), r["events"][1]["sent"] + 99),
                (("events", 1, "items"), [12]),
                (("events", 1, "size"), 0),
                (("save", 0), r["origin"] + 239),
                (("save", 1), r["save"][0] - 1),
            ],
            case="raise",
        )
        self.reject([(("events", 0, "received"), r["origin"])], case="lost-open")
        self.reject([(("events", 1, "phase"), "saved")], case="cancel")
        self.reject([(("events", 0, "received"), None)], case="raise", path=check.FAST)
        self.reject(
            [(("events", 1, "received"), None)],
            case="raise",
            mode="after",
            path=check.FAST,
        )

    def test_room_budget_and_silent_edits(self):
        data = self.data[check.WINDOW]
        steady = find(data, "steady", "room")
        r = find(data, "reorder", "room")
        self.reject(
            [(("gates", 0, 4), steady["origin"] + 699)], path=check.WINDOW, mode="room"
        )
        for case, fields, value in [
            ("reorder", ("events", 0, "received"), r["events"][0]["sent"] + 849),
            ("orphan", ("gates", 0, 3), True),
            (
                "silent",
                ("events", 1, "received"),
                find(data, "silent", "room")["dismissed"],
            ),
            ("undo", ("events", 1, "phase"), "saved"),
            ("block", ("result", "state"), "checked"),
            ("middle", ("until",), find(data, "middle", "room")["origin"] + 1700),
        ]:
            self.reject([(fields, value)], path=check.WINDOW, case=case, mode="room")

    def test_visibility_and_time_axis(self):
        r = find(self.data[check.FILE], "steady", "notice")
        begin = r["frames"]["states"][1][0]
        self.reject(
            [
                (("frames", "ticks", 1), r["frames"]["ticks"][0] + 101),
                (("frames", "ticks", 1), r["frames"]["ticks"][0]),
                (("frames", "states", 0, 1), "unknown"),
                (("frames", "states", 1, 1), "B"),
                (("frames", "states", 1, 0), 1),
                (("frames", "states", 2, 0), begin),
                (("frames", "states", 2, 1), "A"),
                (("frames", "other"), "unused"),
            ]
        )
        # Legitimate but insufficient evidence should be counted as a miss.
        data = deepcopy(self.data[check.FILE])
        row = find(data, "steady", "notice")
        row["frames"]["states"][2][0] = begin + 1
        result = verify(data, check.FILE)["cases"]["steady"]["notice"]
        self.assertEqual((result["hit"], result["miss"], result["held"]), (0, 1, 0))

    def test_unknown_frames_break_continuous_visibility(self):
        data = deepcopy(self.data[check.FILE])
        f = find(data, "steady", "notice")["frames"]
        first = f["states"][1][0]
        last = f["states"][2][0]
        mid = (first + last) // 2
        f["states"][2:2] = [[mid, "unknown"], [mid + 1, "A"]]
        result = verify(data, check.FILE)["cases"]["steady"]["notice"]
        self.assertEqual((result["unknown"], result["hit"], result["miss"]), (1, 0, 1))
        self.assertGreater(f["ticks"][last - 1] - f["ticks"][first], 3000)
        self.assertLess(result["held"], 3000)

    def test_obsolete_visibility_is_accounted_even_if_brief(self):
        data = deepcopy(self.data[check.WINDOW])
        row = find(data, "silent", "room")
        f = row["frames"]
        first = f["states"][1][0]
        self.assertGreaterEqual(row["start"] + f["ticks"][first], row["save"][1])
        f["states"][2][0] = first + 1
        r = verify(data, check.WINDOW)["cases"]["silent"]["room"]
        self.assertEqual(
            (r["wrong"], r["over"], r["stale_span"], r["miss"]), (1, 1, 0, 1)
        )

    def test_cancelled_screen_and_delivery_differ(self):
        data = self.data[check.WINDOW]
        r = find(data, "visible", "room")
        self.assertTrue(r["delivered"])
        self.assertLess(r["closed"], r["save"][0])
        self.reject(
            [(("closed",), r["save"][1])],
            case="visible",
            mode="room",
            path=check.WINDOW,
        )
        result = verify(data, check.WINDOW)["cases"]["visible"]["room"]
        self.assertEqual(
            (result["seen"], result["wrong"], result["hit"], result["miss"]),
            ("A", 0, 0, 1),
        )
