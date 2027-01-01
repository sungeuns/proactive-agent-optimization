"""Reconstruct the four lanes from saved Store API bodies, receipts and screen traces."""

import base64
import copy
import itertools
import json
import unittest
import zlib

from optional import catch_gap_live as live

SKUS = tuple(f"WX-{i}" for i in range(1, 7))
SPANS = ((0, 1), (1, 3), (3, 4), (4, 6), (4, 7), (4, 4))
LANES = ("regular", "prior", "html", "json")


def captured(wave):
    return json.loads(zlib.decompress(base64.b64decode(wave["frames"], validate=True)))


def samples(trace):
    for start, state, delays in trace:
        points = list(itertools.accumulate(delays, initial=start))
        for a, b in zip(points[::2], points[1::2], strict=True):
            yield a, state, b


def visits(pair, spans):
    positions = {}
    for i in pair:
        for sku, (lo, hi) in zip(SKUS, spans):
            if lo <= i <= hi:
                positions.setdefault(sku, i)
    return positions


class GapLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(live.FILE.read_bytes())
        cls.result = live.verify(cls.doc)

    def test_choose_without_hidden_windows_then_score_all_six(self):
        ranking = {}
        for a, b in itertools.combinations(range(8), 2):
            runs = (a, b - a - 1, 7 - b)
            ranking[a, b] = (
                -len(visits((a, b), SPANS[:3])),
                max(runs),
                sum(x * x for x in runs),
            )
        prior = min(ranking, key=lambda p: (ranking[p][0], p))
        bounded = min(
            (p for p in ranking if ranking[p][1] <= 3), key=lambda p: (ranking[p], p)
        )
        self.assertEqual((prior, bounded), ((0, 3), (1, 4)))
        methods = dict(zip(LANES, ((2, 6), prior, bounded, bounded), strict=True))
        self.assertEqual(self.doc["methods"], {k: list(p) for k, p in methods.items()})
        positions = {k: visits(p, SPANS) for k, p in methods.items()}
        self.assertEqual(self.result["positions"], positions)
        self.assertEqual([len(v) for v in positions.values()], [3, 3, 6, 6])
        self.assertEqual(
            [len(set(v) & set(SKUS[3:])) for v in positions.values()], [2, 0, 3, 3]
        )
        phases = [len(visits((i, i + 4), SPANS)) for i in range(4)]
        self.assertEqual(phases, [5, 4, 3, 3])
        self.assertEqual(self.result["regular_phases"], phases)

    def test_all_twelve_scheduled_jobs(self):
        d = self.doc
        self.assertEqual(d["before"], d["after"])
        self.assertEqual(d["before"], {"orders": 0, "sessions": 1})
        self.assertEqual(d["versions"]["timezone"], "Asia/Seoul")
        self.assertEqual(d["versions"]["woocommerce"], "11.4.1")
        expected = {}
        for sku, (lo, hi) in zip(SKUS, SPANS, strict=True):
            expected[sku, "start"] = lo
            expected[sku, "end"] = hi + 1
        delays = []
        previous = d["registered"]
        self.assertLess(previous, d["base"] - 2000)
        for i, jobs in enumerate(
            [w["jobs"] for w in d["observations"]] + [d["end_jobs"]]
        ):
            t = d["base"] + 8000 * i
            for job in jobs:
                self.assertEqual(expected.pop((job["sku"], job["edge"])), i)
                self.assertEqual(job["due_ms"], t - 2000)
                self.assertGreaterEqual(job["at"], max(previous, t - 2000))
                self.assertLess(job["at"], t)
                previous = job["at"]
                delays.append(previous - job["due_ms"])
        self.assertFalse(expected)
        self.assertEqual(self.result["job_delay_ms"], [min(delays), max(delays)])

    def test_six_item_responses_and_first_eligible_carts(self):
        d = self.doc
        seen = {lane: {} for lane in LANES}
        queries = {lane: [] for lane in LANES}
        for i, wave in enumerate(d["observations"]):
            t = d["base"] + i * 8000
            for lane, (begin, checked, body) in wave["reads"].items():
                queries[lane].append(i)
                self.assertTrue(t <= begin <= checked < t + 1150)
                rows = json.loads(body)
                self.assertCountEqual([row["sku"] for row in rows], SKUS)
                active = {}
                for row in rows:
                    sku = row["sku"]
                    lo, hi = SPANS[SKUS.index(sku)]
                    self.assertIs(row["on_sale"], lo <= i <= hi)
                    unit = 96000 - int(sku[-1]) * 1000 if row["on_sale"] else 120000
                    self.assertEqual(row["prices"]["price"], str(unit))
                    self.assertEqual(row["prices"]["currency_code"], "KRW")
                    self.assertIs(row["is_in_stock"], True)
                    if row["on_sale"] and sku not in seen[lane]:
                        active[sku] = unit
                bills = wave["carts"][lane]
                self.assertEqual(set(bills), set(active))
                for sku, bill in bills.items():
                    self.assertTrue(checked <= bill["start"] <= bill["end"] < t + 1150)
                    self.assertEqual(
                        (bill["sku"], bill["unit"], bill["fee"]),
                        (sku, active[sku], 4000),
                    )
                    self.assertEqual(bill["total"], active[sku] + 4000)
                    self.assertLessEqual(bill["total"], 100000)
                    seen[lane][sku] = i
        self.assertEqual(queries, d["methods"])
        self.assertEqual(seen, self.result["positions"])

    def test_reconstruct_visibility_including_idle_lanes(self):
        durations, latencies, gaps = [], [], []
        observed = 0
        for i, wave in enumerate(self.doc["observations"]):
            if not wave["reads"]:
                self.assertNotIn("frames", wave)
                continue
            t = self.doc["base"] + i * 8000
            panels = captured(wave)
            for sku in SKUS:
                for lane in LANES:
                    panel = panels[sku][lane]
                    observed += 1
                    pixels = list(samples(panel["trace"]))
                    self.assertLessEqual(pixels[0][2], t)
                    self.assertGreaterEqual(pixels[-1][0], t + 5050)
                    gaps.extend(b[2] - a[0] for a, b in itertools.pairwise(pixels))
                    states = [seg[1] for seg in panel["trace"]]
                    bill = wave["carts"].get(lane, {}).get(sku)
                    if not bill:
                        self.assertEqual(states, ["blank"])
                        self.assertEqual(panel["sends"], [])
                        continue
                    self.assertEqual(states, ["blank", "exact", "blank"])
                    [(issued, _, _)] = panel["sends"]
                    exact = [p for p in pixels if p[1] == "exact"]
                    first = exact[0][2]
                    clear = next(
                        b for a, state, b in pixels if state == "blank" and a >= first
                    )
                    self.assertTrue(bill["end"] <= issued <= first)
                    self.assertLess(clear, t + 5000)
                    self.assertLess(
                        clear, self.doc["windows"][SKUS.index(sku)]["end_ms"]
                    )
                    durations.append(exact[-1][0] - first)
                    latencies.append(first - t)
        self.assertEqual((observed, len(durations)), (144, 18))
        self.assertGreaterEqual(min(durations), 3000)
        self.assertLessEqual(max(gaps), 100)
        self.assertEqual(self.result["unknown"], 0)
        self.assertEqual(self.result["ms"], [min(durations), max(durations)])
        self.assertEqual(self.result["first"], [min(latencies), max(latencies)])
        self.assertEqual(self.result["gap_ms"], max(gaps))

    def test_reject_schedule_and_receipt_mutations(self):
        t = self.doc["base"] + 4 * 8000
        for path, value in (
            (("sources", "ordering"), "old"),
            (("after", "orders"), 1),
            (("methods", "json"), [0, 3]),
            (("windows", 5, "start_ms"), t),
            (("templates", "WX-6", "wrong"), self.doc["templates"]["WX-6"]["exact"]),
            (("observations", 4, "jobs", 0, "at"), t),
            (("observations", 4, "reads", "json", 1), t + 1150),
            (("observations", 4, "carts", "html", "WX-6", "start"), t - 1),
            (("observations", 4, "carts", "html", "WX-6", "fee"), 0),
            (("observations", 4, "carts", "json", "WX-6", "total"), 90000),
            (("observations", 4, "carts", "json", "WX-6", "qty"), True),
            (("observations", 4, "frames"), self.doc["observations"][1]["frames"]),
            (("observations", 5, "frames"), ""),
            (("end_jobs",), []),
        ):
            doc = copy.deepcopy(self.doc)
            target = doc
            for key in path[:-1]:
                target = target[key]
            old = target.get(path[-1]) if isinstance(target, dict) else target[path[-1]]
            self.assertNotEqual(json.dumps(old), json.dumps(value))
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                live.verify(doc)

    def test_reject_altered_unannounced_product(self):
        for case in ("missing", "stale", "stock", "duplicate", "price"):
            doc = copy.deepcopy(self.doc)
            read = doc["observations"][4]["reads"]["json"]
            rows = json.loads(read[2])
            special = next(r for r in rows if r["sku"] == "WX-6")
            if case == "missing":
                rows.remove(special)
            elif case == "stale":
                rows = json.loads(doc["observations"][1]["reads"]["json"][2])
            elif case == "stock":
                special["is_in_stock"] = False
            elif case == "duplicate":
                rows.append(special)
            else:
                special["prices"]["price"] = "90001"
            read[2] = json.dumps(rows)
            with self.subTest(case=case), self.assertRaises(ValueError):
                live.verify(doc)

    def test_reject_bad_evidence_for_single_slot_sale(self):
        for case in ("duplicate", "wrong", "short", "unvisited", "early", "missing"):
            doc = copy.deepcopy(self.doc)
            wave = doc["observations"][4]
            panels = captured(wave)
            panel = panels["WX-6"]["html"]
            if case == "duplicate":
                panel["sends"] *= 2
            elif case == "wrong":
                panel["trace"][1][1] = "wrong"
                panel.update(live.screen._summary(panel["trace"]))
            elif case == "short":
                # Recompute all derived fields to test duration, preserving sample coverage.
                cutoff = panel["first"] + 2900
                adjusted = [
                    (a, state if a < cutoff else "blank", b)
                    for a, state, b in samples(panel["trace"])
                ]
                panel["trace"] = live.screen._runs(adjusted)
                panel.update(live.screen._summary(panel["trace"]))
                self.assertLess(panel["ms"], 3000)
                self.assertLessEqual(panel["gap"], 100)
            elif case == "unvisited":
                panels["WX-6"]["prior"] = panel
            elif case == "early":
                panel["sends"][0][0] = wave["carts"]["html"]["WX-6"]["end"] - 1
            else:
                panels["WX-6"]["html"] = panels["WX-6"]["prior"]
            wave["frames"] = base64.b64encode(
                zlib.compress(json.dumps(panels).encode())
            ).decode()
            with self.subTest(case=case), self.assertRaises(ValueError):
                live.verify(doc)
