import json
import unittest
from itertools import product

from optional import catch_renew_firstlook as core
from optional import catch_renew_firstlook_chain as chain
from tools import offerwatch_renew_firstlook as pilot
from tools import offerwatch_renew_firstlook_next as alarm


class FirstLook(unittest.TestCase):
    def test_exhaustive(self):
        for length, check, signal, lag, reserve in product(
            range(1, 6),
            [None, 0, 1, 2, 4, 5],
            [None, 0, 1, 2, 4, 5],
            range(3),
            range(4),
        ):
            data = core.csv(
                [
                    [
                        length,
                        "-" if check is None else check,
                        "-" if signal is None else signal,
                    ]
                ]
            )
            counts = pilot.score(data, lag, reserve)
            a, s = [
                t is not None and t + lag < length and length - (t + lag) >= reserve
                for t in (check, signal)
            ]
            self.assertEqual(
                [counts[k] for k in ("rows", "check", "signal", "combined")],
                [1, int(a), int(s), int(a or s)],
            )
            self.assertEqual(sum(counts[k] for k in pilot.KEYS[4:]), 1)
            if a and s:
                self.assertEqual(counts["faster"], int(signal < check))
                self.assertEqual(counts["same"], int(signal == check))
                self.assertEqual(counts["slower"], int(signal > check))
            self.assertEqual(counts["rescued"], int(s and not a))
            self.assertEqual(counts["lost"], int(a and not s))

    def test_rows(self):
        header = pilot.HEADER.encode() + b"\r\n"
        edge = b"31536000000,0,-"
        self.assertEqual(pilot.score(header + edge, 0, 31536000000)["check"], 1)
        self.assertEqual(
            pilot.score(header + (edge + b"\r\n") * 10000, 0, 0)["rows"], 10000
        )
        for bad in [
            b"",
            b"1,1,1\n\n",
            b"1,1,00",
            b"1,1,1\r",
            b"1,1,\xff",
            b" 1,1,1",
            b"0,-,-",
            b'1,",",1',
            b"1,-1,1",
            b"1,1,31536000001",
            (edge + b"\n") * 10001,
        ]:
            with self.assertRaises(ValueError):
                pilot.score(header + bad, 0, 0)
        for val in [1.1, True, "01", "１", "0\n", None, -1, "31536000001"]:
            with self.assertRaises(ValueError):
                pilot.score(header + edge, val, 0)

    def test_phase(self):
        for duration, period, lag, reserve in product(
            range(1, 10), range(1, 11), range(4), range(3)
        ):
            self.assertEqual(
                core.uniform_ms(duration, period, lag, reserve),
                sum(
                    t + lag < duration and t + lag + reserve <= duration
                    for t in range(period)
                ),
            )

    def test_pacific(self):
        self.assertEqual(core.thu(core.millis("2026-10-29T15:00:00Z")), 0)
        self.assertEqual(core.thu(core.millis("2026-11-05T15:00:00Z")), core.HOUR)
        self.assertEqual(
            core.thu(core.millis("2026-12-21T16:01:00Z")), 3 * core.DAY - core.LAG
        )

    def test_scheduled_but_unnamed(self):
        s = core.FIRST
        item = core.Sell("one", "Title", s, s + core.DAY, True)
        unknown = item._replace(name="Mystery Game 1")
        v = core.summarize(
            [(s - 2, [], [unknown]), (s + 1, [item], []), (s + 4, [item], [])]
        )
        self.assertEqual(len(v[0]), 1)
        self.assertEqual(
            [v[0][0][k] for k in ("idOnly", "identified", "slot", "rotation")],
            [0, "-", 0, "-"],
        )
        stale = unknown._replace(end=s + 2)
        v = core.summarize([(s - 2, [], [stale]), (s + 1, [item], [])])
        self.assertEqual(v[2]["unconfirmed"], 1)
        self.assertEqual(v[0][0]["idOnly"], "-")

    def test_schedule_queue(self):
        d = {"now_ms": 1, "expires_ms": [3, 4, 3], "previews_ms": [[3, 6], [3, 6]]}
        self.assertEqual(
            alarm.queue(d), {"action": "recheck", "next_ms": 3, "pending_ms": [3, 6]}
        )
        pending = {"now_ms": 3, "pending_ms": [3, 6], "retry_ms": None}
        self.assertEqual(alarm.queue(pending)["pending_ms"], [6])
        self.assertEqual(alarm.queue(pending | {"now_ms": 7})["action"], "idle")
        self.assertEqual(alarm.queue(pending | {"retry_ms": 5})["next_ms"], 5)
        for bad in [
            {"previews_ms": [[1, 3]]},
            {"previews_ms": [[3, 3]]},
            {"previews_ms": [[4, 3]]},
            {"price": 0},
            {"expires_ms": [False]},
            {"now_ms": -1},
            {"expires_ms": [1]},
        ]:
            with self.assertRaises(ValueError):
                alarm.queue(d | bad)
        with self.assertRaises(ValueError):
            json.loads('{"a":2,"a":3}', object_pairs_hook=alarm.distinct)

    def test_aggregate(self):
        data = core.frozen()
        self.assertEqual(
            (data["GB"]["all"]["n"], data["USD"]["all"]["n"], data["both"]),
            (34, 30, 28),
        )
        self.assertEqual(data["GB"]["short"]["0"]["identified"], 0)
        self.assertEqual(data["GB"]["all"]["0"]["rotation"], 34)
        data["calculator"][0][0] = 1
        with self.assertRaises(ValueError):
            core.verify(data)

    def test_chain_recovery(self):
        data = chain.frozen()
        for n, total in enumerate((34, 816, 751)):
            r = data["stress"][str(n)]
            self.assertEqual(r["weekAdaptive"]["hit"], total)
            self.assertEqual(r["day"]["hit"], total)
            self.assertLess(r["weekAdaptive"]["calls"], r["day"]["calls"])
            for mode in r.values():
                self.assertEqual(mode["hit"] + mode["extraMiss"], total)
        self.assertEqual(data["stress"]["1"]["weekBridge"]["extraMiss"], 0)
        self.assertEqual(data["stress"]["2"]["weekBridge"]["extraMiss"], 21)

    def test_no_schedule_leak_during_failure(self):
        frames = chain.frozen()["editions"]
        for i in range(1, len(frames)):
            altered = [r.copy() for r in frames]
            altered[i][4] = [[1, 1]]
            for method in chain.MODES:
                self.assertEqual(
                    chain.run(frames, method, {i}), chain.run(altered, method, {i})
                )
