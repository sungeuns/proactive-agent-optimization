"""Fault injections and independent checks for public/agent state reconciliation."""

import itertools
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import lantern_catchup as mirror
from tools import lantern_catchup_local as local


def pkt(cuts):
    return mirror.publish("demo", len(cuts) - 1, 100, cuts, approved=True)


def parse(raw):
    return mirror.parse(raw, shop="demo", now=105, age=5)


A = [1, "A", 10]
B = [2, "B", 20]
X = [1, "A", 11]


class Changes(unittest.TestCase):
    def test_exhaustive_start_states(self):
        states = [[], [A], [B], [X], [X, B], [A, B]]
        for cuts in itertools.product(states, repeat=4):
            message = parse(pkt(list(cuts)))
            for i in range(3):
                self.assertEqual(
                    mirror.restore(cuts[i], i, message), ("changes", sorted(cuts[-1]))
                )
        self.assertEqual(parse(pkt([[A], [X], [A]]))["changes"], [A])

    def test_identity_time_and_contract(self):
        raw = pkt([[A], [X]])
        for k, v in [
            ("end", True),
            ("currency", "USD"),
            ("stamp", 106),
            ("stamp", 99),
            ("base", 1),
            ("base", -1),
            ("total", True),
            ("shop", "Demo"),
            ("changes", [A, A]),
            ("changes", [[1, "A", True]]),
            ("changes", [[2, "A", None]]),
            ("changes", [[1, "a b", 2]]),
        ]:
            with self.assertRaises(ValueError):
                parse(mirror.encode(mirror.decode(raw) | {k: v}))
        for bad in (b"[]", b"[" * 1800, raw + b" ", b'{"shop":"demo",' + raw[1:]):
            with self.assertRaises(ValueError):
                parse(bad)
        with self.assertRaises(ValueError):
            mirror.publish("demo", 1, 1, [[A], [X]])
        for bad in ([], [[A]], [[A]] * 34):
            with self.assertRaises(ValueError):
                pkt(bad)

    def test_repair_gap_and_silent_loss(self):
        doc = mirror.publish("demo", 4, 100, [[A], [X]], approved=True)
        self.assertEqual(mirror.restore([A], 1, parse(doc)), ("gap", None))
        self.assertEqual(
            mirror.restore([A], 3, parse(doc) | {"changes": []}), ("mismatch", None)
        )
        self.assertEqual(
            mirror.restore(
                [A], 3, parse(doc) | {"changes": [], "hash": mirror.digest([A])}
            ),
            ("changes", [A]),
        )
        self.assertEqual(mirror.restore([A], 4, parse(doc)), ("gap", None))


class Restart(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.db = Path(t.name) / "state"
        self.accept(0, [A], None)

    def accept(self, n, rows, previous, watches=None):
        return mirror.accept(
            self.db,
            shop="demo",
            seq=n,
            rows=rows,
            previous=previous,
            watches={1: "A", 2: "B"} if watches is None else watches,
        )

    def read(self):
        return mirror.snapshot(self.db, "demo")

    def test_atomic_and_stale_writers(self):
        with (
            patch.object(mirror, "commit", side_effect=RuntimeError()),
            self.assertRaises(RuntimeError),
        ):
            self.accept(1, [X], 0)
        self.assertEqual(self.read(), (0, [A], []))
        self.assertEqual(self.accept(1, [X], 0), [X])
        with self.assertRaises(ValueError):
            self.accept(2, [A], 0)
        self.assertEqual(self.read(), (1, [X], [X]))
        self.assertEqual(self.accept(2, [X, B], 1), [X, B])
        with self.assertRaises(ValueError):
            mirror.acknowledge(self.db, "demo", 1, [X])
        mirror.acknowledge(self.db, "demo", 2, [X])
        self.assertEqual(self.read(), (2, [X, B], [B]))
        self.assertEqual(self.accept(3, [X, B], 2, {}), [])

    def test_remove_and_change_again(self):
        self.accept(1, [X, B], 0)
        self.assertEqual(self.accept(2, [A], 1), [A])
        with self.assertRaises(ValueError):
            mirror.acknowledge(self.db, "demo", 2, [X])
        self.assertEqual(self.read()[2], [A])
        self.assertEqual(self.accept(3, [], 2), [])

    def test_export_and_no_unneeded_full(self):
        root = Path(__file__).resolve().parents[1] / "examples/lantern"
        data = local.package(
            [
                (root / f"catchup-{name}.csv").read_bytes()
                for name in ("baseline", "open", "middle", "current")
            ],
            "demo",
            3,
            100,
            approved=True,
        )
        self.assertEqual(
            parse(data["recent.json"])["changes"],
            [
                [21, "TEA", 97500],
                [22, None, None],
                [23, "CUP", 5000],
                [24, "BOOK", 9300],
            ],
        )
        out = local.refresh(
            self.db,
            shop="demo",
            watches={1: "A"},
            now=105,
            age=5,
            notice=pkt([[A], [X]]),
            current=self.fail,
        )
        self.assertEqual(out, {"end": 1, "route": "changes", "check": [X]})
        self.assertEqual(mirror.pick(self.read()[2], {}), [])

    def test_broken_packet_cannot_commit_stale_replacement(self):
        def attempt(seq, stamp):
            return local.refresh(
                self.db,
                shop="demo",
                watches={1: "A"},
                now=105,
                age=5,
                notice=b"bad",
                current=lambda: mirror.encode(
                    {
                        "end": seq,
                        "stamp": stamp,
                        "shop": "demo",
                        "currency": "KRW",
                        "rows": [X],
                    }
                ),
            )

        for n, s in [(0, 101), (1, 99), (1, 110)]:
            with self.assertRaises(ValueError):
                attempt(n, s)
            self.assertEqual(self.read(), (0, [A], []))
        self.assertEqual(attempt(2, 103), {"end": 2, "route": "invalid", "check": [X]})

    def test_unavailable_notice(self):
        self.assertEqual(local.recent(self.db.parent), b"")
        path = self.db.parent / "recent.json"
        for raw in (b"", b" " * 2_000_001):
            path.write_bytes(raw)
            self.assertEqual(local.recent(self.db.parent), b"")
        path.write_bytes(pkt([[A], [X]]))
        self.assertEqual(local.recent(self.db.parent), path.read_bytes())


class Replay(unittest.TestCase):
    def test_physical_output_and_reduced_payloads(self):
        from optional import lantern_catchup_cost as cost
        from optional import lantern_catchup_trial as trial

        doc = trial.load()
        scores = trial.verify(doc)
        self.assertEqual(
            [scores[k]["shown"] for k in trial.MODES], [22, 22, 3, 8, 20, 22]
        )
        actual, clean = cost.totals(doc)
        for k, v in scores.items():
            self.assertEqual(
                [v["boards"], v["list_body"]], [actual[k]["calls"], actual[k]["raw"]]
            )
            self.assertEqual(v["wrong"], 0)
        self.assertEqual(actual["compact"], clean["full"])
        for n in clean:
            if n != "full":
                self.assertEqual(
                    clean[n]["calls"], 26 + 2 * sum(v > n for v in trial.GAPS)
                )

    def test_reject_changed_events(self):
        from optional import lantern_catchup_trial as trial

        doc = trial.load()
        case = doc["cases"][0]
        stages = case["stages"]
        for part, k, v in [
            (stages[21]["commits"][0], 0, 92),
            (stages[22]["commits"][0], 3, []),
            (stages[18]["receipts"]["resume"], 2, "changes"),
            (stages[4]["catalog"][1]["editions"][0]["rows"][0], 2, 1),
            (case["reads"][5]["users"][0]["cart"][1], "total", 1),
        ]:
            old = part[k]
            part[k] = v
            with self.assertRaises(ValueError):
                trial.verify(doc)
            part[k] = old

    def test_ack_command(self):
        import contextlib
        import io
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "db"
            for i, rows in enumerate([[A], [X]]):
                mirror.accept(
                    path,
                    shop="demo",
                    seq=i,
                    rows=rows,
                    previous=0 if i else None,
                    watches={1: "A"},
                )
            args = [
                "local",
                "ack",
                "--shop",
                "demo",
                "--end",
                "1",
                "--db",
                str(path),
                "--id",
                "1",
                "--sku",
                "A",
                "--krw",
                "11",
            ]
            with (
                patch("sys.argv", args),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                local.main()
                self.assertEqual(mirror.snapshot(path, "demo"), (1, [X], []))
                with self.assertRaises(SystemExit):
                    local.main()


class SecondSource(unittest.TestCase):
    def test_guard_compares_both_fields(self):
        from optional import lantern_catchup_guard as guard
        from optional import lantern_catchup_trial as trial

        full = trial.load()["cases"][0]["stages"][-1]["catalog"][1]
        original = full["editions"][-1]["rows"]
        bad = original[1:]
        raw = pkt([[], bad])
        fixed = guard.reconcile(raw, full)
        self.assertEqual(parse(fixed)["total"], len(original))
        self.assertEqual(parse(fixed)["hash"], mirror.digest(original))
        self.assertEqual(parse(fixed)["changes"], bad)
        self.assertEqual(mirror.restore([], 0, parse(fixed)), ("mismatch", None))
        full["one"]["total"] -= 1
        with self.assertRaises(ValueError):
            guard.reconcile(raw, full)

    def test_second_export_path(self):
        root = Path(__file__).resolve().parents[1] / "examples/lantern"
        cuts = [
            (root / f"catchup-{n}.csv").read_bytes()
            for n in ("baseline", "open", "middle", "current")
        ]
        lines = cuts[-1].splitlines()
        other = b"\n".join([lines[0], *lines[:0:-1]])
        args = (cuts, "demo", 3, 100)
        self.assertEqual(
            local.package(*args, approved=True, ledger=other),
            local.package(*args, approved=True),
        )
        for wrong in (cuts[1], other.replace(b"9300", b"9301"), b""):
            with self.assertRaises(ValueError):
                local.package(*args, approved=True, ledger=wrong)

    def test_correlated_omissions_and_periodic_repairs(self):
        from optional import lantern_catchup_audit as audit

        doc = audit.trial.load()
        rows = audit.sweep(doc)
        self.assertEqual(
            (rows["tested"], rows["separate"], rows["correlated"], rows["price_only"]),
            (22, 22, 0, 22),
        )
        for period in (2, 4, 8):
            self.assertEqual(
                sum(rows[f"cycle_{period}_{p}"] for p in range(period)), 22
            )
        for phase in (0, 1):
            self.assertEqual(audit.replay(doc, every=2, phase=phase)["candidates"], 21)
        self.assertEqual(audit.replay(doc, audit=True)["candidates"], 22)
        self.assertEqual(
            audit.replay(doc, audit=True, correlated=True), audit.replay(doc)
        )

    def test_timed_replication(self):
        from optional import lantern_catchup_follow as follow

        doc = follow.load()
        first = follow.trial.load()
        scores, actual = follow.compare(first, doc)
        self.assertEqual(
            [scores[k]["shown"] for k in follow.trial.MODES], [22, 22, 3, 8, 22, 22]
        )
        self.assertEqual(actual["resume"]["calls"], 54)
        for sku in ("LOC25", "LOC26"):
            trace = scores["resume"]["traces"][sku]
            self.assertEqual(trace["total"], 100000)
            self.assertGreaterEqual(trace["visible"], 500)
            self.assertLess(trace["cleared"], 7000)
        doc["cases"][0]["stages"][-1]["receipts"]["resume"][2] = "changes"
        with self.assertRaises(ValueError):
            follow.results(doc)
