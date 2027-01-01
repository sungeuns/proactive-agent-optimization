"""Price page transfer, ordering, eligibility and owner-only review checks."""

import unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import catch_pages_clock as clock
from optional import catch_pages_grid as grid
from optional import catch_pages_retail as retail
from optional import catch_pages_screen as display
from tools import offerwatch_catch_pages as p
from tools.offerwatch_catch_local import export_pages

WATCH = {"sku": "BOOK", "series": "Shop", "cap": 100, "stop": 30000}


def message(rows, now=None):
    raw = p.publish("Shop", rows)
    last = rows[-1][0]
    return ["sync", now or last, last, raw.decode()]


def item(t, v):
    return [t, {"BOOK": v} if v else {}]


class Pages(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "one.db"
        self.high = item(100, 120)
        self.low = item(200, 99)
        self.init = message([self.high])
        self.sync = message([self.high, self.low])
        self.do(self.init, WATCH)

    def do(self, event, user=None):
        return p.handle(self.file, event, user)

    def test_catalogue_export_sorts_and_preserves_unchanged_times(self):
        csv = b"hour,sku,total\n0,BOOK,120\n0,PEN,90\n2,,\n1,PEN,90\n1,BOOK,120\n3,PEN,100\n"
        lines = export_pages("Shop", "100", csv).splitlines()
        self.assertEqual(len(lines), 4)
        self.assertEqual(p.parse(lines[1], "Shop", 3700), (100, []))
        self.assertEqual(
            p.parse(lines[2], "Shop", 7300),
            (3700, [[7300, [["BOOK", None], ["PEN", None]]]]),
        )
        self.assertEqual(
            p.parse(lines[3], "Shop", 10900), (7300, [[10900, [["PEN", 100]]]])
        )
        for bad in (
            csv.replace(b"PEN", b"pen"),
            csv + b"3,PEN,1\n",
            csv.replace(b"2,,", b"2,PEN,0"),
            csv.replace(b"3,", b"4,"),
        ):
            with self.assertRaises(ValueError):
                export_pages("Shop", "100", bad)
        with self.assertRaises(ValueError):
            export_pages("Shop", "9999999999", csv)

    def test_content_replay_and_other_row_conflict(self):
        self.assertEqual(self.do(self.sync)["status"], "stored")
        self.assertEqual(self.do(self.sync)["status"], "replay")
        other = message([self.high, [200, {"BOOK": 99, "PEN": 2}]])
        self.assertEqual(self.do(other)["status"], "conflict")
        self.assertEqual(self.do(["take", 201, 200])["status"], "conflict")

    def test_omitted_gap_holds_until_verified_newest(self):
        next_change = message([self.low, item(300, 98)])
        with self.assertRaises(ValueError):
            self.do(next_change)
        with self.assertRaises(ValueError):
            self.do(["take", 301, 300])
        self.do(["sync", 300, *self.sync[2:]])
        self.do(next_change)
        with self.assertRaises(ValueError):
            self.do(["take", 301, 200])
        self.assertEqual(
            self.do(["peek", 301, 300]),
            p.view("review", observed=300, over_at=100, total=98),
        )
        self.assertEqual(self.do(["take", 301, 300])["total"], 98)
        self.assertEqual(self.do(["sync", 301, *next_change[2:]])["status"], "replay")
        self.assertEqual(self.do(["take", 302, 300])["status"], "empty")

    def test_failed_multi_edit_rolls_back_then_explicit_gap_clears(self):
        bad = p.envelope(
            "Shop", 100, 300, [[200, [["BOOK", 99]]], [300, [["BOOK", 99]]]]
        )
        with self.assertRaises(ValueError):
            self.do(["sync", 300, 300, bad.decode()])
        self.assertEqual(self.do(self.init)["status"], "replay")
        self.do(message([self.high, item(200, None), item(300, 99)]))
        self.assertEqual(self.do(["take", 301, 300]), p.view("empty"))

    def test_unrelated_ticks_do_not_create_a_new_high(self):
        packet = message([self.high, [10900, {"BOOK": 120, "PEN": 1}], item(11200, 99)])
        self.do(packet)
        self.assertEqual(self.do(["take", 11201, 11200]), p.view("empty"))

    def test_close_is_confirmation_even_with_no_changes(self):
        later = item(10900, 120)
        self.do(message([self.high, later]))
        self.do(message([later, item(11200, 99)]))
        self.assertEqual(self.do(["take", 11201, 11200])["over_at"], 10900)

    def test_withdraw_expiry_and_file_modes(self):
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            self.do(self.init, WATCH)
        self.do(self.sync)
        self.assertEqual(self.do(["withdraw"]), p.view("withdrawn"))
        self.assertEqual(self.do(["take", 200, 200]), p.view("withdrawn"))
        self.file = self.file.with_name("two.db")
        self.do(self.init, WATCH)
        self.do(self.sync)
        self.assertEqual(self.do(["peek", 30000, 200]), p.view("expired"))

    def test_racing_retries_and_takes(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            replies = list(pool.map(self.do, [self.sync] * 9))
            taken = list(pool.map(self.do, [["take", 201, 200]] * 9))
        self.assertEqual(
            Counter(v["status"] for v in replies), {"stored": 1, "replay": 8}
        )
        self.assertEqual(Counter(v["status"] for v in taken), {"review": 1, "empty": 8})

    def test_noncanonical_and_wrong_clock(self):
        raw = self.sync[-1]
        altered = [
            raw + " ",
            raw.replace("BOOK", "book"),
            raw.replace("99", "true"),
            raw.replace("Pages-1", "Pages-2"),
            raw.replace("Shop", "Next"),
        ]
        for bad in altered:
            with self.assertRaises(ValueError):
                self.do(["sync", 200, 200, bad])
        with self.assertRaises(ValueError):
            self.do(["sync", 201, 201, raw])
        self.assertEqual(self.do(self.sync)["status"], "stored")

    def test_limits(self):
        for payload in [
            [],
            [item(1, True)],
            [item(1, 5)] * 2,
            [[1, {"book": 10}]],
            [item(i, 5) for i in range(1, 130)],
        ]:
            with self.assertRaises(ValueError):
                p.publish("Shop", payload)
        with self.assertRaises(ValueError):
            p.publish("Shop", [[1, {"S" + str(i): 1 for i in range(2001)}]])
        self.assertEqual(p.inspect(None), {"status": "reject"})

    def test_recorded_parity(self):
        self.assertEqual(sum(r["calls"] for r in grid.read()["runs"].values()), 24576)
        self.assertEqual(display.grade(display.read())["counts"]["pages"], [5, 0])

    def test_retail_prior_absence_and_unknown(self):
        self.assertEqual(retail.check_window(100, [99, 0, 120, 99], 1, 3, True), 3)
        self.assertIsNone(retail.check_window(100, [120, 0, 99], 0, 2, True))
        self.assertIsNone(retail.check_window(100, [0, 120, 99], 0, 2, False))

    def test_analytic_blackout_hides_reentry_and_requires_same_quote(self):
        r = Counter()
        clock.recovery([0, 300, 320, 330, 1502], [120, 98, 120, 99, 97], 100, r)
        self.assertEqual(r["entries"], 2)
        self.assertEqual(r["over"], 1)
        self.assertEqual(r["hidden"], 1)
        self.assertEqual(r["read_4"], 2)
        self.assertEqual(r["pages_1"], 1)
        self.assertEqual(r["pages_60"], 0)
        self.assertEqual(r["now_1"], 0)

    def test_analytic_blackout_midnight_boundary(self):
        for drop in (85499, 85500):
            r = Counter()
            clock.recovery([0, drop], [120, 98], 100, r)
            self.assertEqual(r["no_return"], int(drop == 85500))
            self.assertEqual(r["pages_1"], 0)
