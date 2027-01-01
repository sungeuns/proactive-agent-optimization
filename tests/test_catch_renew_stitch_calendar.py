import json
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from tools import offerwatch_renew_stitch_calendar as c

EX = Path(__file__).resolve().parents[1] / "examples/renew-stitch"
CAL = (EX / "calendar.csv").read_bytes()
OBS = (EX / "observations.csv").read_bytes()
HEAD = (c.CALENDAR + "\n").encode()
QUOTES = (c.PRICES + "\n").encode()
SIGNAL = b"Demo,RP-01,63122,2024-02-25T09:00:00Z,2024-03-01\n"
PREV = b"Demo,RP-01,63122,2024-02-29T09:00:00Z,100000\n"
NOW = b"Demo,RP-01,63122,2024-03-01T09:00:00Z,95000\n"
PAIR = QUOTES + PREV + NOW


class Calendar(unittest.TestCase):
    def test_review(self):
        data = c.audit(CAL, OBS, review=True)
        text = c.report(data)
        self.assertNotIn("Demo", text)
        self.assertNotIn("63122", text)
        self.assertEqual(
            data.pop("reviewRows"),
            {
                "noSchedule": [7],
                "scope": [10],
                "missingToday": [8],
                "missingPrevious": [9],
                "offTarget": [5, 6],
                "shortLead": [4, 7],
                "partialWindow": [3],
            },
        )
        self.assertEqual(data, c.audit(CAL, OBS))

    def test_review_limit(self):
        calendar = HEAD + b"".join(
            SIGNAL.replace(b"Demo", f"S{i}".encode()) for i in range(40)
        )
        d = c.audit(calendar, QUOTES, review=True)
        self.assertEqual(d["unknown"]["scope"], 40)
        self.assertEqual(d["reviewRows"]["scope"], list(range(2, 22)))
        d = c.audit(calendar, QUOTES, "S30", review=True)
        self.assertEqual(d["reviewRows"]["scope"], [32])

    def test_example(self):
        d = c.audit(CAL, OBS)
        self.assertEqual(
            (d["pairs"], d["drops"], d["noSchedule"], d["lessThanOneDayOrLate"]),
            (9, 4, 1, 1),
        )
        self.assertEqual(d["missingPairsInSpan"], 2)
        self.assertEqual(d["repeatedSchedules"], 1)
        self.assertEqual(d["offTarget"], {"count": 2, "total": 5, "percent": 40.0})
        self.assertEqual(
            d["unknown"],
            {"scope": 1, "missingToday": 1, "missingPrevious": 1, "missingBoth": 0},
        )
        for n, num in (("5", 1), ("4", 2)):
            row = d["leadDays"][n]
            self.assertEqual(row["coverage"], c.ratio(num, 4))
            self.assertEqual(row["extra"], c.ratio(num, 5))
            self.assertEqual(row["precision"], c.ratio(num, 2 * num))
            self.assertEqual(row["observedWindow"], c.ratio(0, num))

    def test_utf8(self):
        bom = b"\xef\xbb\xbf"
        self.assertEqual(
            c.audit(bom + CAL.replace(b"\n", b"\r\n"), OBS.rstrip(b"\n")),
            c.audit(CAL, OBS),
        )

    def test_no_announcements(self):
        d = c.audit(HEAD, PAIR)
        self.assertEqual(d["noSchedule"], 1)
        self.assertEqual(d["leadDays"]["5"]["coverage"], c.ratio(0, 1))
        self.assertIsNone(d["leadDays"]["5"]["extra"]["percent"])
        self.assertIsNone(d["leadDays"]["5"]["precision"]["percent"])

    def test_no_observations(self):
        d = c.audit(HEAD + SIGNAL, QUOTES)
        self.assertEqual(d["unknown"]["scope"], 1)
        self.assertEqual(d["pairs"], 0)
        self.assertIsNone(d["leadDays"]["5"]["coverage"]["percent"])
        self.assertIn("해당 없음", c.report(d))

    def test_scope(self):
        for before, after in (
            (b"Demo", b"demo"),
            (b"RP-01", b"RP-02"),
            (b"63122", b"04524"),
        ):
            d = c.audit(HEAD + SIGNAL.replace(before, after), PAIR)
            self.assertEqual(d["unknown"]["scope"], 1)
            self.assertEqual(d["noSchedule"], 1)
            self.assertEqual(
                c.audit(HEAD + SIGNAL, QUOTES + PREV + NOW.replace(before, after))[
                    "pairs"
                ],
                0,
            )

    def test_shop(self):
        mixed = PAIR + (PREV + NOW).replace(b"Demo", b"Second")
        self.assertEqual(c.audit(HEAD + SIGNAL, mixed)["drops"], 2)
        self.assertEqual(
            c.audit(HEAD + SIGNAL, mixed, "Demo"), c.audit(HEAD + SIGNAL, PAIR)
        )
        self.assertEqual(c.audit(HEAD + SIGNAL, mixed, "Second")["noSchedule"], 1)
        with self.assertRaises(ValueError):
            c.audit(HEAD + SIGNAL, mixed, "Other")

    def test_gap_not_bridged(self):
        for observations, case in (
            (PREV, "missingToday"),
            (NOW, "missingPrevious"),
            (PREV.replace(b"02-29", b"02-28"), "missingBoth"),
        ):
            d = c.audit(HEAD + SIGNAL, QUOTES + observations)
            self.assertEqual(d["unknown"][case], 1)
            self.assertEqual(d["offTarget"]["total"], 0)
        d = c.audit(HEAD + SIGNAL, PAIR.replace(b"02-29", b"02-28"))
        self.assertEqual(d["pairs"], 0)
        self.assertEqual(d["missingPairsInSpan"], 2)

    def test_immutable_reschedule(self):
        moved = SIGNAL.replace(b"03-01", b"03-02")
        following = NOW.replace(b"03-01", b"03-02").replace(b"95000", b"91000")
        d = c.audit(HEAD + SIGNAL + moved, PAIR + following)
        self.assertEqual(d["schedules"], 2)
        self.assertEqual(d["offTarget"], c.ratio(1, 2))
        self.assertEqual(d["leadDays"]["5"]["extra"], c.ratio(1, 1))

    def test_duplicate_reorder(self):
        late = SIGNAL.replace(b"02-25", b"02-28")
        d = c.audit(HEAD + SIGNAL + late, PAIR + NOW)
        self.assertEqual(d, c.audit(HEAD + late + SIGNAL, QUOTES + NOW + PREV + NOW))
        self.assertEqual(d["repeatedSchedules"], 1)
        self.assertEqual(d["duplicateObservations"], 1)
        self.assertEqual(d["leadDays"]["5"]["coverage"]["count"], 1)

    def test_window(self):
        four = b"".join(
            PREV.replace(b"02-29", f"02-{i}".encode()) for i in range(25, 29)
        )
        d = c.audit(HEAD + SIGNAL, PAIR + four)
        self.assertEqual(d["leadDays"]["5"]["observedWindow"], c.ratio(1, 1))
        d = c.audit(HEAD + SIGNAL, PAIR + four.split(b"\n", 1)[1])
        self.assertEqual(d["leadDays"]["5"]["observedWindow"], c.ratio(0, 1))
        self.assertEqual(d["leadDays"]["4"]["observedWindow"], c.ratio(1, 1))

    def test_boundaries(self):
        day = datetime(2024, 3, 1, 9, tzinfo=UTC)
        for lead in (-1, 0, 1, 2, 3, 4, 5, 6):
            for delta in (-1, 0, 1):
                seconds = lead * 86400 + delta
                stamp = (day - timedelta(seconds=seconds)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                )
                row = f"Demo,RP-01,63122,{stamp},2024-03-01\n".encode()
                for prev in (1, 19, 20, 101, 999999999):
                    for now in {max(1, prev * 95 // 100), prev * 95 // 100 + 1}:
                        pair = (
                            QUOTES
                            + PREV.replace(b"100000", str(prev).encode())
                            + NOW.replace(b"95000", str(now).encode())
                        )
                        d = c.audit(HEAD + row, pair)
                        drop = (prev - now) * 20 >= prev
                        self.assertEqual(d["drops"], int(drop))
                        for n in (1, 4, 5):
                            table = d["leadDays"][str(n)]
                            announced = seconds >= n * 86400
                            self.assertEqual(
                                table["coverage"]["count"], int(drop and announced)
                            )
                            self.assertEqual(
                                table["extra"]["count"], int(not drop and announced)
                            )

    def test_bad_inputs(self):
        for raw in (
            b"",
            QUOTES,
            HEAD + SIGNAL + b"\n",
            HEAD + SIGNAL + b"x",
            HEAD + SIGNAL.replace(b"Demo", b"=SUM"),
            HEAD + SIGNAL.replace(b"02-25", b"02-30"),
            HEAD + SIGNAL.replace(b"03-01", b"02-30"),
            HEAD + SIGNAL.replace(b"09:", b"9:"),
            HEAD + SIGNAL.replace(b"Z", b"+09:00"),
            HEAD + SIGNAL.replace(b"63122", b"122"),
            HEAD + SIGNAL.replace(b"03-01", b"0301"),
        ):
            with self.assertRaises(ValueError):
                c.audit(raw, PAIR)
        for value in (b"0", b"09", b"1.0", b"1e5", b"1000000000", b"-1", b"1,2", b" "):
            with self.assertRaises(ValueError):
                c.audit(HEAD, PAIR.replace(b"95000", value))

    def test_clock_and_quote_conflict(self):
        for quote in (
            PAIR + NOW.replace(b"95000", b"95001"),
            PAIR.replace(b"03-01T09", b"03-01T10"),
        ):
            with self.assertRaises(ValueError):
                c.audit(HEAD + SIGNAL, quote)

    def test_portable(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "새 매장"
            home.mkdir()
            (home / "calendar.py").write_bytes(Path(c.__file__).read_bytes())
            (home / "calendar.csv").write_bytes(CAL)
            (home / "observations.csv").write_bytes(OBS)

            def run(*args):
                return subprocess.run(
                    [sys.executable, "-I", "-B", "-S", "calendar.py", *args],
                    cwd=home,
                    check=False,
                    capture_output=True,
                    timeout=10,
                )

            result = run("calendar.csv", "observations.csv", "--json", "--shop", "Demo")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), c.audit(CAL, OBS))
            review = run("calendar.csv", "observations.csv", "--review", "--json")
            self.assertEqual(json.loads(review.stdout), c.audit(CAL, OBS, review=True))
            self.assertNotIn(b"Demo", result.stdout)
            self.assertEqual(run("--self-test").returncode, 0)
            self.assertIn(
                "미확인", run("calendar.csv", "observations.csv").stdout.decode()
            )
            error = run("observations.csv", "calendar.csv", "--json")
            self.assertEqual(error.returncode, 2)
            self.assertEqual(error.stdout, b"")
            self.assertNotIn(b"Traceback", error.stderr)
            self.assertEqual(run("missing", "observations.csv").returncode, 2)
