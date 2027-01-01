"""Independently reject altered schedules, side effects and screen claims."""

import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import lantern_knock_kit as kit
from optional import lantern_knock_trial as trial
from tools import lantern_knock as clock
from tools.lantern_knock_store import Watch


class Receipts(unittest.TestCase):
    def test_reopen_between_observed_signals_and_checks(self):
        # Feed the persisted watch only the enrolled hint and observed inputs.
        # Each event runs on a newly opened SQLite connection.
        key = "refresh"
        binding = ("store", "watch", "LEAD-B")
        count = 0
        for again in (False, True):
            doc = trial.load(again)
            trial.verify(doc)
            for c in doc["cases"]:
                rows = [
                    (b, x)
                    for b in c["reads"]
                    for x in b["users"]
                    if x["db"]["key"] == key
                ]
                events = [
                    (seen, "signal", payload)
                    for _, seen, topic, payload in c["arrivals"]
                    if key in trial.recipients(again, c["case"], topic)
                ]
                if "revoked" in c:
                    events.append((c["revoked"], "revoke", None))
                for b, x in rows[1:]:
                    events.append((b["page"][0], "check", (b["target"], x)))
                with TemporaryDirectory() as tmp:
                    db = Path(tmp) / "one.sqlite"
                    with closing(sqlite3.connect(db)) as conn:
                        Watch.enroll(
                            conn, *binding, c["epoch"], rows[0][1]["hint"], allowed=True
                        )
                    for now, kind, payload in sorted(events, key=lambda x: x[0]):
                        with closing(sqlite3.connect(db)) as conn:
                            watch = Watch(conn, *binding)
                            if kind == "signal":
                                watch.signal(
                                    binding[0],
                                    "start",
                                    payload,
                                    now,
                                    allowed="revoked" not in c,
                                )
                            elif kind == "revoke":
                                watch.revoke()
                            else:
                                due, row = payload
                                self.assertEqual(watch.state()["due"], due)
                                ticket = watch.claim(now, allowed=True)
                                self.assertIsNotNone(ticket)
                                self.assertTrue(
                                    watch.finish(
                                        ticket,
                                        row["db"]["finish"],
                                        row["hint"],
                                        candidate=row["db"]["notified"],
                                        allowed=True,
                                    )
                                )
                    with closing(sqlite3.connect(db)) as conn:
                        state = Watch(conn, *binding).state()
                        self.assertEqual(state["used"], len(rows) - 1)
                        self.assertEqual(
                            state["cart"], int(rows[-1][1]["db"]["notified"])
                        )
                        self.assertIsNone(state["due"])
                    count += 1
        self.assertEqual(count, 28)

    def test_main_and_outage(self):
        for again, expected in enumerate(
            ([[5, 7, 5, 9, 9, 9], [1, 2, 0, 2, 3, 3]], [[2, 7, 6, 4, 5, 4]])
        ):
            rows = trial.verify(trial.load(again))
            for table, ref in zip(
                trial.groups(rows), [*expected, [0] * 6], strict=True
            ):
                self.assertEqual([v["shown"] for v in table.values()], ref)
            for group in rows.values():
                for row in group.values():
                    self.assertIn(row["db"], [0, 1])
                    self.assertLessEqual(len(row["checks"]), 3)
                    if row["ok"]:
                        self.assertGreaterEqual(row["visible"], 500)

    def test_tampering(self):
        for mutate in (
            lambda c: c["arrivals"].pop(),
            lambda c: c["arrivals"][0][3].update(price=1000),
            lambda c: c["edits"][0][1][1].update(updates=0),
            lambda c: c["reads"][1].update(target=2),
            lambda c: c["start"][1].update(signals=[]),
            lambda c: c["reads"][0]["users"][0]["db"].update(notified=True),
            lambda c: c["reads"][0]["users"][0].update(hint=0),
            lambda c: c["boundary"][1].update(total=0),
            lambda c: c["reads"][0]["users"][0]["db"]["requests"][0].__setitem__(
                1, "0" * 64
            ),
        ):
            data = trial.load()
            mutate(data["cases"][0])
            with self.assertRaises(ValueError):
                trial.verify(data)

    def test_display_must_match_and_clear(self):
        for field in ("cart", "screen"):
            data = trial.load(True)
            c = data["cases"][0]
            r = next(row for x in c["reads"] for row in x["users"] if "screen" in row)
            if field == "cart":
                r["cart"][1]["total"] += 1
            else:
                r["screen"][1][-1][1] = "wrong"
            with self.assertRaises(ValueError):
                trial.verify(data)

    def test_rebuild_kit(self):
        first = kit.build()
        self.assertEqual(first, kit.build())
        self.assertEqual(first[:2], (kit.DATA.read_bytes(), kit.PAIR.read_bytes()))
        self.assertIn(b"connect-src 'none'", first[2])
        self.assertNotIn(b'src="lantern', first[2])

    def test_guard(self):
        def wake(
            key="edit",
            used=0,
            last=0,
            seq=1,
            at=2000,
            allowed=True,
            sku="B",
            topic="edit",
        ):
            return clock.interrupt(
                key,
                "B",
                0,
                10500,
                used,
                last,
                at,
                topic,
                {"seq": seq, "sku": sku},
                allowed=allowed,
            )

        self.assertEqual(wake(), (2000, 1))
        self.assertEqual(wake(used=1), (10500, 1))
        self.assertEqual(wake(used=2), (None, 0))
        self.assertEqual(wake(last=2), (10500, 2))
        self.assertEqual(wake(key="probe"), (10500, 0))
        self.assertEqual(wake(at=14000), (None, 0))
        self.assertEqual(wake(sku="A"), (10500, 0))
        self.assertEqual(wake(topic="start"), (10500, 0))
        self.assertEqual(wake(allowed=1), (None, 0))
        for n in [True, 1.2, "1", -1, 0, 2**53]:
            with self.assertRaises(ValueError):
                wake(seq=n)
        self.assertIsNone(clock.timer("probe", 0, 12, 2000, 0, allowed=False))
        self.assertEqual(clock.timer("probe", 0, 12, 2000, 0, allowed=True), 2500)
        self.assertIsNone(clock.timer("start", 0, 12, None, 2, allowed=True))
        self.assertEqual(clock.timer("both", 0, 12, None, 0, allowed=True), 10500)
