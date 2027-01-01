"""Audit a watch against an independent millisecond model and the shipped CLI."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from itertools import pairwise, product
from pathlib import Path
from zipfile import ZipFile

from optional import lantern_latch_pulse_gap_window_resume_kit as kit
from tools import lantern_latch_pulse_gap_window_pair_audit as audit

HEADER = b"kind,start_ms,end_ms\n"
WEEK = 604800000
HISTORY = 10800000
EXAMPLE = {
    "mode": "capacity",
    "sent": False,
    "opportunities": 5,
    "primary": 2,
    "backup": 3,
    "both": 1,
    "either": 4,
    "added": 2,
    "unreachable": 1,
    "too_short": 1,
    "first_primary": 2,
    "first_backup": 2,
    "possible_95": False,
}


def csv(deals, primary=(), backup=()):
    pairs = (("DEAL", deals), ("PRIMARY", primary), ("BACKUP", backup))
    return HEADER + b"".join(
        f"{kind},{start},{end}\n".encode("ascii")
        for kind, ranges in pairs
        for start, end in ranges
    )


def reference(deals, screen):
    """Try each starting millisecond. The last required instant must still be on."""
    on = bytearray(deals[-1][1])
    for start, end in screen:
        on[start:end] = b"1" * (end - start)
    return [
        next(
            (
                t
                for t in range(a, min(b, a + HISTORY) - 4630)
                if on[t : t + 4631] == b"1" * 4631
            ),
            None,
        )
        for a, b in deals
    ]


class PairAudit(unittest.TestCase):
    def test_exhaustive_short_windows_against_discrete_reference(self):
        deals = [(0, 4634), (4634, 9268)]
        edges = [0, 2, 4631, 4634, 4636, 9265, 9268]
        slots = list(pairwise(edges))
        samples = []
        for mask in product((False, True), repeat=len(slots)):
            screen = [slot for slot, on in zip(slots, mask, strict=True) if on]
            expected = reference(deals, screen)
            parsed = audit.parse(csv(deals, screen))
            self.assertEqual(list(audit.earliest(deals, parsed["PRIMARY"])), expected)
            samples.append((screen, expected))
        for (primary, left), (backup, right) in product(samples, repeat=2):
            expected = []
            for a, b in zip(left, right, strict=True):
                options = [(t, k) for k, t in enumerate((a, b)) if t is not None]
                expected.append(min(options)[1] if options else None)
            row = audit.audit(csv(deals, primary, backup))
            self.assertEqual(row["first_primary"], expected.count(0))
            self.assertEqual(row["first_backup"], expected.count(1))
            self.assertEqual(row["unreachable"], expected.count(None))
            self.assertEqual(row["primary"], 2 - left.count(None))
            self.assertEqual(row["backup"], 2 - right.count(None))
            self.assertEqual(row["either"], 2 - expected.count(None))
            self.assertEqual(
                row["added"],
                sum(
                    a is None and b is not None
                    for a, b in zip(left, right, strict=True)
                ),
            )
            self.assertEqual(
                row["both"],
                sum(
                    a is not None and b is not None
                    for a, b in zip(left, right, strict=True)
                ),
            )

    def test_touching_permission_per_screen_never_splices_deals_or_screens(self):
        trial = audit.audit(csv([(0, 6000)], [(0, 3000)], [(3000, 6000)]))
        self.assertEqual((trial["either"], trial["too_short"]), (0, 0))
        trial = audit.audit(csv([(0, 6000)], [(0, 3000), (3001, 6000)]))
        self.assertEqual(trial["either"], 0)
        trial = audit.audit(csv([(0, 6000)], [(0, 3000), (3000, 6000)]))
        self.assertEqual(trial["primary"], 1)
        trial = audit.audit(csv([(0, 3000), (3000, 6000)], [(0, 6000)]))
        self.assertEqual(
            (trial["opportunities"], trial["too_short"], trial["either"]), (2, 2, 0)
        )

    def test_span_history_and_week_end_strict_boundaries(self):
        for length, possible in ((4629, 0), (4630, 0), (4631, 1)):
            for deal, screen in (
                ((0, length), (0, 5000)),
                ((0, 5000), (0, length)),
                ((WEEK - 5000, WEEK), (WEEK - length, WEEK)),
                ((100, HISTORY + 5000), (100 + HISTORY - length, HISTORY + 5000)),
            ):
                row = audit.audit(csv([deal], backup=[screen]))
                self.assertEqual(row["either"], possible, (deal, screen))
                self.assertEqual(row["first_backup"], possible)
                self.assertEqual(row["too_short"], int(deal[1] - deal[0] <= 4630))

    def test_disjoint_times_can_both_work_and_ties_favor_primary(self):
        deals = [(0, 20000), (20000, 40000), (40000, 60000)]
        primary = [(10000, 15000), (20000, 26000), (40000, 50000)]
        backup = [(0, 5000), (20000, 26000), (41000, 52000)]
        r = audit.audit(csv(deals, primary, backup))
        self.assertEqual((r["both"], r["added"], r["either"]), (3, 0, 3))
        self.assertEqual((r["first_primary"], r["first_backup"]), (2, 1))
        self.assertEqual(audit.audit(csv(deals))["unreachable"], 3)

    def test_possible_95_includes_short_and_uncovered_opportunities(self):
        for count, passable in ((19, False), (20, True), (21, True)):
            deals = [(i * 5000, (i + 1) * 5000) for i in range(count - 1)]
            end = deals[-1][1]
            r = audit.audit(csv(deals + [(end, end + 1)], [(0, end + 1)]))
            self.assertEqual((r["too_short"], r["unreachable"]), (1, 1))
            self.assertIs(r["possible_95"], passable)

    def test_example_bom_crlf_and_interleaving(self):
        self.assertEqual(audit.audit(audit.EXAMPLE), EXAMPLE)
        self.assertEqual(
            audit.audit(b"\xef\xbb\xbf" + audit.EXAMPLE.replace(b"\n", b"\r\n")),
            EXAMPLE,
        )
        raw = HEADER + b"PRIMARY,0,100\nDEAL,0,10000\nBACKUP,500,9500\nPRIMARY,100,5000"
        self.assertEqual(audit.parse(raw)["PRIMARY"], [(0, 5000)])
        self.assertEqual(audit.audit(raw)["both"], 1)

    def test_invalid_input_does_not_become_success_or_zero_opportunities(self):
        for raw in (
            "",
            b"",
            HEADER,
            HEADER + b"PRIMARY,0,1\n",
            HEADER + b"DEAL,1,1\n",
            HEADER + b"DEAL,-1,2",
            HEADER + b"DEAL,5,3",
            HEADER + b"DEAL,00,1",
            HEADER + b"DEAL,0,604800001",
            HEADER + b"DEAL,0,2.5",
            HEADER + b"DEAL,0,2,3",
            HEADER + b"DEAL,0,1000\nSECOND,0,1000",
            HEADER + b"DEAL,0,10\nDEAL,9,12",
            HEADER + b"DEAL,1,3\nDEAL,0,1",
            HEADER + b"DEAL,0,10\nPRIMARY,0,4\nPRIMARY,0,4",
            HEADER + b"DEAL,0,10\nBACKUP,4,5\nBACKUP,0,4",
            HEADER + b"DEAL,0,10\n\n",
            HEADER + b"DEAL,0,10\n\xff",
            HEADER + b"x" * (2 * 1024 * 1024),
        ):
            with self.assertRaises(ValueError):
                audit.audit(raw)
        raw = csv([(0, 60000)], [(i, i + 1) for i in range(49999)])
        self.assertEqual(audit.parse(raw)["PRIMARY"], [(0, 49999)])
        with self.assertRaises(ValueError):
            audit.audit(raw + b"PRIMARY,49999,50000\n")


@unittest.skipUnless(
    sys.platform == "linux", "Resume requires Linux atomic database creation"
)
class PairPilot(unittest.TestCase):
    def test_fresh_unpacked_processes_and_redacted_errors(self):
        raw = kit.build()
        kit.verify(raw)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve() / "OfferWatch-Resume"
            with ZipFile(io.BytesIO(raw)) as bundle:
                bundle.extractall(folder.parent)
            program = folder / "OfferWatch-Resume.pyz"
            with ZipFile(program) as app:
                for suffix in ("pair", "pair_audit"):
                    path = f"tools/lantern_latch_pulse_gap_window_{suffix}.py"
                    self.assertEqual(app.read(path), (kit.ROOT / path).read_bytes())

            def run(*args, hold=False):
                proc = subprocess.run(
                    [sys.executable, "-I", "-B", "-S", program.name, *args],
                    cwd=folder,
                    env={"TMPDIR": str(folder)},
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    check=False,
                    timeout=6,
                )
                self.assertEqual(proc.returncode, 2 if hold else 0, proc.stderr[:100])
                if hold:
                    self.assertEqual(proc.stdout, b"")
                    self.assertEqual(proc.stderr, b'{"status":"hold","sent":false}\n')
                else:
                    self.assertEqual(proc.stderr, b"")
                return proc.stdout

            original = {f.name: f.read_bytes() for f in folder.iterdir()}
            sample = run("pair-example")
            self.assertEqual(sample, audit.EXAMPLE)
            path = folder / "windows.csv"
            path.write_bytes(sample)
            self.assertEqual(json.loads(run("pair-fit", path.name)), EXAMPLE)
            self.assertEqual(path.read_bytes(), sample)
            result = json.loads(run("pair-demo"))
            self.assertEqual(
                result,
                {
                    "mode": "simulation",
                    "entry_ms": 2000,
                    "statuses": ["unavailable", "accepted", "empty"],
                    "routes": [None, "backup", None],
                    "local_records": 1,
                    "end": "withdrawn",
                    "sent": False,
                },
            )
            self.assertIs(result["sent"], False)
            path.write_bytes(csv([(15789, 27789)], [(15789, 22000)]))
            counts = run("pair-fit", path.name)
            self.assertNotIn(b"15789", counts)
            self.assertIs(json.loads(counts)["possible_95"], True)
            path.write_bytes(HEADER + b"DEAL,0,10000\nACCOUNT_PRIVATE,0,10000\n")
            run("pair-fit", path.name, hold=True)
            run("pair-fit", "missing-private.csv", hold=True)
            run("pair-fit", hold=True)
            run("pair-example", path.name, hold=True)
            self.assertEqual(
                {f.name: f.read_bytes() for f in folder.iterdir() if f != path},
                original,
            )
