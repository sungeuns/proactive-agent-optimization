import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import offerwatch_renew_postmark as postmark

HEADER = "case,route,expected,saved_ms,deadline_ms,worker_ms,received_ms,http,cart_ms,shown_ms,last_ms,hidden_ms,screen"
GOOD = "one,a,1,1000,5000,1100,1200,204,1400,1500,2500,4999,shown"
QUIET = "one,b,1,1000,5000,,,,,,,,quiet"


def csv(*rows):
    return "\n".join((HEADER, *rows)).encode()


def change(row=GOOD, **changes):
    values = dict(zip(HEADER.split(","), row.split(",")))
    values.update(changes)
    return ",".join(str(values[k]) for k in HEADER.split(","))


class Postmark(unittest.TestCase):
    def test_independent_http_and_screen(self):
        result = postmark.diagnose(
            csv(
                change(http=503),
                change(QUIET, case="two", route="a", http=204),
                change(QUIET, case="three", route="a", screen="unknown"),
                change(case="four", expected=0, cart_ms=""),
                change(case="five", expected=""),
                change(QUIET, case="six", route="a", expected=0),
                change(case="seven", cart_ms=""),
            )
        )
        self.assertEqual((result["rows"], result["cases"], result["pairs"]), (7, 7, []))
        route = result["routes"]["a"]
        self.assertEqual(
            {k: v for k, v in route.items() if isinstance(v, int)},
            {
                "rows": 7,
                "expected": 4,
                "negative": 2,
                "unlabelled": 1,
                "correct": 1,
                "missed": 1,
                "wrong": 1,
                "quiet": 2,
                "unknown": 1,
                "unverified": 1,
                "late": 0,
                "short": 0,
            },
        )
        self.assertEqual(
            route["headroom"]["cart_ms"], {"ready": 1, "missing": 3, "late": 0}
        )
        self.assertEqual(route["lags"]["cart_shown"]["count"], 2)

    def test_cutoffs_and_overlap(self):
        for visible in (999, 1000, 1001):
            for hidden in (4999, 5000, 5001):
                for remaining in (1419, 1420, 1421):
                    shown = 5000 - remaining
                    row = change(
                        cart_ms=shown,
                        shown_ms=shown,
                        last_ms=shown + visible,
                        hidden_ms=hidden,
                    )
                    route = postmark.diagnose(csv(row))["routes"]["a"]
                    self.assertEqual(
                        route["headroom"]["shown_ms"]["ready"], int(remaining >= 1420)
                    )
                    self.assertEqual(
                        route["headroom"]["cart_ms"]["late"], int(remaining < 1420)
                    )
                    self.assertEqual(route["late"], int(hidden >= 5000))
                    self.assertEqual(route["short"], int(visible < 1000))
                    self.assertEqual(
                        route["correct"], int(visible >= 1000 and hidden < 5000)
                    )

    def test_nearest_rank_uses_only_obs_with_both_times(self):
        rows = [change(QUIET, case=f"q{i}", worker_ms=1000 + i) for i in range(20)]
        rows.append(change(QUIET, received_ms=1200, cart_ms=1400))
        lags = postmark.diagnose(csv(*reversed(rows)))["routes"]["b"]["lags"]
        self.assertEqual(
            lags["saved_worker"],
            {"count": 20, "median_ms": 9, "p95_ms": 18, "max_ms": 19},
        )
        self.assertEqual(
            lags["worker_received"],
            {"count": 0, "median_ms": None, "p95_ms": None, "max_ms": None},
        )
        self.assertEqual(lags["received_cart"]["median_ms"], 200)

    def test_compare_shared_observable_positives(self):
        rows = [change(route="third", case="other")]
        for i, (a, b) in enumerate(
            [
                (GOOD, GOOD),
                (GOOD, QUIET),
                (QUIET, GOOD),
                (change(last_ms=1500), change(hidden_ms=5000)),
                (GOOD, change(QUIET, screen="unknown")),
                (change(cart_ms=""), QUIET),
                (change(expected=0), change(expected=0)),
                (change(expected=""), change(expected="")),
            ]
        ):
            rows.extend((change(a, case=i, route="a"), change(b, case=i, route="b")))
        result = postmark.diagnose(csv(*rows))
        self.assertEqual(result, postmark.diagnose(csv(*reversed(rows))))
        self.assertEqual(
            result["pairs"],
            [
                {
                    "a": "a",
                    "b": "b",
                    "comparable": 4,
                    "both": 1,
                    "a_only": 1,
                    "b_only": 1,
                    "neither": 1,
                },
                {
                    "a": "a",
                    "b": "third",
                    "comparable": 0,
                    "both": 0,
                    "a_only": 0,
                    "b_only": 0,
                    "neither": 0,
                },
            ],
        )

    def test_optional_bom_and_times(self):
        raw = csv(
            change(
                case="c" * 48, route="a.-_0", worker_ms="", received_ms="", http=100
            ),
            change(QUIET, http=599, deadline_ms="9" * 15),
        )
        self.assertEqual(
            postmark.diagnose(raw),
            postmark.diagnose(b"\xef\xbb\xbf" + raw.replace(b"\n", b"\r\n") + b"\r\n"),
        )
        self.assertEqual(postmark.diagnose(raw)["routes"]["a.-_0"]["correct"], 1)

    def test_invalid(self):
        broken = [
            "",
            b"",
            csv(),
            csv(GOOD) + b"\xff",
            b"a" * (postmark.LIMIT + 1),
            csv(GOOD, GOOD),
            csv(GOOD, QUIET) + b"\r\n",
            csv(GOOD) + b"\n\n",
            csv(GOOD) + b"\r",
            csv(GOOD) + b",",
            csv(GOOD)[:-6],
            csv(GOOD, change(QUIET, expected=0)),
            csv(GOOD, change(QUIET, saved_ms=1001)),
            csv(GOOD, change(QUIET, deadline_ms=6000)),
            csv(change(QUIET, screen="shown")),
        ]
        for key, values in {
            "case": ["", "-a", " x", "a" * 49, '"a"', "가"],
            "route": ["", ".b", "=1"],
            "expected": ["2", "01", " "],
            "saved_ms": ["", "00", "0", "-4", "010", "١"],
            "deadline_ms": ["", 1000, 999, "1" * 16],
            "worker_ms": [999, "7.1", 1300],
            "http": [99, 600, "0200", "2e2"],
            "cart_ms": [1199, 1501],
            "screen": ["", "quiet", "unknown", "yes"],
            "shown_ms": [1399, ""],
            "last_ms": [1499, ""],
            "hidden_ms": [2499, ""],
        }.items():
            broken.extend(csv(change(**{key: value})) for value in values)
        for raw in broken:
            with self.subTest(raw=raw[:150]), self.assertRaises(ValueError):
                postmark.diagnose(raw)

    def test_limits(self):
        rows = [change(QUIET, case=i) for i in range(10000)]
        self.assertEqual(postmark.diagnose(csv(*rows))["rows"], 10000)
        with self.assertRaises(ValueError):
            postmark.diagnose(csv(*rows, QUIET))

    def test_standalone_cli(self):
        cli = Path(postmark.__file__).resolve()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "demo.csv"
            command = [sys.executable, "-I", "-B", "-S", str(cli), str(path)]
            path.write_bytes(csv(GOOD, QUIET))
            success = subprocess.run(
                command, cwd=folder, capture_output=True, check=True
            )
            self.assertEqual(
                json.loads(success.stdout), postmark.diagnose(path.read_bytes())
            )
            self.assertNotIn(b'"one"', success.stdout)
            path.write_bytes(csv(GOOD, "customer-secret"))
            failure = subprocess.run(
                command, cwd=folder, capture_output=True, check=False
            )
            self.assertNotEqual(failure.returncode, 0)
            self.assertEqual(failure.stdout, b"")
            self.assertNotIn(b"secret", failure.stderr)


if __name__ == "__main__":
    unittest.main()
