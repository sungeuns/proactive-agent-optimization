"""Independent opportunity-window and conditional polling checks for study 321."""

import itertools
import unittest
from copy import deepcopy

from optional import catch_renew_pricecast_data as exp


def references(values, step, phase, ttl):
    """Literal repeated polling with explicit windows, no sparse-grid optimization."""
    times = list(range(phase, len(values), step))
    intervals = []
    for t in range(1, len(values)):
        before, after = values[t - 1], values[t]
        if before and after and 50 * after <= 49 * before:
            hi = next(
                (k for k in range(t + 1, len(values)) if values[k] != after),
                len(values),
            )
            intervals.append((t, min(t + ttl, hi), hi))
    proof = sum(any(lo <= q < stop for q in times) for lo, stop, _ in intervals)
    hit = late = false = delay = 0
    seen = 0
    for q in times:
        before, after = values[seen], values[q]
        if before and after and 50 * after <= 49 * before:
            current = [(lo, stop) for lo, stop, hi in intervals if lo <= q < hi]
            if not current:
                false += 1
            elif q >= current[0][1]:
                late += 1
            else:
                hit += 1
                delay += q - current[0][0]
        seen = q
    return len(times), hit, late, false, proof, delay


class PriceTraceTests(unittest.TestCase):
    def test_exhaustive_sparse_poll_schedule(self):
        for tail in itertools.product((None, 98, 99, 100, 104), repeat=4):
            values = (100, *tail)
            trace = exp.states([(i + 1, (v,)) for i, v in enumerate(values)])
            for step in (1, 2, 3, 5):
                for phase in range(1, step + 1):
                    calls, obs = exp.poll_grid(trace, 6, step, phase)
                    counts = exp.score(obs, 2)
                    self.assertEqual(
                        (
                            calls,
                            *[
                                counts[k]
                                for k in ("hit", "late", "false", "proof", "delay")
                            ],
                        ),
                        references(values, step, phase, 2),
                    )

    def test_no_stock_no_alert_and_projection(self):
        t = exp.states(
            [(1, (100, 200)), (2, (None, 195)), (3, (65, 195)), (4, (65, 191))]
        )
        self.assertEqual([r.at for r in exp.project(t, (1,))], [1, 2, 4])
        self.assertEqual(t[2].since, (0, 2))
        self.assertEqual(t[3].since, (0, 4))
        self.assertEqual(exp.score([(r, False) for r in t], 3)["hit"], 2)
        for malformed in (
            [(1, (10,)), (5, (10,)), (4, (8,))],
            [(1, (0,))],
            [(1, (True,))],
            [(1, (10,)), (2, (6, 5))],
        ):
            with self.assertRaises(ValueError):
                exp.states(malformed)

    def test_evidence_distinguishes_return_and_small_falls(self):
        t = exp.states([(1, (100, 100)), (3, (120, 99)), (4, (100, 98))])
        result = exp.polling(*exp.poll_grid(t, 6, 4, 4), (0, 1), 2)
        self.assertEqual((result["hit"], result["false"], result["proof"]), (0, 1, 1))
        self.assertEqual(exp.change((100,), (100,)), 0)
        self.assertGreater(exp.change(((100, 0),), ((100, 4),)), 0)
        self.assertGreater(exp.poll_bytes(result, 96, True), exp.poll_bytes(result, 24))

    def test_fixed_outages_and_deadline_ties(self):
        trace = exp.states([(1000, (100,)), (1300, (90,)), (1650, (80,))])
        runs = list(exp.sessions(trace, 1730, 300, 120))
        self.assertEqual(
            [(r[0].at, e) for r, e in runs], [(1000, 1300), (1420, 1600), (1720, 1730)]
        )
        obs = [(r, True) for rows, _ in runs for r in rows]
        result = exp.score(obs, 120)
        self.assertEqual((result["safe"], result["proof"], result["late"]), (0, 1, 1))
        costs = exp.wire(runs, 1730, (0,), 120)
        self.assertEqual(costs["ping30"], 14 * len(exp.cast.PING))
        self.assertEqual(costs["extraProof"], len(b"data:[]\n\ndata:[[0,1650]]\n\n"))
        self.assertEqual(costs["starts"], costs["frames"])
        self.assertEqual(costs["compact"], costs["first"])
        self.assertEqual(
            exp.stream_bytes(costs, 30, proof=True),
            costs["first"] + 3 * (384 + 8) + costs["ping30"] + costs["extraProof"],
        )
        with self.assertRaises(ValueError):
            exp.stream_bytes(costs, 30, "gzipJson")
        with self.assertRaises(ValueError):
            list(exp.sessions(trace, 1730, 120, 120))

    def test_adaptive_earlier_publication_can_be_missed(self):
        rows = [(1, (100,)), (101, (100,)), (110, (90,))]
        trace = exp.states(rows)
        earlier = exp.adaptive([1, 101], 181, trace[:1], (0,), 10)
        clock = exp.adaptive([1, 101, 110], 181, trace, (0,), 10)
        standard = exp.polling(*exp.poll_grid(trace, 181, 10, 10), (0,), 10)
        self.assertEqual(clock, earlier)
        self.assertEqual(
            (clock["calls"], clock["stampBytes"], clock["hit"]), (10, 44, 0)
        )
        self.assertEqual(standard["hit"], 1)
        self.assertEqual(exp.poll_bytes(clock), clock["setup"] + 240 + 44)

    def test_frame_lengths_and_idle_boundary(self):
        trace = exp.states([(10, (100,)), (40, (98,)), (100, (110,))])
        costs = exp.wire(list(exp.sessions(trace, 131)), 131, (2,), 600)
        self.assertEqual(costs["ping30"], 2 * len(exp.cast.PING))
        market = exp.fg.Market("public", "zone", "g1", ("p02",), 131000)
        for mode in ("compact", "json", "full"):
            previous = None
            total = 0
            for i, r in enumerate(trace, 1):
                q = exp.fg.Quote(market, i, r.at * 1000, r.values)
                frame = exp.cast.event(q, previous, mode=mode)
                total += len(frame)
                previous = exp.cast.receive(market, frame, previous, now=q.at)
                self.assertEqual(q, previous)
            self.assertEqual(costs[mode], total)


class PriceEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = exp.read()

    def test_full_scope_shares_but_receivers_pay(self):
        for m in self.doc["markets"].values():
            for group in m["groups"].values():
                public = group["sizes"]["64"]["live"]
                for pace in (0, 30, 120, 300):
                    self.assertEqual(
                        exp.stream_bytes(public["origin"], pace) * 8,
                        exp.stream_bytes(public["wire"], pace),
                    )
                self.assertEqual(public["score"]["hit"], group["sizes"]["64"]["events"])
                self.assertLess(
                    group["sizes"]["1"]["live"]["wire"]["compact"],
                    public["wire"]["compact"],
                )

    def test_summary_adoption_boundaries(self):
        busy = self.doc["markets"]["fuel"]["groups"]["gasBusy"]["sizes"]["64"]
        poll = busy["poll"]["600"]
        self.assertEqual((poll["hit"], poll["under60"]), (2072, 173))
        live = busy["live"]["wire"]
        self.assertLess(exp.stream_bytes(live, 300), exp.poll_bytes(poll))
        self.assertLess(exp.poll_bytes(poll), exp.stream_bytes(live, 120))
        self.assertLess(exp.stream_bytes(live, 120), exp.poll_bytes(poll, 96))
        self.assertEqual(busy["stress"]["score"]["late"], 224)
        steam = self.doc["markets"]["steam"]["groups"]["steam"]["sizes"]["64"]
        self.assertLess(
            exp.poll_bytes(steam["poll"]["schedule"]) * 60,
            exp.stream_bytes(steam["live"]["wire"], 120),
        )

    def test_published_comparisons_follow_summary(self):
        report = exp.PLAN.with_name("catch-renew-pricecast-data.ko.md").read_text()
        g = self.doc["markets"]["fuel"]["groups"]["gasBusy"]
        v = g["sizes"]["64"]
        for step in (60, 300, 600, 900, 3600):
            r = v["poll"][str(step)]
            self.assertIn(
                f"| {step // 60}분마다 조회 | {r['hit']:,} | {r['under60']:,} | {r['late']:,} | {r['false']:,} | {exp.poll_bytes(r):,} |",
                report,
            )
        for width, cell in g["sizes"].items():
            live = cell["live"]
            self.assertIn(
                f"| {width} | {cell['events']:,} | {exp.stream_bytes(live['wire'], 120):,} | {exp.stream_bytes(live['origin'], 120):,} | {exp.poll_bytes(cell['poll']['600']):,} |",
                report,
            )
        for key, label in (("steam", "미국 디지털"), ("wool", "호주 식료품")):
            cell = self.doc["markets"][key]["groups"][key]["sizes"]["64"]
            costs = " | ".join(
                f"{exp.poll_bytes(cell['poll'][name]):,}"
                for name in ("21600", "adaptive", "schedule")
            )
            self.assertIn(
                f"| {label} | {cell['events']:,} | {exp.stream_bytes(cell['live']['wire'], 120):,} | {costs} |",
                report,
            )

    def test_detect_counter_corruption(self):
        for path in (
            ("live", "wire", "compact"),
            ("broken", "score", "safe"),
            ("poll", "schedule", "calls"),
        ):
            bad = deepcopy(self.doc["markets"]["steam"]["groups"]["steam"])
            a, b, c = path
            bad["sizes"]["64"][a][b][c] += 1
            with self.assertRaises(ValueError):
                exp.verify_block(bad, False, 66)


if __name__ == "__main__":
    unittest.main()
