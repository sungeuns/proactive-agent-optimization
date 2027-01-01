"""Offline experiments for ordered, scoped, complete replacement and bounded retries."""

import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import catch_renew_rulerelay as study
from optional import catch_renew_rulerelay_loss as sweep
from tools import offerwatch_renew_rulerelay as core
from tools import offerwatch_renew_rulerelay_local as disk

B = 1956528000000
D = "Demo"


def row(at=0, spans=((2, 5),), changed=None):
    return {
        "issued": B + at * 1000,
        "channel": D,
        "changed": B + 1000 * (at if changed is None else changed),
        "until": B + at * 1000 + 6000,
        "windows": [[B + a * 1000, B + b * 1000] for a, b in spans],
    }


class Reading(unittest.TestCase):
    def test_reorder_and_cancel(self):
        w = core.Watch(D)
        first = row()
        self.assertEqual(w.step(B, first)["next"], B + 2000)
        first["windows"].clear()
        self.assertEqual(w.step(B + 2000, row())["why"], "boundary")
        self.assertEqual(w.step(B + 3000, row(3, ()))["why"], "boundary")
        self.assertEqual(w.step(B + 4000, row())["status"], "older")
        self.assertEqual(w.step(B + 5000)["next"], B + 9000)
        self.assertEqual(w.step(B + 9000, row(3, ()))["why"], "gap")
        self.assertEqual(w.step(B + 10999)["why"], None)
        self.assertEqual(w.step(B + 11000)["why"], "gap")

    def test_inconsistent_or_invalid_never_renews(self):
        for change in [
            {"channel": "another"},
            {"changed": True},
            {"until": B + 7000},
            {"issued": B + 2000},
            {"windows": None},
            {"windows": [[B, B]]},
            {"windows": [[B + 4000, B + 8000], [B + 3000, B + 5000]]},
            {"windows": [[B, B + 1]] * 257},
            {"price": 200},
            {"windows": []},
            {"issued": B + 1000, "windows": []},
        ]:
            with self.subTest(change=tuple(change)):
                w = core.Watch(D)
                w.step(B, row())
                resp = w.step(B + 1000, {**row(), **change})
                self.assertEqual(resp["status"], "invalid")
                self.assertTrue(resp["stale"])
                self.assertEqual(w.feed, row())
                self.assertTrue(w.step(B + 1200, row())["stale"])
                self.assertEqual(w.step(B + 1600, row(1))["why"], "resume")

    def test_time_and_active_rate_change(self):
        w = core.Watch(D)
        w.step(B, row())
        self.assertEqual(w.step(B + 2000)["why"], "boundary")
        self.assertIsNone(w.step(B + 3000, row(3, changed=0))["why"])
        self.assertEqual(w.step(B + 4000, row(4))["why"], "change")
        self.assertEqual(w.step(B + 5000)["why"], "boundary")
        with self.assertRaises(ValueError):
            w.step(B + 4999)
        self.assertEqual(w.step(B + 6000, row(6, changed=3))["status"], "invalid")

    def test_replay_restart(self):
        events = [
            core.encode({"now": B + 1000 * i, "packet": p}) + b"\n"
            for i, p in enumerate(
                [
                    row(),
                    None,
                    None,
                    row(3, ()),
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    row(10, ()),
                ]
            )
        ]
        baseline = list(core.replay(D, BytesIO(b"".join(events))))
        for end in range(1, len(events)):
            prior = list(core.replay(D, BytesIO(b"".join(events[:end]))))
            self.assertEqual(prior, baseline[:end])
            reader = BytesIO(b"".join(events))
            source = core.replay(D, reader)
            for _ in range(end):
                next(source)
            self.assertEqual(list(source), baseline[end:])
        self.assertEqual(core.decode(baseline[-1])["why"], "resume")
        for bad in (b"", b"{}\n", b'{"now":2,"now":3,"packet":null}', b" " * 65537):
            with self.assertRaises(ValueError):
                list(core.replay(D, BytesIO(bad)))

    def test_local_recovery(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "schedule.json"
            self.assertEqual(disk.local(path), b"")
            reader = disk.Reader(D)
            reader.step(B, row())
            disk.replace(path, row(5, ((7, 10),)))
            get = lambda: disk.local(path)
            self.assertFalse(reader.step(B + 5999, None, get)["peek"])
            self.assertEqual(reader.step(B + 6000, None, get)["status"], "replace")
            self.assertEqual(reader.step(B + 7000, None, get)["why"], "boundary")
            disk.replace(path, row(8, ()))
            self.assertEqual(reader.step(B + 8000, None, get)["why"], "boundary")
            self.assertTrue(reader.step(B + 9000, None, get)["peek"])
            self.assertFalse(reader.step(B + 10000, row(10, ()), get)["peek"])
            self.assertFalse(reader.step(B + 11000, None, get)["peek"])
            self.assertEqual(list(Path(folder).iterdir()), [path])

    def test_expired_file_does_not_extend_silence(self):
        for raw in (b"", core.encode(row()), b"{", b"null", b"x" * 65537):
            reader = disk.Reader(D)
            reader.step(B, row())
            self.assertTrue(reader.step(B + 7000, None, lambda v=raw: v)["stale"])
            self.assertTrue(reader.step(B + 8000, None, lambda v=raw: v)["peek"])
            self.assertFalse(reader.step(B + 9000, row(9))["stale"])

    def test_limits_and_pacing(self):
        for mode in ("fast", "slow", "paced", "hold", "quiet"):
            reader = disk.Reader(D, mode, 2, 30000)
            result = [
                reader.step(B + i * 1000, row(i, ((i, i + 1),)) if i % 2 else None)
                for i in range(31)
            ]
            self.assertEqual(result[0]["why"], "register")
            self.assertEqual(sum(bool(o["why"]) for o in result), 3)
            self.assertEqual(result[-1]["skip"], "end")
        reader = disk.Reader(D, "paced", 2, 30000)
        reader.step(B, row(0, ()))
        self.assertEqual(reader.step(B + 6000, None)["skip"], "pace")
        self.assertEqual(reader.step(B + 15000, None)["why"], "gap")

    def test_shift_grid(self):
        result = sweep.run(study.frozen())
        self.assertEqual(result[2000][30]["win_draw_loss"], [19, 27, 104])
        for rows in result.values():
            for b, v in rows.items():
                self.assertLessEqual(v["reads"], b)
                self.assertEqual(len(v["scores"]), 150)
                self.assertLessEqual(v["best"], 13)
                self.assertEqual(sum(v["win_draw_loss"]), 150)
