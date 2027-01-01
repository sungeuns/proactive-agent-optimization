"""Independent checks of seller repair, missing intervals and private registration."""

import itertools
import json
import subprocess
import sys
import unittest
from copy import deepcopy

from tools import offerwatch_renew_repair as p


def make(seq):
    archive = []
    visible = []
    slots = []
    for i, kind in enumerate(seq, 1):
        a = i * 10
        rows = [
            ["A", 120, 120 if kind == "N" else 90, kind != "N"],
            ["B", 100, 70, True],
        ]
        ok = p.frame(a, a + 1, rows)
        if kind == "!":
            rows[0][2] = 120
        if kind == "?":
            rows.pop(0)
        archive.append(ok)
        visible.append(None if kind == "_" else p.frame(a, a + 1, rows))
        slots.append([a, a + 1, p.digest(ok)])
    return [1, ["B", "A"], slots], visible, archive


class Coverage(unittest.TestCase):
    def test_policy_matches_full_history_and_never_manufactures_an_observation(self):
        for middle in itertools.product("SN!?_", repeat=4):
            seq = "S" + "".join(middle) + "S"
            manifest, live, archive = make(seq)
            report, log = p.resolve(manifest, live, None)
            calls = []

            def fetch(i, calls=calls, archive=archive):
                calls.append(i)
                return archive[i]

            repaired, recovery = p.resolve(manifest, live, fetch)
            self.assertEqual(repaired, p.resolve(manifest, archive, None)[0])
            self.assertEqual(calls, [i for i, c in enumerate(seq) if c in "!?_"])
            self.assertEqual([x[1] for x in log if x[2]], ["gap"] * len(calls))
            self.assertEqual(
                [x[1] for x in recovery if x[2]], ["restored"] * len(calls)
            )
            for start in range(5):
                suffix = seq[start + 1 : -1]
                last = max([i for i, c in enumerate(suffix) if c in "!?_"], default=-1)
                for strict in (True, False):
                    opts = {
                        "since": (start + 1) * 10 + 1,
                        "review": 60,
                        "strict": strict,
                    }
                    result, packet = p.read(report, **opts)
                    self.assertEqual("A" in result["uncertain"], last >= 0)
                    self.assertEqual("B" in result["uncertain"], "_" in suffix)
                    self.assertEqual(
                        result["check"],
                        ["A"]
                        if "N" in suffix[last + 1 :] and (not strict or last < 0)
                        else [],
                    )
                    self.assertEqual(
                        p.cal.inspect(packet, opts["since"], 60)["check"],
                        result["check"],
                    )
                    fixed = p.read(repaired, **opts)[0]
                    self.assertEqual(
                        fixed,
                        {"check": ["A"] if "N" in suffix else [], "uncertain": []},
                    )

    def test_recovery_is_never_inferred_from_a_matching_price_or_unsupported_copy(self):
        manifest, live, archive = make("S!NS")
        unchanged = p.resolve(manifest, live, None)[0]
        self.assertEqual(p.resolve(manifest, live, lambda _: None)[0], unchanged)
        for wrong in (archive[2], archive[1] + b" ", live[1], b""):
            with self.assertRaises(ValueError):
                p.resolve(manifest, live, lambda _, blob=wrong: blob)
        for wrong in (live[1], archive[2], archive[1].replace(b"70", b"69")):
            # Even a matching digest cannot resolve a contradiction in another cell.
            alt = deepcopy(manifest)
            alt[2][1][2] = p.digest(wrong)
            with self.assertRaises(ValueError):
                p.resolve(alt, live, lambda _, blob=wrong: blob)
        manifest[2][1][2] = None
        self.assertEqual(
            p.resolve(manifest, live, lambda _: self.fail("unbound"))[0], unchanged
        )

    def test_missing_or_conflicting_current_price_holds_the_panel(self):
        for suffix in "!?_":
            manifest, live, archive = make("SN" + suffix)
            with self.assertRaises(ValueError):
                p.resolve(manifest, live, archive.__getitem__)
        manifest, live, _ = make("SNSS")
        for row in (
            live[0],
            live[1] + b" ",
            live[1].replace(b'"A"', b'"B"'),
            live[1].replace(b"70", b"69"),
            live[1].replace(b"70", b"true"),
            live[1].replace(b'"A"', b'"C"'),
        ):
            with self.assertRaises(ValueError):
                p.resolve(manifest, [live[0], row, *live[2:]], None)

    def test_uncertainty_between_cutoffs_and_known_capture_start(self):
        manifest, live, _ = make("S!NS")
        manifest[0] = 5
        report, _ = p.resolve(manifest, live, None)
        for since, held, chosen in [
            (4, ["A", "B"], []),
            (5, ["A"], []),
            (20, ["A"], []),
            (21, [], ["A"]),
            (29, [], ["A"]),
            (30, [], []),
        ]:
            result, _ = p.read(report, since=since, review=40)
            self.assertEqual(result, {"uncertain": held, "check": chosen})
        self.assertNotIn(b"since", report)

    def test_malformed_envelope_and_unsupported_tables(self):
        manifest, live, _ = make("S!NS")
        raw, _ = p.resolve(manifest, live, None)
        for gap in (
            [["B", 1, 2], ["A", 2, 3]],
            [["A", 9, 10], ["A", 11, 12]],
            [["A", 30, 31]],
            [["C", 20, 21]],
            [["A", 9, 40]],
            [["A", True, 10]],
        ):
            doc = json.loads(raw)
            doc[2] = gap
            with self.assertRaises(ValueError):
                p.read(p.encode(doc), since=11, review=40)
        for change in (
            [1, ["A", "A"], manifest[2]],
            [12, *manifest[1:]],
            [1, ["A", "B"], manifest[2][::-1]],
        ):
            with self.assertRaises(ValueError):
                p.resolve(change, live, None)

    def test_cli_private_read_and_fail_closed(self):
        manifest, live, _ = make("S!NS")
        raw = p.encode([manifest, [json.loads(x) for x in live]])

        def run(data, *args):
            return subprocess.run(
                [sys.executable, "-B", "-m", "tools.offerwatch_renew_repair", *args],
                input=data,
                capture_output=True,
                check=False,
                timeout=10,
            )

        public = run(raw, "publish")
        self.assertEqual(public.returncode, 0)
        for mode, hits in (("strict", []), ("witness", ["A"])):
            self.assertEqual(
                json.loads(run(public.stdout, mode, "11", "40").stdout)["check"], hits
            )
        for data in (raw[:-1], b"x" * (p.LIMIT + 1), b"[null, [1]]", b'{"bad":9}'):
            failure = run(data, "publish")
            self.assertEqual(
                (failure.returncode, failure.stdout, failure.stderr),
                (2, b"", b"hold\n"),
            )
