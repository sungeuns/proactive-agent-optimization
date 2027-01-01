"""One paid read, recoverable ordered streams and local-only eligibility."""

import itertools
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tools import offerwatch_catch_ring as r
from tools import offerwatch_catch_ring_gate as gate

WATCH = {"sku": "BOOK", "series": "Store", "cap": 100, "stop": 30000}


def stream(prices, pen=12):
    rows = [
        [100 + 10 * i, {"PEN": pen, **({"BOOK": v} if v is not None else {})}]
        for i, v in enumerate(prices)
    ]
    return [
        r.pages.publish("Store", rows[max(i - 1, 0) : i + 1]).decode()
        for i in range(len(rows))
    ]


def journal(lines):
    return "\n".join(lines) + "\n"


class Ring(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name).resolve() / "watch.db"
        self.lines = stream([120, 110, 99, 97, 120, 100])
        self.assertEqual(self.send(0), r.view("waiting"))

    def send(self, i, latest=None, now=None):
        t = latest or 100 + 10 * i
        return r.handle(
            self.db, ["hint", now or t, t, self.lines[i]], WATCH if i == 0 else None
        )

    def op(self, verb, latest, now=None):
        return r.handle(self.db, [verb, now or latest, latest])

    def fresh(self, n, values=None):
        t = 90 + 10 * n
        return r.handle(self.db, ["check", t, t, journal((values or self.lines)[:n])])

    def test_anti_rollback_and_gap(self):
        self.assertEqual(self.send(2), r.view("gap"))
        self.assertEqual(self.op("claim", 120), r.view("gap"))
        with self.assertRaises(ValueError):
            self.send(1, 110, 120)
        self.assertEqual(self.send(1, 120), r.view("gap"))
        self.assertEqual(self.send(2), r.view("ready"))
        self.assertEqual(self.send(2), r.view("ready"))
        self.assertEqual(self.op("status", 120), r.view("ready"))
        self.assertEqual(self.op("claim", 120), r.view("fetch"))
        self.assertEqual(self.op("claim", 120), r.view("spent"))
        self.assertEqual(
            self.fresh(4), r.view("review", observed=130, over_at=110, total=97)
        )
        self.assertEqual(self.fresh(4), r.view("spent"))

    def test_spent_after_advance_or_reversal(self):
        self.send(1)
        self.send(2)
        self.assertEqual(self.op("claim", 120), r.view("fetch"))
        self.assertEqual(self.send(3), r.view("spent"))
        self.assertEqual(self.fresh(6), r.view("empty"))
        self.assertEqual(self.op("claim", 150), r.view("spent"))

    def test_mismatch_and_history_tampering(self):
        self.send(1)
        self.send(2)
        with self.assertRaises(ValueError):
            self.fresh(3)
        self.op("claim", 120)
        frozen = self.db.read_bytes()
        for lines in (
            self.lines[:2],
            stream([120, 110, 99, 97], 13),
            stream([120, 110, 98, 97]),
            self.lines[:1] + self.lines[2:],
        ):
            with self.assertRaises(ValueError):
                self.fresh(4, lines)
            self.assertEqual(self.db.read_bytes(), frozen)
        self.assertEqual(self.op("claim", 130), r.view("spent"))
        self.assertEqual(self.fresh(4)["total"], 97)

    def test_conflict_and_privacy(self):
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
        self.send(1)
        bad = stream([120, 112])[1]
        self.assertEqual(r.handle(self.db, ["hint", 110, 110, bad]), r.view("conflict"))
        self.assertEqual(self.send(2), r.view("conflict"))
        self.assertNotIn(b"BOOK", self.db.read_bytes())
        with self.assertRaises(FileExistsError):
            self.send(0)
        self.db.chmod(0o644)
        with self.assertRaises(ValueError):
            self.send(2)

    def test_expiry_and_stale_while_waiting(self):
        self.send(1)
        self.send(2)
        self.assertEqual(self.op("status", 120, 10910), r.view("ready"))
        self.assertEqual(self.op("claim", 120, 10911), r.view("waiting"))
        self.assertEqual(self.op("status", 120, 30000), r.view("expired"))
        self.assertEqual(self.op("claim", 120, 30000), r.view("expired"))

    def test_revocation_in_flight(self):
        self.send(1)
        self.send(2)
        self.op("claim", 120)
        self.assertEqual(r.handle(self.db, ["withdraw"]), r.view("withdrawn"))
        self.assertEqual(self.fresh(4), r.view("withdrawn"))
        self.assertNotIn(b"BOOK", self.db.read_bytes())

    def test_only_a_current_local_offer_can_request_a_recheck(self):
        self.assertEqual(gate.offer(self.db, 100, 100)["tools"], [])
        self.send(1)
        self.send(2)
        offer = gate.offer(self.db, 120, 120)
        self.assertEqual(
            set(offer),
            {"tools", "message", "status", "sent", "scheduled", "may_display"},
        )
        self.assertNotIn(b"BOOK", r.encode(offer))
        self.assertNotIn(b"Store", r.encode(offer))
        self.assertEqual(
            [x["function"]["name"] for x in offer["tools"]],
            ["verify_watch", "stay_idle"],
        )
        raw = {"name": "verify_watch", "arguments": {}}
        for case in (
            raw | {"arguments": {"path": "config"}},
            raw | {"name": "claim"},
            raw | {"user": True},
            [raw, raw],
            raw | {"arguments": "{}"},
        ):
            with self.assertRaises(ValueError):
                gate.decide(self.db, 120, 120, 120, case)
        self.assertEqual(
            gate.decide(self.db, 120, 120, 120, raw | {"name": "stay_idle"}),
            r.view("idle"),
        )
        self.send(3)
        with self.assertRaises(ValueError):
            gate.decide(self.db, 120, 130, 130, raw)
        self.assertEqual(gate.decide(self.db, 130, 130, 130, raw), r.view("fetch"))
        self.assertEqual(gate.offer(self.db, 130, 130)["tools"], [])
        self.assertEqual(gate.decide(self.db, 130, 130, 130, raw), r.view("spent"))

    def test_withdrawal_supersedes_even_a_valid_proposal(self):
        self.send(1)
        self.send(2)
        self.assertTrue(gate.offer(self.db, 120, 120)["tools"])
        r.handle(self.db, ["withdraw"])
        self.assertEqual(
            gate.decide(
                self.db, 120, 120, 120, {"name": "verify_watch", "arguments": {}}
            ),
            r.view("withdrawn"),
        )
        self.assertEqual(gate.offer(self.db, 120, 120)["tools"], [])

    def test_concurrent_claims_and_reviews(self):
        self.send(1)
        self.send(2)
        with ThreadPoolExecutor(max_workers=6) as pool:
            replies = list(
                pool.map(lambda _: self.op("claim", 120)["status"], range(10))
            )
            self.assertEqual(sorted(replies), ["fetch"] + ["spent"] * 9)
            checked = list(pool.map(lambda _: self.fresh(3)["status"], range(10)))
            self.assertEqual(sorted(checked), ["review"] + ["spent"] * 9)

    def test_bad_frames(self):
        for bad in [
            self.lines[1] + "\n",
            self.lines[1].replace("Store", "Other"),
            self.lines[1].replace("110", "120"),
            self.lines[1].replace("110]", '110],["PEN",12]'),
            self.lines[1].replace("110]", '110],["X",null]'),
            "{}",
            "\n",
            {},
            None,
        ]:
            with self.assertRaises(ValueError):
                r.handle(self.db, ["hint", 110, 110, bad])
        for event in [
            ["hint", 110, 110],
            ["claim", 111, 112],
            ["status", True, 1],
            ["take", 110, 110],
            ["withdraw", 110],
        ]:
            with self.assertRaises(ValueError):
                r.handle(self.db, event)
        self.assertEqual(self.send(1), r.view("waiting"))

    def test_all_first_receipts(self):
        for values in itertools.product((None, 99, 100, 110), repeat=4):
            state = None
            valid = None
            lines = stream(values)
            for i, row in enumerate(lines):
                t = 100 + 10 * i
                state, out = r.step(state, WATCH, ["hint", t, t, row])
                r.pack(state)
                if values[i] is None or values[i] > 100:
                    valid = None
                elif i and values[i - 1] and values[i - 1] > 100:
                    valid = t - 10
                self.assertEqual(out, r.view("ready" if valid else "waiting"), values)
                if valid is not None:
                    claim, ev = r.step(state, WATCH, ["claim", t, t])
                    self.assertEqual(ev, r.view("fetch"))
                    spent, checked = r.step(
                        claim, WATCH, ["check", t, t, journal(lines[: i + 1])]
                    )
                    self.assertEqual(
                        checked,
                        r.view("review", total=values[i], observed=t, over_at=valid),
                    )
                    self.assertEqual(spent, {"closed": "spent"})

    def test_full_length_and_bounds(self):
        state = None
        lines = stream([99] * 166 + [101, 100, 99])
        for i, row in enumerate(lines[:168]):
            t = 100 + 10 * i
            state, out = r.step(state, WATCH, ["hint", t, t, row])
        self.assertEqual(out, r.view("ready"))
        with self.assertRaises(ValueError):
            r.step(state, WATCH, ["hint", 1780, 1780, lines[-1]])
        state, _ = r.step(state, WATCH, ["claim", 1770, 1770])
        self.assertEqual(
            r.step(state, WATCH, ["check", 1770, 1770, journal(lines[:168])])[1][
                "total"
            ],
            100,
        )
