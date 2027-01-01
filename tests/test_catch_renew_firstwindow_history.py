"""Long reconnects against independent hourly traces and a frozen marketplace replay."""

import io
import itertools
import json
import random
import shutil
import tempfile
import unittest

from optional import catch_renew_firstwindow_history as study
from optional import catch_renew_firstwindow_history_delay as delay
from optional import catch_renew_firstwindow_history_once as once
from optional import catch_renew_firstwindow_history_source as source
from optional import catch_renew_firstwindow_history_wake as wake
from tools.offerwatch_renew_firstagain_totals import publish


def line(sku, hour, total, *, fee=0, flag="yes", panel="1", delay=0):
    epoch = (16328 if panel == "1" else 16658) * 86400 + hour * 3600 + delay
    columns = [
        sku,
        epoch,
        "shop",
        total - fee,
        "",
        "",
        "",
        fee,
        "",
        "",
        "",
        "",
        flag,
        "no",
    ]
    if panel == "2":
        columns.extend(["", ""])
    return "\t".join(map(str, columns)) + "\n"


def trace(values, sku="a", panel="1"):
    return "".join(line(sku, i, t, panel=panel) for i, t in enumerate(values))


class History(unittest.TestCase):
    def test_replay_integrity(self):
        report = study.check()
        self.assertEqual(set(report["panels"]), {"2014", "2015"})
        for panel in report["panels"].values():
            for series in panel.values():
                for entry in series["discount"].values():
                    self.assertEqual(
                        entry["methods"]["after"], entry["methods"]["selective"]
                    )
                    self.assertEqual(
                        entry["inside"],
                        entry["live"] + entry["methods"]["currentRepeat"]["false"],
                    )

    def test_published_counts(self):
        report = study.check()
        lines = (
            (study.ROOT / "research/catch-renew-firstwindow-history-wake.ko.md")
            .read_text()
            .splitlines()
        )
        raw = json.loads(delay.RAW.read_bytes())
        for key, year in (("1", "2014"), ("2", "2015")):
            first = report["firstOnly"]["panels"][year]["5"]["complete"]
            all_events = report["followup"]["panels"][year]["wake"]["5"]["complete"]
            for method, label in (
                ("hourly", "매시간"),
                ("sixHourly", "6시간마다"),
                ("daily", "매일"),
                ("final", "마지막에만"),
                ("local", "로컬 필터"),
            ):
                for panel, fields in (
                    (first, ("sent", "checks", "summaries", "hits")),
                    (all_events, ("sent", "checks", "hits", "windows")),
                ):
                    row = panel[method]
                    self.assertIn(
                        f"| {year}년 {label} | "
                        + " | ".join(f"{row[k]:,}" for k in fields)
                        + " |",
                        lines,
                    )
            q = report["durations"]["panels"][year]
            hours = "·".join(map(str, q["hoursQ1MedianQ3"]))
            drops = "·".join(map(str, q["priorDropsQ1MedianQ3"]))
            self.assertIn(
                f"| {year}년 | {q['success']:,} | {hours}시간 | {drops}회 | {raw[key]['priorDrops'][0]:,} |",
                lines,
            )

    def test_bad_counts(self):
        for key, value in [
            ("live", True),
            ("A", -1),
            ("hybrid", 0),
            ("wide", 0),
            ("changeRows", 10**8),
            ("unknown", 0),
            ("queries", 1),
        ]:
            with self.subTest(key=key):
                data = json.loads(study.RAW.read_bytes())
                data["files"]["1"]["cells"]["48"]["5"][key] = value
                with self.assertRaises(ValueError):
                    study.summarize(data)

    def test_parser_rejects_duplicates(self):
        row = "size 48 4 1 1 1 1\n"
        with self.assertRaises(ValueError):
            source.parse(row + row)


@unittest.skipUnless(shutil.which("g++"), "raw reducer requires g++")
class Synthetic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = tempfile.TemporaryDirectory()
        cls.addClassCleanup(base.cleanup)
        cls.exe = source.compile_reducer(base.name)

    def run_panel(self, text, key="1"):
        return source.reduce_stream(self.exe, key, io.BytesIO(text.encode()))

    def test_consecutive_hour_and_scope_requirements(self):
        lines = []
        for sku in ("good", "absent", "changed", "conflict", "bad", "earliest"):
            for i in range(73):
                if i == 11:
                    if sku == "absent":
                        continue
                    if sku == "changed":
                        lines.append(line(sku, i, 110, flag="no"))
                        continue
                    if sku == "conflict":
                        lines.append(line(sku, i, 110))
                    if sku == "bad":
                        lines.append(line(sku, i, 100, fee=101))
                        continue
                    if sku == "earliest":
                        lines.append(line(sku, i, 110, delay=30))
                lines.append(line(sku, i, 100))
        panel = self.run_panel("".join(lines))
        self.assertEqual(
            panel["sizes"]["48"],
            {"anchors": 24, "missing": 19, "invalid": 2, "changed": 1, "complete": 2},
        )
        self.assertEqual(panel["cells"]["48"]["0"]["live"], 0)
        self.assertEqual(panel["cells"]["168"]["0"]["first"], 0)

    def test_broad_and_strict_boundaries(self):
        cases = [
            ("continuous", 95, 95, (0, 1, 0, 0)),
            ("prior higher", 96, 95, (1, 0, 0, 0)),
            ("equal high newest", 100, 95, (1, 0, 1, 0)),
            ("closed", 96, 96, (0, 0, 0, 1)),
        ]
        for name, peak, now, expected in cases:
            with self.subTest(case=name):
                values = [100] + [95] * 72
                values[3] = peak
                values[49] = now
                row = self.run_panel(trace(values))["cells"]["48"]["5"]
                self.assertEqual(
                    tuple(row[k] for k in ("exact", "wrong", "checked", "expired")),
                    expected,
                )

    def test_price_with_delivery_and_last_qualifying_hour(self):
        lines = [
            line("p", i, 100 if i < 24 else 95, fee=i % 3, panel="2") for i in range(73)
        ]
        lines[60] = line("p", 60, 96, fee=10, panel="2")
        row = self.run_panel("".join(lines), "2")["cells"]["48"]["5"]
        self.assertEqual(row["live"], 1)
        self.assertEqual(row["raw"], 1)
        self.assertEqual(row["exact"], 1)
        self.assertEqual(row["changes"], 1)

    def test_long_fall_needs_lookup(self):
        values = [100, 95, 97] + list(range(95, 48, -1)) + [49] * 23
        row = self.run_panel(trace(values))["cells"]["48"]["5"]
        self.assertEqual([row[k] for k in ("A", "changes", "raw")], [0] * 3)
        self.assertEqual([row[k] for k in ("exact", "asks", "hybrid", "live")], [1] * 4)

    def test_independent_oracle_with_warm_start(self):
        rng = random.Random(714)
        # Mix long descents with regular spikes and long equal-price runs.
        values = []
        for _ in range(26):
            values.extend([rng.randint(900, 1150)] * rng.randint(1, 12))
            top = rng.randint(980, 1190)
            values.extend(range(top, top - rng.randint(8, 45), -1))
        cells = self.run_panel(trace(values))["cells"]
        public = []
        journal = []
        for i, total in enumerate(values):
            journal = publish(journal, [i + 1, i + 1, total, 0])
            public.append(journal)
        for gap in (48, 168, 336):
            for pct in (5, 1, 0):
                oracle = {
                    "first": 0,
                    "expired": 0,
                    "live": 0,
                    "out": 0,
                    "raw": 0,
                    "A": 0,
                    "changes": 0,
                }
                for i in range(0, len(values) - 24 - gap, 24):
                    budget = values[i] * (100 - pct) // 100
                    match = [j for j in range(i, i + 25) if values[j] <= budget]
                    if not match:
                        continue
                    oracle["first"] += 1
                    seen = match[0]
                    end = seen + gap
                    after = values[seen + 1 : end + 1]
                    if after[-1] > budget:
                        oracle["out"] += 1
                        oracle["expired"] += any(
                            a > budget >= b for a, b in itertools.pairwise(after)
                        )
                        continue
                    oracle["live"] += max(after) > budget
                    oracle["raw"] += max(after[-16:]) > budget
                    edits = [
                        v for j, v in enumerate(after) if not j or v != after[j - 1]
                    ]
                    oracle["changes"] += max(edits[-16:]) > budget
                    oracle["A"] += any(
                        s > seen + 1 and v > budget for s, v in public[end][:-1]
                    )
                r = cells[str(gap)][str(pct)]
                self.assertEqual(oracle, {k: r[k] for k in oracle})
                self.assertEqual(oracle["live"], r["hybrid"])


@unittest.skipUnless(shutil.which("g++"), "supplemental reducer requires g++")
class Signals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = tempfile.TemporaryDirectory()
        cls.addClassCleanup(base.cleanup)
        cls.exe = source.compile_reducer(base.name, once.unit())

    def run_trace(self, values):
        data = io.BytesIO(trace(values).encode())
        raw, extension, one = source.reduce_stream(self.exe, "1", data, once.parse)
        for pct in ("5", "1", "0"):
            once.validate(one[pct], extension["wake"][pct])
        self.once = one
        return raw, extension

    def test_budget_edges_and_signal_loss(self):
        values = [100] * 193
        # Four fresh episodes, including a tie with the upper bound of a drop.
        for i in (1, 5, 28, 41):
            values[i] = 101
        values[3] = 99
        raw, extra = self.run_trace(values)
        primary = study.score(raw["cells"]["168"]["0"], "168", "0")
        table = extra["wake"]["0"]
        policy = wake.validate_wake(table, primary)
        self.assertEqual(policy["episodes"], 4)
        first = self.once["0"]
        self.assertEqual(first["hourly"]["checks"], 2)
        self.assertEqual(first["local"]["sent"], 1)
        self.assertEqual(first["local"]["checks"], 1)
        self.assertEqual(first["daily"]["checks"], 1)
        self.assertEqual(first["loss0"]["sent"], 3)
        self.assertEqual(first["loss0"]["checks"], 1)
        self.assertEqual(table["local"]["checks"], 4)
        self.assertEqual(table["local"]["sent"], 5)
        self.assertEqual(table["local"]["summaries"], 0)
        self.assertEqual(table["loss0"]["hits"], 3)
        self.assertEqual(table["dailyRepair0"]["hits"], 3)
        self.assertEqual(table["finalRepair0"]["hits"], 3)
        self.assertEqual(table["finalRepair4"]["hits"], 4)
        self.assertEqual(table["daily"]["hits"], 2)
        self.assertEqual(table["daily"]["baseline"], 0)

    def test_lost_pairs_must_be_real(self):
        # The maximum predates the alert. The last eviction is either high or low.
        def exposure(fall):
            values = [100, 95, 96] + list(range(95, 95 - fall, -1))
            values.extend([values[-1]] * (73 - len(values)))
            return self.run_trace(values)

        for fall, expected in ((16, 1), (17, 0)):
            raw, extra = exposure(fall)
            row = raw["cells"]["48"]["5"]
            self.assertEqual(row["A"], 0)
            self.assertEqual(row["asks"], 1)
            pair = extra["pairs"]["48"]["5"]
            self.assertEqual(pair["proved"], expected)
            self.assertEqual(pair["remaining"], 1 - expected)
        values = [100, 95] + list(range(94, 72, -1)) + [73] * 49
        raw, extra = self.run_trace(values)
        self.assertEqual(raw["cells"]["48"]["5"]["live"], 0)
        self.assertEqual(extra["pairs"]["48"]["5"]["proved"], 0)
        self.assertEqual(extra["pairs"]["48"]["5"]["remaining"], 1)

    def test_independent_episodes(self):
        rng = random.Random(46)
        values = [rng.choice([92, 93, 100, 106]) for _ in range(410)]
        raw, extra = self.run_trace(values)
        for pct in ("0", "1", "5"):
            expected = 0
            changed = 0
            for i in range(0, len(values) - 192, 24):
                limit = values[i] * (100 - int(pct)) // 100
                seen = next((j for j in range(i, i + 25) if values[j] <= limit), None)
                if seen is None:
                    continue
                for j in range(seen + 1, seen + 169):
                    expected += values[j] <= limit < values[j - 1]
                    changed += values[j] < values[j - 1]
            table = extra["wake"][pct]
            self.assertEqual(table["local"]["hits"], expected)
            self.assertEqual(table["local"]["sent"], changed)
            wake.validate_wake(table, study.score(raw["cells"]["168"][pct], "168", pct))


class FirstReturnTime(unittest.TestCase):
    def test_empirical_quantile(self):
        self.assertEqual(delay.quantiles([2, 3, 1, 2] + [0] * 165), [0, 1, 2])
        with self.assertRaises(ValueError):
            delay.quantiles([0] * 169)

    @unittest.skipUnless(shutil.which("g++"), "raw reducer requires g++")
    def test_prior_drops_exclude_success(self):
        data = [100, 95, 94, 100, 99, 94] + [94] * 187
        lines = trace(data) + trace([100, 95, 96, 95] + [95] * 189, sku="b")
        with tempfile.TemporaryDirectory() as tmp:
            exe = source.compile_reducer(tmp, delay.unit())
            _, _, _, result = source.reduce_stream(
                exe, "1", io.BytesIO(lines.encode()), delay.parse
            )
        self.assertEqual(result["first"], 2)
        self.assertEqual(result["hours"][:5], [0, 0, 1, 0, 1])
        self.assertEqual(result["priorDrops"][:3], [1, 0, 1])
