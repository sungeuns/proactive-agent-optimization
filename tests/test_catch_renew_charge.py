"""Price gate, one-cart budget and independent time-slot checks."""

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from itertools import permutations, product
from pathlib import Path

from tools import offerwatch_renew_charge as app

SAMPLE = app.EXAMPLE.encode()


def oracle(rows, method):
    # Inspect all untried entries anew at each slot. Never look at stock or
    # charged fees until a row has been chosen.
    def fits(r, amount):
        return amount <= r[2] and r[1] - amount >= r[3]

    pending = set(rows)
    ok = changed = checks = 0
    for now in (0, 2, 4):
        options = []
        for r in pending:
            expected = r[4] + r[5] + (r[6] if method in ("both", "posted") else 0)
            if r[-1] - now > 1 and fits(r, expected):
                options.append((r[-1], r[0], r, expected))
        if not options:
            continue
        _, _, winner, estimate = min(options)
        pending.remove(winner)
        checks += 1
        total = winner[4] + winner[5] + winner[7]
        if not winner[8] or not fits(winner, total):
            continue
        if total == estimate or method in ("recheck", "both"):
            ok += 1
            changed += int(total != estimate)
    eligible = sum(
        bool(r[8] and r[-1] > 1 and fits(r, r[4] + r[5] + r[7])) for r in rows
    )
    return eligible, {
        "checks": checks,
        "confirmed": ok,
        "revised": changed,
        "rejected": checks - ok,
        "missed": eligible - ok,
    }


class TestCharge(unittest.TestCase):
    def test_exact_and_corrected_threshold(self):
        self.assertEqual(app.threshold(100000, 94000, 1000), 94000)
        self.assertEqual(app.threshold(100000, 100000, 1000), 99000)
        self.assertLess(app.threshold(10, 20, 30), 0)
        for method, est, actual in product(app.METHODS, range(97, 102), range(97, 102)):
            expected = (
                est <= 99
                and actual <= 99
                and (est == actual or method in ("recheck", "both"))
            )
            self.assertEqual(app.permitted(100, 100, 1, est, actual, method), expected)
        for bad in (True, 0, -1, 10**9, 0.0, "1", None):
            with self.assertRaises(ValueError):
                app.threshold(100, 100, bad)
            with self.assertRaises(ValueError):
                app.permitted(100, 100, 1, bad, 99, "listed")
        with self.assertRaises(ValueError):
            app.permitted(100, 100, 1, 98, 98, "unlisted")

    def test_example_independent_of_input_order(self):
        original = app.audit(SAMPLE)
        self.assertEqual(original["eligible"], 3)
        self.assertEqual([original[m]["confirmed"] for m in app.METHODS], [2, 2, 3, 3])
        header, *rows = SAMPLE.splitlines()
        for order in permutations(rows):
            encoded = b"\xef\xbb\xbf" + b"\r\n".join([header, *order])
            self.assertEqual(app.audit(encoded), original)
        quoted = (
            b'"' + SAMPLE.strip().replace(b",", b'","').replace(b"\n", b'"\n"') + b'"'
        )
        self.assertEqual(app.audit(quoted), original)

    def test_wrong_surcharge_or_unavailable(self):
        # One active row. Others expire at exactly t=1 or are over budget.
        fixed = [SAMPLE.splitlines()[0]] + [
            f"{k},100000,100000,1000,95000,4000,0,0,1,1".encode() for k in "ABC"
        ]

        def check(unit, posted, actual, stock):
            candidate = (
                f"F,100000,100000,1000,{unit},4000,{posted},{actual},{stock},2".encode()
            )
            return app.audit(b"\n".join([*fixed, candidate]))

        stale = check(95000, 1, 0, 1)
        self.assertEqual(stale["eligible"], 1)
        self.assertEqual(stale["posted"]["checks"], 0)
        self.assertEqual(stale["both"]["missed"], 1)
        self.assertEqual(stale["listed"]["confirmed"], 1)
        small = check(94990, 2, 3, 1)
        self.assertEqual([small[m]["revised"] for m in app.METHODS], [0, 1, 0, 1])
        self.assertEqual([small[m]["confirmed"] for m in app.METHODS], [0, 1, 0, 1])
        empty = check(95000, 0, 0, 0)
        self.assertEqual(empty["eligible"], 0)
        self.assertEqual(empty["both"]["rejected"], 1)

    def test_slot_oracle(self):
        checked = 0
        for terms in product(((0, 0, 1), (0, 1, 1), (1, 0, 1), (0, 0, 0)), repeat=4):
            for ends in [
                (1, 3, 5, 6),
                (2, 2, 4, 6),
                (1, 1, 1, 1),
                (2, 4, 4, 5),
                (6, 6, 6, 6),
                (86400, 4, 3, 2),
            ]:
                rows = [
                    (k, 100, 100, 1, 94 + i % 2, 4, *fees, end)
                    for i, (k, fees, end) in enumerate(
                        zip("BAc0", terms, ends, strict=True)
                    )
                ]
                body = "\n".join([app.HEADER, *[",".join(map(str, r)) for r in rows]])
                got = app.audit(body.encode())
                for m in app.METHODS:
                    goal, expected = oracle(rows, m)
                    self.assertEqual(got["eligible"], goal)
                    self.assertEqual(got[m], expected)
                    checked += 1
        self.assertEqual(checked, 6144)

    def test_bad_input(self):
        invalid = [
            SAMPLE + b"\n",
            SAMPLE.replace(b"OW-A", b"ow-f"),
            SAMPLE.replace(b"OW-A", b"=1"),
            SAMPLE.replace(b"OW-A", b"a" * 65),
            SAMPLE.replace(b"OW-B", b'"OW-B"x'),
            SAMPLE.replace(b",cap,", b",start,"),
            SAMPLE.replace(b"4000,", b"04000,"),
            SAMPLE.replace(b"4000,", b"-1,"),
            SAMPLE.replace(b"4000,", b"0.1,"),
            SAMPLE.replace(b"95000,", b"0,"),
            SAMPLE.replace(b"95000,", b"999999999,"),
            SAMPLE.replace(b",1,6", b",2,6"),
            SAMPLE.replace(b",1,6", b",1,86401"),
            SAMPLE.replace(b",1,6", b",1,0"),
            SAMPLE.splitlines()[0],
            SAMPLE.replace(b",1000,", b",,,,,"),
            b"\x80",
            b" " * 65537,
            b"",
        ]
        for i, raw in enumerate(invalid):
            with self.subTest(i=i), self.assertRaises((ValueError, csv.Error)):
                app.audit(raw)

    def test_portable_cli_aggregate_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "charge.py").write_bytes(Path(app.__file__).read_bytes())

            def run(*args):
                return subprocess.run(
                    [sys.executable, "-I", "-B", "-S", "charge.py", *args],
                    cwd=base,
                    capture_output=True,
                    timeout=6,
                    check=False,
                )

            self.assertEqual(run("--example").stdout.replace(b"\r", b""), SAMPLE)
            path = base / "private.csv"
            path.write_bytes(SAMPLE.replace(b"OW-A", b"private-item"))
            r = run(path.name)
            self.assertEqual(r.returncode, 0)
            self.assertEqual(json.loads(r.stdout), app.audit(SAMPLE))
            self.assertEqual(r.stderr, b"")
            for forbidden in (b"private", b"OW-", b"100000", b"95000", b"4000"):
                self.assertNotIn(forbidden, r.stdout)
            path.write_bytes(b"private")
            for args in (
                (path.name,),
                ("--example", path.name),
                ("--private",),
                ("--ex",),
                (),
            ):
                denied = run(*args)
                self.assertEqual(denied.returncode, 2)
                self.assertEqual(denied.stdout, b"")
                self.assertEqual(denied.stderr.decode().strip(), app.ERROR)
            self.assertEqual(len(list(base.iterdir())), 2)
