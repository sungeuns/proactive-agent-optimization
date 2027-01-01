"""Checks for the paired experiment, seller analysis and portable offline kit."""

import io
import itertools
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_show as lab
from optional import catch_renew_show_kit as kit
from tools import offerwatch_renew_show_app as cli

show, watch = cli.show, cli.watch


class Recorded(unittest.TestCase):
    def test_counts(self):
        cases = lab.verified()
        totals = lab.totals(cases)
        self.assertEqual(sum(x["samples"] for x in totals.values()), 36464)
        for mode, counts in zip(
            lab.POLICIES,
            [(16, 16, 0, 16), (16, 12, 4, 8), (16, 12, 4, 8), (24, 4, 4, 0)],
            strict=True,
        ):
            t = totals[mode]
            self.assertEqual(
                tuple(t[x] for x in ("success", "miss", "duplicate", "lost")), counts
            )
            self.assertEqual(t["unknown"] + t["withdrawn"] + t["wrong"], 0)
        self.assertEqual(sum(r["by"]["seen"]["ack"] is not None for r in cases), 28)
        self.assertEqual(
            {r["scene"] for r in cases if r["by"]["seen"]["duplicate"]}, {"blind"}
        )

    def test_no_stitch(self):
        runs, n, unknown = lab.intervals(
            [
                ["blank", [0]],
                ["a", [1, 151, 302, 452]],
                ["unknown", [460]],
                ["a", [470, 550, 600]],
                ["blank", [615]],
            ],
            600,
        )
        self.assertEqual((n, unknown), (10, 1))
        self.assertEqual(
            runs,
            [
                ["a", 1, 151, 2, 150],
                ["a", 302, 452, 2, 150],
                ["unknown", 460, 460, 1, 0],
                ["a", 470, 550, 2, 80],
            ],
        )

    def test_bad_logs(self):
        for defect in ("digest", "ack", "pid", "time", "revision"):
            d = json.loads(lab.OUT.read_bytes())
            r = d["main"]["cases"][0]["by"]["seen"]
            if defect == "digest":
                d["inputs"].clear()
            if defect == "ack":
                r["approvals"][0][0] -= 600
            if defect == "pid":
                r["commands"][1][0] = -9
            if defect == "time":
                r["frames"][0][1][0] = 3000
            if defect == "revision":
                r["commands"][0][1][0][3] = 6
            with self.subTest(defect=defect), self.assertRaises(ValueError):
                lab.audit(d)

    def test_store_replay(self):
        for zone, history in kit.prices().items():
            with tempfile.TemporaryDirectory() as tmp:
                db = Path(tmp).resolve() / "db"
                key, rows = watch.parse(history)
                current = rows[-1]
                _, _, unit, fee, _, end = current
                at = current[1] + 25
                with (
                    patch.object(watch, "now", return_value=at) as utc,
                    patch.object(show, "monotonic", return_value=45000) as steady,
                ):
                    watch.start(db, "\n".join(history.splitlines()[:2]), 100000, True)
                    req = watch.sync(db, history)
                    if zone == "04524":
                        self.assertEqual(req, {"status": "skip"})
                        self.assertEqual(show.claim(db), watch.EMPTY)
                        continue
                    msg = watch.confirm(
                        db,
                        {
                            "scope": key,
                            "ticket": req["ticket"],
                            "unit": unit,
                            "fee": fee,
                            "available": True,
                            "revision": 4,
                            "until": end,
                            "checked": at,
                        },
                    )
                    self.assertEqual(msg["total"], 100000)
                    h = show.claim(db)
                    times = list(range(at + 1, at + 1002, 100))
                    steady.return_value += 1020
                    utc.return_value += 1020
                    self.assertEqual(show.finish(db, h, times)["status"], "confirmed")
                    self.assertEqual(watch.sync(db, history), {"status": "skip"})
                    self.assertEqual(show.claim(db), watch.EMPTY)
                    watch.revoke(db)
                    self.assertEqual(show.receipt(db, h["event"]), watch.EMPTY)


class Seller(unittest.TestCase):
    def test_all_small_histories(self):
        # Independent enumeration of subscriptions for all four snapshots.
        states = list(itertools.product([1, 2, 3], [0, 1]))
        for entries in itertools.product(states, repeat=4):
            csv = (
                watch.postage.HEADER
                + "\n"
                + "\n".join(
                    f"A,B,01234,{i},{i},{u},0,{ok},100"
                    for i, (u, ok) in enumerate(entries, 1)
                )
            )
            expected = set()
            for budget in range(1, 5):
                if (
                    entries[0][1]
                    and entries[-1][1]
                    and entries[0][0] <= budget
                    and entries[-1][0] <= budget
                    and any(ok and u > budget for u, ok in entries[1:-1])
                ):
                    expected.add(budget)
            r = cli.inspect(csv)
            self.assertEqual(
                set(range(r["minimum"], r["maximum"] + 1))
                if r["status"] == "observed"
                else set(),
                expected,
            )

    def test_incomplete(self):
        h = kit.prices()["63122"].splitlines()
        self.assertEqual(cli.inspect("\n".join(h[:3] + h[4:]))["status"], "incomplete")
        self.assertEqual(cli.inspect("\n".join(h[:2] + h[3:]))["minimum"], 100000)
        for src in [
            "{}",
            "\n".join(h[:2]),
            "\n".join(h + [h[1]]),
            h[0] + "\n" + h[1] + "\n" + h[2].replace("63122", "04524"),
        ]:
            with self.assertRaises(ValueError):
                cli.inspect(src)


class Portable(unittest.TestCase):
    def test_exact_sources(self):
        self.assertEqual(kit.UI.read_bytes(), kit.screen())
        with zipfile.ZipFile(io.BytesIO(kit.bundle())) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read(kit.APP.name), kit.package())
            self.assertEqual(z.read("63122.csv").decode(), kit.prices()["63122"])
            self.assertEqual(len(z.namelist()), 9)

    def test_standalone(self):
        with tempfile.TemporaryDirectory() as tmp:
            with zipfile.ZipFile(io.BytesIO(kit.bundle())) as z:
                z.extractall(tmp)

            def run(*args, code=0):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", "-S", kit.APP.name, *args],
                    capture_output=True,
                    check=False,
                    text=True,
                    cwd=tmp,
                    timeout=10,
                )
                self.assertEqual(r.returncode, code, r.stderr)
                return json.loads(r.stdout) if r.stdout else None

            self.assertEqual(run("inspect", "63122.csv")["maximum"], 100000)
            self.assertEqual(run("inspect", "04524.csv")["status"], "none_observed")
            self.assertEqual(run("inspect", "absent.csv", code=2), {"status": "hold"})
            self.assertIsNone(run("take", "private.db", code=2))
            self.assertEqual(
                run("demo"),
                {
                    "mode": "simulation",
                    "screen": False,
                    "cart": False,
                    "budgets": cli.inspect(kit.prices()["63122"]),
                    "total": 100000,
                    "stale": "stale",
                    "receipt": "confirmed",
                    "next": "empty",
                },
            )


if __name__ == "__main__":
    unittest.main()
