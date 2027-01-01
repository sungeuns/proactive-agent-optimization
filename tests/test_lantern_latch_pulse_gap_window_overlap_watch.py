"""Private cursor and full observation oracle for the offline, shared resource."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

from tools import lantern_latch_pulse_gap_window_overlap_watch as w

PUBLIC = Path(w.__file__).with_name("lantern_latch_pulse_gap_window_overlap.cjs")
CONFIG = {"series": "Trial", "sku": "BOOK", "cap": 100000, "stop": 1700080000}
E = 1700000000


def publish():
    return {
        k: v.encode()
        for k, v in json.loads(
            subprocess.check_output(
                [
                    "node",
                    "-e",
                    "console.log(JSON.stringify(require(process.argv[1]).sample()))",
                    str(PUBLIC),
                ]
            )
        ).items()
    }


class Trial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = publish()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "watch.db"
        self.call("init", 200, "first", user=CONFIG)

    def call(self, op, t, key=None, *, user=None, delay=0, raw=None):
        r = w.handle(
            self.path, op, E + t + delay, E + t, self.data[key] if key else raw, user
        )
        for k in ("sent", "scheduled", "may_display"):
            self.assertIs(r[k], False)
        return r

    def test_replay_after_failure_before_and_after_take(self):
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertTrue(self.call("sync", 300, "second")["pending"])
        self.assertTrue(self.call("sync", 300, "second")["pending"])
        self.assertEqual(self.call("take", 300)["over_at"], E + 200)
        self.assertFalse(self.call("sync", 300, "second")["pending"])
        self.assertEqual(self.call("take", 300)["status"], "empty")
        self.assertTrue(self.call("sync", 500, "latest")["pending"])
        self.assertTrue(self.call("sync", 600, "repeated")["pending"])
        with self.assertRaises(ValueError):
            self.call("take", 500, delay=100)
        self.assertEqual(self.call("take", 600)["over_at"], E + 400)
        self.assertFalse(self.call("sync", 700, "final")["pending"])

    def test_receipt_boundary_and_consent(self):
        for offset in (-1, 0, 1):
            p = self.root / str(offset)
            w.handle(p, "init", E + 200, E + 200, self.data["first"], CONFIG)
            now = E + 200 + w.AGE + offset
            r = w.handle(p, "sync", now, E + 300, self.data["second"])
            self.assertEqual(r["pending"], offset <= 0)
            self.assertEqual(
                w.handle(p, "take", now + 1, E + 300)["status"],
                "review" if offset < 0 else "empty",
            )
        self.assertTrue(self.call("sync", 300, "second")["pending"])
        self.assertEqual(self.call("take", 300, delay=79700)["status"], "expired")
        self.assertEqual(self.call("sync", 500, "latest")["status"], "expired")
        p = self.root / "late"
        w.handle(p, "init", E + 201, E + 200, self.data["first"], CONFIG)
        self.assertFalse(
            w.handle(p, "sync", E + 300, E + 300, self.data["second"])["pending"]
        )

    def test_withdraw_and_gap(self):
        self.call("sync", 300, "second")
        self.assertEqual(self.call("withdraw", 300)["status"], "withdrawn")
        self.assertEqual(self.call("take", 300)["status"], "withdrawn")
        self.assertEqual(self.call("sync", 500, "latest")["status"], "withdrawn")
        with self.assertRaises(FileExistsError):
            self.call("init", 200, "first", user=CONFIG)
        self.path = self.root / "gap"
        self.call("init", 200, "first", user=CONFIG)
        self.call("sync", 300, "second")
        self.assertEqual(self.call("sync", 700, "final")["status"], "gap")
        self.assertEqual(self.call("take", 300)["status"], "gap")

    def test_time_and_visible_history_forks_hold(self):
        self.call("sync", 300, "second", delay=4)
        for t, now, packet in [
            (300, 303, self.data["second"]),
            (200, 304, self.data["first"]),
            (300, 304, self.data["second"].replace(b"99000", b"98900")),
            (500, 500, self.data["latest"].replace(b"Trial", b"Other")),
            (500, 500, self.data["latest"].replace(b"BOOK", b"BOOM")),
            (500, 500, self.data["latest"].replace(b"120000", b"114000")),
            (500, 500, self.data["latest"].replace(b"1700000300", b"1700000301")),
            (
                500,
                500,
                self.data["latest"]
                .replace(b"1700000200", b"1700000200,1700000250")
                .replace(b"[4,99000]", b"[5,99000]"),
            ),
            (500, 499, self.data["latest"]),
            (502, 502, self.data["latest"]),
        ]:
            with self.subTest(t=t, now=now), self.assertRaises(ValueError):
                self.call("sync", t, delay=now - t, raw=packet)
        self.assertEqual(self.call("take", 300, delay=5)["status"], "review")

    def test_separate_processes_take_only_once(self):
        self.call("sync", 300, "second")
        for src, target in [
            (w.__file__, "watch.py"),
            (w.merchant.__file__, "merchant.py"),
        ]:
            shutil.copyfile(src, self.root / target)

        def take(_):
            return json.loads(
                subprocess.check_output(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-S",
                        "watch.py",
                        "take",
                        "watch.db",
                        str(E + 300),
                        str(E + 300),
                    ],
                    cwd=self.root,
                    timeout=12,
                )
            )["status"]

        with ThreadPoolExecutor(8) as pool:
            outcomes = list(pool.map(take, range(16)))
        self.assertEqual(sorted(outcomes), ["empty"] * 15 + ["review"])


class FullObservationOracle(unittest.TestCase):
    def test_private_cursor_vs_all_observations(self):
        times = [100, 200, 300, 400, 500, 600]
        paths = list(product([1, 2, 3, 4], repeat=6))
        js = """let data=""; process.stdin.setEncoding("utf8");
process.stdin.on("data",s=>data+=s);
process.stdin.on("end",()=>{
const [times,paths]=JSON.parse(data), seller=require(process.argv[1]);
for(const path of paths)console.log(seller.publish("Trial",times,[["BOOK",path]]));
});"""
        result = subprocess.check_output(
            ["node", "-e", js, str(PUBLIC)], input=json.dumps([times, paths]).encode()
        ).splitlines()
        cases = 0
        for path, raw in zip(paths, result, strict=True):
            record = w.observation(raw, "Trial", "BOOK", 600, 601)
            for cap, cursor, now in product(
                range(1, 6), times[:-1], (601, 11099, 11100, 11101)
            ):
                expected = (
                    max(
                        (
                            t
                            for t, v in zip(times, path, strict=True)
                            if cursor <= t < 600 and t + 10800 >= now and v > cap
                        ),
                        default=None,
                    )
                    if path[-1] <= cap
                    else None
                )
                self.assertEqual(
                    w.last_above(record["points"], cap, max(cursor, now - 10800)),
                    expected,
                )
                cases += 1
        self.assertEqual(cases, 409600)

    def test_new_publication_cancels_old_pending(self):
        packets = publish()
        s = w.enroll(CONFIG, packets["first"], E + 200, E + 200)
        s, _ = w.step(s, "sync", E + 300, E + 300, packets["second"])
        s, _ = w.step(s, "sync", E + 500, E + 500, packets["latest"])
        self.assertEqual(s["pending"], E + 400)
        change = json.loads(packets["repeated"])
        change[3][0][1] = [[0, 120000], [4, 105000]]
        s, _ = w.step(s, "sync", E + 600, E + 600, w.encode(change))
        self.assertIsNone(s["pending"])
        self.assertEqual(w.step(s, "take", E + 600, E + 600)[1]["status"], "empty")
