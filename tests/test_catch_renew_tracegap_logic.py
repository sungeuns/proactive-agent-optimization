"""Check partial observations against complete histories, then exercise the local ledger."""

import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from itertools import product
from pathlib import Path

from tools import offerwatch_renew_resume_device as device
from tools import offerwatch_renew_tracegap as gaps
from tools import offerwatch_renew_tracegap_board as bridge

feed = bridge.feed
PRICES = (1, 2, gaps.MAX)
CAPS = (1, 2, gaps.MAX - 1, gaps.MAX)
PARTIAL = tuple(product((*PRICES, None), (0, 1, None)))
FINAL = tuple(product(PRICES, (0, 1)))
ROOT = Path(__file__).resolve().parents[1]


def completions(row):
    cost, stock = row
    return tuple(
        product(
            PRICES if cost is None else [cost],
            (0, 1) if stock is None else [stock],
        )
    )


def peak(rows):
    first = max((i + 1 for i, (_, ok) in enumerate(rows) if not ok), default=0)
    return max((amount for amount, _ in rows[first:]), default=0)


def pending(rows):
    # Latest uncertain availability outranks price. Nothing before a known stop is needed.
    last_stop = max((i for i, (_, ok) in enumerate(rows, 1) if ok == 0), default=0)
    after = list(enumerate(rows[last_stop:], last_stop + 1))
    stock = [i for i, (_, ok) in after if ok is None]
    prices = [i for i, (total, ok) in after if total is None and ok == 1]
    return list(reversed(stock)) + list(reversed(prices))


def current(rev, amount=100, available=1):
    return feed.u.render(
        ("demo", "04524", rev, {"A": [amount, 0, 0, 1, 1 - available]})
    )


class Decisions(unittest.TestCase):
    def test_all_completions_and_public_plan(self):
        # Every unknown price can be above or below each non-maximum cap.
        # Public relevance can change only at a known price or at a bound.
        count = filled = 0
        for middle in product(PARTIAL, repeat=3):
            prefix = [(2, 1), *middle]
            peaks = [peak(rows) for rows in product(*map(completions, prefix))]
            requests = pending(prefix)
            for end in FINAL:
                history = [*prefix, end]
                amount, available = end
                # Zero and one are indistinguishable at every valid cap.
                low, high = gaps.bounds(history)
                self.assertEqual((max(1, low), high), (max(1, min(peaks)), max(peaks)))
                unresolved = False
                for cap in CAPS:
                    outcomes = {
                        bool(available and amount <= cap < top) for top in peaks
                    }
                    status = (
                        "hold"
                        if len(outcomes) > 1
                        else "yes"
                        if True in outcomes
                        else "no"
                    )
                    unresolved |= status == "hold"
                    ask = requests[0] if status == "hold" else None
                    self.assertEqual(
                        gaps.audit({"A": history}, cap),
                        [{"sku": "A", "status": status, "ask": ask}],
                    )
                    count += 1
                    filled += len(peaks)
                self.assertEqual(gaps.public_gap(history), unresolved)
                expected = requests if unresolved else []
                for j in range(len(expected) + 1):
                    self.assertEqual(
                        gaps.plan({"A": history}, {"A": set(expected[:j])}),
                        [("A", expected[j])] if j < len(expected) else [],
                    )
        self.assertEqual(count, 41472)
        self.assertEqual(filled, 331776)

    def test_uncertain_final_row_requires_current_observation(self):
        for last in ((None, 1), (None, None), (1, None), (gaps.MAX, None)):
            history = [(1, 1), (gaps.MAX, 0), last]
            self.assertEqual(gaps.plan({"A": history}), [("A", 3)])
            self.assertEqual(gaps.plan({"A": history}, {"A": {3}}), [])
            self.assertEqual(gaps.decision(history, gaps.MAX), "hold")
        self.assertEqual(gaps.decision([(2, 1), (3, None)], 2), "no")
        self.assertEqual(gaps.decision([(2, 1), (None, 0)], 2), "no")
        self.assertFalse(gaps.public_gap([(2, 1), (None, 0)]))

    def test_recover_each_assignment_without_exposing_a_cap(self):
        for middle in product(PARTIAL, repeat=2):
            data = {"X": [(2, 1), *middle, (1, 1)]}
            for pair in product(*map(completions, middle)):
                source = {"X": [(2, 1), *pair, (1, 1)]}
                restored, rounds = gaps.recover(data, source)
                self.assertLessEqual(len(rounds), 2)
                self.assertFalse(gaps.plan(restored))
                for cap in CAPS:
                    self.assertEqual(gaps.audit(restored, cap), gaps.audit(source, cap))
                self.assertEqual(gaps.recover(restored, source), (restored, []))

    def test_cap_rejects_noninteger_and_out_of_bounds(self):
        for cap in (True, False, 3.5, "2", 0, -1, gaps.MAX + 1):
            with self.assertRaises(ValueError):
                gaps.decision([(3, 1), (2, 1)], cap)


class Journal(unittest.TestCase):
    def test_utf8_and_unsorted_revisions(self):
        raw = (
            "\ufeff" + gaps.HEADER + "\r\nB,r2,,0\r\nA,r2,1,\r\nB,r1,2,1\r\nA,r1,1,1"
        ).encode()
        parsed = gaps.parse(raw)
        self.assertEqual(parsed, {"A": [(1, 1), (1, None)], "B": [(2, 1), (None, 0)]})
        self.assertEqual(gaps.parse(gaps.render(parsed)), parsed)
        self.assertEqual(list(parsed), ["A", "B"])

    def test_bad_schema_numbers_revisions_and_catalog(self):
        def csv(rows):
            return (gaps.HEADER + "\n" + rows).encode()

        base = "A,r1,1,1\nA,r2,,\n"
        for raw in (
            b"",
            b"\xff",
            csv(base).replace(b"available", b"count"),
            csv("A,r1,1,1"),
            csv(base + "\n"),
            csv(base + "A,r2,2,1"),
            csv(base + base.lower()),
            csv(base + "B,r1,1,1"),
            csv(base.replace("A,", "-A,")),
            csv(base.replace("A,", "A" * 65 + ",")),
            csv(base.replace("r2", "r3")),
            csv(base.replace("r2", "r02")),
            csv(base.replace("r2", "r65")),
            csv(base.replace("r1", "r0")),
            csv(base.replace("1,1,1", "1,,1")),
            csv(base.replace("1,1,1", "1,1,")),
            csv(base.replace("1,1,1", "1,1,0")),
            csv(base.replace("r2,,", "r2,,2")),
            csv(base.replace("r2,,", "r2,,,1")),
            *(
                csv(base.replace("r2,,", f"r2,{n},"))
                for n in ("-1", "0", "01", "２", "1e2", "+2", " 2", "1000000000")
            ),
            csv("".join(base.replace("A,", f"K{i},") for i in range(65))),
        ):
            with self.subTest(raw=raw[:80]), self.assertRaises(ValueError):
                gaps.parse(raw)

    def test_recovery_rounds_and_absent_archive_records(self):
        data = {
            "B": [(2, 1), (None, 1), (1, 1), (1, None)],
            "A": [(2, 1), (None, 1), (1, None), (1, 1)],
        }
        source = {
            "A": [(2, 1), (3, 1), (None, None), (1, 1)],
            "B": [(2, 1), (3, 1), (1, 1), (1, 1)],
        }
        before = deepcopy((data, source))
        self.assertEqual(gaps.recover(data, source, 0), (data, []))
        restored, rounds = gaps.recover(data, source)
        self.assertEqual(rounds, [[("A", 3), ("B", 4)], [("A", 2), ("B", 2)]])
        self.assertEqual(restored["A"][2], (1, None))
        self.assertEqual(gaps.plan(restored), [("A", 3)])
        self.assertEqual(gaps.audit(restored, 2)[1]["status"], "yes")
        once, steps = gaps.recover(data, source, 1)
        self.assertEqual(steps, rounds[:1])
        self.assertEqual(once["A"], data["A"])
        self.assertEqual(once["B"][1], (None, 1))
        self.assertEqual((data, source), before)

    def test_latest_row_first_and_each_missing_revision_at_most_once(self):
        observed = {"A": [(1, 1)] + [(None, 1)] * 62 + [(None, None)]}
        source = {"A": [(1, 1)] * 64}
        restored, rounds = gaps.recover(observed, source)
        self.assertEqual(restored, source)
        self.assertEqual(rounds, [[("A", i)] for i in range(64, 1, -1)])
        partial, steps = gaps.recover(observed, source, 62)
        self.assertEqual(steps, rounds[:-1])
        self.assertEqual(gaps.plan(partial), [("A", 2)])
        self.assertEqual(gaps.audit(partial, 1)[0]["status"], "hold")
        self.assertEqual(gaps.audit(restored, 1)[0]["status"], "no")

    def test_complementary_cells_do_not_erase_known_values(self):
        self.assertEqual(gaps.merge((100, None), (None, 0)), (100, 0))
        self.assertEqual(gaps.merge((None, 1), (100, None)), (100, 1))
        self.assertEqual(gaps.merge((100, 0), (None, None)), (100, 0))
        with self.assertRaises(ValueError):
            gaps.merge((None, 0), (100, 1))

    def test_even_unrequested_conflicts_fail_before_recovery(self):
        data = {"A": [(1, 1), (2, 1), (None, 1), (2, 0)]}
        self.assertFalse(gaps.plan(data))
        for source in (
            {"Z": data["A"]},
            {"A": data["A"][:-1]},
            {"A": [*data["A"], (2, 1)]},
            {"A": [(1, 1), (3, 1), (2, 1), (2, 0)]},
            {"A": [(1, 1), (2, 1), (2, 0), (2, 0)]},
        ):
            with self.assertRaises(ValueError):
                gaps.recover(data, source, 0)
        for n in (True, 1.0, -1, 65):
            with self.assertRaises(ValueError):
                gaps.recover(data, data, n)


class Bridge(unittest.TestCase):
    def test_projection_for_all_enrollment_dates_and_caps(self):
        # Unknown availability breaks continuous evidence. Missing price alone does not.
        for middle in product(PARTIAL, repeat=2):
            for amount, available in FINAL:
                history = [(2, 1), *middle, (amount, available)]
                raw = bridge.project(
                    gaps.render({"A": history}), current(4, amount, available), 20, 90
                )
                board = feed.decode(raw)
                for joined, cap in product(range(1, 5), CAPS):
                    for mode in feed.MODES:
                        expected = None
                        if available and amount <= cap:
                            for i, (value, stock) in enumerate(
                                history[joined - 1 : -1], joined
                            ):
                                if stock != 1 and mode == "continuous":
                                    expected = None
                                if stock == 1 and value is not None and value > cap:
                                    expected = i
                        self.assertEqual(
                            feed.witness(board, "A", joined, cap, mode), expected
                        )
                        if mode == "continuous" and joined == 1:
                            self.assertEqual(
                                expected is not None,
                                gaps.decision(history, cap) == "yes",
                            )

    def test_price_includes_shipping_and_fees_and_held_stock(self):
        rows = {
            "A": [(120, 1), (150, 1), (110, 1)],
            "B": [(120, 1), (130, 1), (110, 0)],
        }
        journal = gaps.render(rows)
        catalog = feed.u.render(
            ("demo", "04524", 3, {"A": [90, 15, 5, 2, 1], "B": [90, 15, 5, 2, 2]})
        )
        board = feed.decode(bridge.project(journal, catalog, 1, 30))
        self.assertEqual(board["highs"], {"A": [[2, 150]], "B": [[2, 130]]})
        self.assertEqual(board["breaks"], {"B": 3})
        self.assertEqual(feed.witness(board, "A", 1, 120, "continuous"), 2)
        self.assertIsNone(feed.witness(board, "B", 1, 120, "continuous"))
        for bad in (
            catalog.replace(b"90,15,5", b"90,15,0", 1),
            catalog.replace(b"2,1\n", b"2,2\n", 1),
            catalog.replace(b"2,2\n", b"2,3\n", 1),
            catalog.replace(b",B,", b",C,"),
            catalog.replace(b"r3", b"r2"),
            current(3, 110),
        ):
            with self.assertRaises(ValueError):
                bridge.project(journal, bad, 1, 30)

    def test_no_ambiguous_or_expired_publication(self):
        for amount, stock in ((None, 1), (100, None), (None, None)):
            journal = gaps.render({"A": [(100, 1), (amount, stock)]})
            with self.assertRaises(ValueError):
                bridge.project(journal, current(2), 1, 3)
        journal = gaps.render({"A": [(100, 1), (100, 1)]})
        for issued, until in ((False, 9), (0, 9), (1, True), (1, 1), (9, 1)):
            with self.assertRaises(ValueError):
                bridge.project(journal, current(2), issued, until)

    def test_ledger_rejects_same_revision_repair_and_accepts_next(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Path(folder) / "ledger"

            def apply(op, packet, now, **kwargs):
                return device.apply(
                    store,
                    op,
                    packet=packet,
                    head=feed.marker(packet),
                    now=now,
                    **kwargs,
                )

            start = feed.publish(None, current(1), 1, 90)
            prefs = [{"sku": "A", "mode": "continuous", "cap": 100}]
            apply("join", start, 1, prefs=prefs, consent=True)
            initial = {"A": [(100, 1), (None, 1), (100, 1)]}
            full = {"A": [(100, 1), (110, 1), (100, 1)]}
            partial = bridge.project(gaps.render(initial), current(3), 30, 90)
            missed = {"items": []}
            self.assertEqual(apply("check", partial, 30), missed)
            restored, _ = gaps.recover(initial, full)
            repaired = bridge.project(gaps.render(restored), current(3), 30, 90)
            self.assertNotEqual(partial, repaired)
            with self.assertRaises(ValueError):
                apply("check", repaired, 31)
            with self.assertRaises(ValueError):
                apply("accept", repaired, 31, sku="A", quote=current(3))
            self.assertEqual(apply("check", partial, 31), missed)
            restored["A"].append((100, 1))
            later = bridge.project(gaps.render(restored), current(4), 40, 90)
            expected = {"sku": "A", "revision": 4, "total": 100, "witness": 2}
            self.assertEqual(apply("check", later, 40), {"items": [expected]})
            with self.assertRaises(ValueError):
                apply("check", partial, 41)
            with self.assertRaises(ValueError):
                apply("check", later, 90)
            self.assertIsNone(
                apply("accept", later, 42, sku="A", quote=current(4, 101))["accepted"]
            )
            self.assertEqual(
                apply("accept", later, 43, sku="A", quote=current(4)),
                {"accepted": expected},
            )
            self.assertEqual(apply("check", later, 44), missed)


class CommandLine(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.csv = self.root / "input.csv"
        self.archive = self.root / "archive.csv"
        self.csv.write_bytes(gaps.render({"A": [(101, 1), (None, 1), (100, 1)]}))
        self.archive.write_bytes(gaps.render({"A": [(101, 1), (202, 1), (100, 1)]}))

    def cli(self, *args, board=False, success=True):
        name = bridge.__name__ if board else gaps.__name__
        proc = subprocess.run(
            [sys.executable, "-B", "-S", "-m", name, *args],
            cwd=ROOT,
            capture_output=True,
            timeout=15,
            check=False,
        )
        if success:
            self.assertEqual(proc.returncode, 0, proc.stderr)
        else:
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertFalse(proc.stdout)
        return proc.stdout

    def test_public_plan_has_no_local_cap_or_new_prices(self):
        public = json.loads(self.cli("plan", self.csv))
        self.assertEqual(
            public, {"source": gaps.tag(self.csv.read_bytes()), "rows": [["A", 2]]}
        )
        self.assertEqual(
            json.loads(self.cli("check", self.csv, "--cap", "101")),
            [{"sku": "A", "status": "hold", "ask": 2}],
        )
        self.assertEqual(
            json.loads(self.cli("check", self.csv, "--cap", "100")),
            [{"sku": "A", "status": "yes", "ask": None}],
        )
        self.cli("plan", self.csv, "--cap", "101", success=False)
        self.assertEqual(
            self.cli("recover", self.csv, self.archive), self.archive.read_bytes()
        )
        report = json.loads(self.cli("recover", self.csv, self.archive, "--report"))
        self.assertEqual(
            report,
            {
                "source": public["source"],
                "archive": gaps.tag(self.archive.read_bytes()),
                "result": gaps.tag(self.archive.read_bytes()),
                "rounds": [[["A", 2]]],
                "unresolved": [],
            },
        )

    def test_board_and_conflicting_input(self):
        snapshot = self.root / "snapshot.csv"
        snapshot.write_bytes(current(3))
        args = [self.archive, snapshot, "--issued-ms", "10", "--until-ms", "100"]
        packet = self.cli(*args, board=True)
        self.assertEqual(feed.decode(packet)["highs"], {"A": [[2, 202]]})
        snapshot.write_bytes(current(3, 99))
        self.cli(*args, board=True, success=False)
        self.archive.write_bytes(self.archive.read_bytes().replace(b"101,", b"102,"))
        self.cli("recover", self.csv, self.archive, success=False)


if __name__ == "__main__":
    unittest.main()
