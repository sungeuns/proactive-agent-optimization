"""Audit cold restarts from observed API data without invoking the lab or its model."""

import json
import unittest
from collections import Counter
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "results/measured/rebound.json"
REF = RAW.with_name("gauge-screen.json")
PIN = "a7f9306b3f7e08eef20d0556729e2f2038409caa958e0bb84fb3af5c33b9652b"
REFERENCE = "e304a993ddb200b6b88ec7b30559833af1324d44b658bed8e91c5fa41d12d9ff"
INPUTS = (
    "research/rebound-plan.ko.md",
    "results/measured/gauge-screen.json",
    "optional/gauge_store.php",
    "optional/gauge_screen.php",
    "optional/rebound.cjs",
    "optional/rebound_sink.cjs",
    "optional/fold.cjs",
    "tools/rebound.cjs",
)
KEYS = tuple(f"X{i:02d}" for i in range(48))
MODES = ("low", "two", "html", "pull", "all", "fast")
STOPS = ({"A": 3, "B": 7}, {"A": 6, "B": 1})
WINDOW = 4000
LIMIT = 10000


def unique(fields):
    d = dict(fields)
    if len(d) != len(fields):
        raise ValueError("duplicate field")
    return d


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def offers(cases):
    """Union the first one or two offers for every possible limit, including ties."""
    low, two = set(), set()
    viable = {}
    for k in KEYS:
        prices = [c["truth"][k][2] for c in cases]
        for threshold in sorted(set(prices)):
            dates = [(t, k) for t, p in enumerate(prices, 1) if p <= threshold]
            low.add(dates[0])
            two.update(dates[:2])
        viable[k] = [t for t, p in enumerate(prices, 1) if p <= LIMIT]
    return low, two, viable


def publication(cases):
    low, two, _ = offers(cases)
    issues = {}
    for t, c in enumerate(cases, 1):
        records = [(k, c["truth"][k][2]) for k in KEYS]
        rows = {
            "all": records,
            "low": [r for r in records if (t, r[0]) in low],
            "two": [r for r in records if (t, r[0]) in two],
        }
        encoded = {
            mode: json.dumps(v, separators=(",", ":")) for mode, v in rows.items()
        }
        encoded["html"] = (
            "<table><tbody>"
            + "".join(f"<tr><th>{k}</th><td>{p}</td></tr>" for k, p in rows["two"])
            + "</tbody></table>"
        )
        rows["html"] = rows["two"]
        issues[t] = {
            key: (len(rows[key]), len(text.encode())) for key, text in encoded.items()
        }
    return issues


def expected(cases, stop):
    """Find the first live price per grant by scanning its independent history."""
    low, two, viable = offers(cases)
    plan = {t: {} for t in range(1, 13)}
    outcome = {}
    for mode in MODES:
        stats = Counter()
        for k, dates in viable.items():
            online = [t for t in dates if mode == "fast" or t != stop]
            selected = next(
                (
                    t
                    for t in online
                    if mode == "all"
                    or (mode == "pull" and t == stop + 1)
                    or (t, k) in (two if mode in ("two", "html") else low)
                ),
                None,
            )
            if selected is not None:
                plan[selected].setdefault(mode, []).append(k)
            if selected == dates[0]:
                stats["first"] += 1
            elif not online:
                stats["expired"] += 1
            elif selected == online[0]:
                stats["next"] += 1
            elif selected is not None:
                stats["delayed"] += 1
            else:
                stats["lost"] += 1
        outcome[mode] = tuple(
            stats[k] for k in ("first", "next", "delayed", "lost", "expired")
        )
    return plan, outcome


class ReboundTrials(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(RAW.read_bytes(), object_pairs_hook=unique)
        cls.shops = cls.data["shops"]
        cls.base = json.loads(REF.read_bytes(), object_pairs_hook=unique)["shops"]

    def test_carts_and_frozen_inputs(self):
        self.assertEqual(digest(RAW), PIN)
        self.assertEqual(digest(REF), REFERENCE)
        self.assertEqual(
            self.data["sources"], {Path(p).name: digest(ROOT / p) for p in INPUTS}
        )
        self.assertEqual(len(self.shops), 2)
        prior = 0
        for j, shop in enumerate(self.shops):
            reference = self.base[j]
            self.assertIs(shop["swap"], bool(j))
            self.assertEqual(
                shop["browser"], dict(reference["browser"], sqlite="3.53.3")
            )
            self.assertEqual(shop["versions"], reference["versions"])
            self.assertEqual(shop["orders"], 0)
            self.assertEqual(shop["stops"], STOPS[j])
            self.assertEqual(len(shop["cases"]), 12)
            for c, old in zip(shop["cases"], reference["cases"], strict=True):
                self.assertEqual(c["scene"], old["scene"])
                a, b, rows = c["seller"]
                self.assertEqual(tuple(rows), KEYS)
                self.assertEqual(rows, old["truth"])
                for i, (delivery, fee, total) in enumerate(rows.values()):
                    self.assertEqual(total, 9700 + i + delivery + fee)
                req = c["request"]
                self.assertTrue(
                    prior
                    < c["start"]
                    <= a
                    < b
                    <= req["at"]
                    <= req["ready"]
                    < c["start"] + WINDOW - 60
                )
                prior = c["start"] + c["screen"]["last"]

    def test_broadcast_rows_originals_and_replays(self):
        # A logical cost per mode before IPC wrapping. The five slow bodies
        # travel together. Each replay carries the original stored revision.
        rows, sizes, retransmit, repeats = [Counter() for _ in range(4)]
        for j, shop in enumerate(self.shops):
            pub = publication(self.base[j]["cases"])
            for t, c in enumerate(shop["cases"], 1):
                req = c["request"]
                self.assertEqual(req["bytes"], {k: v[1] for k, v in pub[t].items()})
                for copy, stop in STOPS[j].items():
                    for mode in MODES:
                        wire = mode
                        if mode == "pull":
                            wire = "all" if t == stop + 1 else "low"
                        if mode == "fast":
                            wire = "low"
                        count, size = pub[t][wire]
                        rows[mode] += count
                        sizes[mode] += size
                        if t == stop:
                            retry_turn = t + int(mode != "fast")
                            sink = copy + str(int(mode == "fast"))
                            record = shop["cases"][retry_turn - 1]["request"][
                                "records"
                            ][sink]
                            self.assertEqual(record["replayRev"], t)
                            retransmit[mode] += size
                            repeats[mode] += count
        for counter, actual in (
            (rows, [694, 958, 958, 862, 2304, 694]),
            (sizes, [9456, 13030, 34526, 11778, 31762, 9456]),
            (retransmit, [2399, 2555, 6703, 2399, 2555, 2399]),
            (repeats, [180, 192, 192, 180, 192, 180]),
        ):
            self.assertEqual([counter[m] for m in MODES], actual)

    def test_sqlite_state_survives_each_stop(self):
        saved = killed = boots = stale = same = reserved = 0
        for j, shop in enumerate(self.shops):
            used = Counter()
            for t, c in enumerate(shop["cases"], 1):
                req = c["request"]
                self.assertEqual(set(req["records"]), {"A0", "A1", "B0", "B1"})
                for sink, record in req["records"].items():
                    prior = used[sink]
                    fast = sink.endswith("1")
                    stop = STOPS[j][sink[0]]
                    present = {"saved", "stored"}
                    self.assertTrue(req["at"] <= record["stored"] <= req["ready"])
                    self.assertEqual(
                        record["saved"],
                        {"head": t, "duplicate": False, "state": [t, prior]},
                    )
                    saved += 1
                    if stop == t:
                        killed += 1
                        present.add("killed")
                        self.assertEqual(record["killed"], "SIGKILL")
                    if t == stop + int(not fast):
                        boots += 1
                        present.update(("boot", "replayed", "replayAt", "replayRev"))
                        self.assertEqual(
                            record["boot"], {"head": stop, "state": [stop, prior]}
                        )
                        self.assertEqual(record["replayRev"], stop)
                        self.assertTrue(
                            record["stored"] <= record["replayAt"] <= req["ready"]
                        )
                        self.assertEqual(
                            record["replayed"],
                            {"head": t, "state": [t, prior], "duplicate": True},
                        )
                        gap = record["replayAt"] - shop["cases"][stop - 1]["start"]
                        if fast:
                            same += 1
                            self.assertLess(gap, WINDOW - 60)
                        else:
                            stale += 1
                            self.assertGreaterEqual(gap, WINDOW)
                    jobs = sum(
                        len(v)
                        for path, v in req["jobs"].items()
                        if path[0] == sink[0] and (path[1:] == "fast") == fast
                    )
                    if not fast and t == stop:
                        self.assertEqual(jobs, 0)
                    else:
                        reserved += 1
                        present.add("counts")
                        used[sink] += jobs
                        self.assertEqual(record["counts"], [t, used[sink]])
                    self.assertEqual(set(record), present)
        self.assertEqual(
            (saved, killed, boots, stale, same, reserved), (96, 8, 8, 4, 4, 92)
        )

    def test_charged_requests_and_no_duplicate_reservations(self):
        personal, batches = Counter(), Counter()
        seller = 0
        for j, shop in enumerate(self.shops):
            plans = {
                copy: expected(self.base[j]["cases"], stop)[0]
                for copy, stop in STOPS[j].items()
            }
            used = set()
            for t, c in enumerate(shop["cases"], 1):
                answer = c["seller"][2]
                seller += len(answer)
                jobs = {
                    copy + mode: v
                    for copy, plan in plans.items()
                    for mode, v in plan[t].items()
                }
                self.assertEqual(c["request"]["jobs"], jobs)
                self.assertEqual(set(c["checks"]), set(jobs))
                self.assertEqual(list(c["checks"]), [e[0] for e in c["receipts"]])
                ready = c["request"]["ready"]
                prior = ready
                for name, at, closed, count in c["receipts"]:
                    a, b, rows = c["checks"][name]
                    self.assertTrue(
                        ready <= a < b <= at <= closed < c["start"] + WINDOW - 60
                    )
                    self.assertLessEqual(prior, at)
                    prior = closed
                    self.assertEqual(count, len(rows))
                    self.assertEqual(list(rows), jobs[name])
                    for key, body in rows.items():
                        self.assertEqual(body, answer[key])
                        self.assertLessEqual(body[2], LIMIT)
                        self.assertNotIn((name, key), used)
                        used.add((name, key))
                    personal[name[1:]] += len(rows)
                    batches[name[1:]] += 1
        self.assertEqual([personal[m] for m in MODES], [146, 174, 174, 149, 174, 192])
        self.assertEqual([batches[m] for m in MODES], [13, 18, 18, 14, 18, 16])
        self.assertEqual((seller, personal.total(), batches.total()), (1152, 1009, 97))

    def test_visible_amounts_and_timing(self):
        spans = []
        arrivals = []
        frames = 0
        for shop in self.shops:
            seen = set()
            for c in shop["cases"]:
                screen = c["screen"]
                self.assertEqual((screen["late"], screen["remaining"]), (0, 0))
                self.assertTrue(
                    0 <= screen["first"] < WINDOW - 60 <= screen["cleared"] < WINDOW
                )
                self.assertGreaterEqual(screen["last"], WINDOW + 120)
                self.assertTrue(0 < screen["maxGap"] < 500)
                self.assertLessEqual(
                    screen["last"], screen["maxGap"] * screen["frames"]
                )
                frames += screen["frames"]
                approved = {}
                for name, _, stamp, _ in c["receipts"]:
                    for k, (_, _, price) in c["checks"][name][2].items():
                        approved[name + "." + k] = (stamp - c["start"], f"{price:,}원")
                writes = {}
                for label, text, t in screen["writes"]:
                    self.assertNotIn(label, writes)
                    available, value = approved[label]
                    self.assertTrue(available <= t < WINDOW - 60)
                    self.assertEqual(text, value)
                    writes[label] = t
                self.assertEqual(list(writes), list(approved))
                labels = set()
                for label, text, start, end, n in screen["runs"]:
                    self.assertNotIn(label, seen)
                    seen.add(label)
                    labels.add(label)
                    self.assertEqual(text, approved[label][1])
                    self.assertTrue(
                        screen["first"] <= start <= end <= screen["cleared"]
                    )
                    self.assertLessEqual(writes[label], start)
                    self.assertTrue(1 < n <= screen["frames"])
                    self.assertTrue(500 <= end - start <= (n - 1) * screen["maxGap"])
                    spans.append(end - start)
                    arrivals.append(start)
                self.assertEqual(labels, set(writes))
        self.assertEqual(
            (frames, len(spans), min(spans), max(spans)), (5935, 1009, 2433, 3134)
        )
        self.assertEqual((min(arrivals), max(arrivals)), (792, 1496))
        cases = [c for shop in self.shops for c in shop["cases"]]
        self.assertEqual(max(c["screen"]["maxGap"] for c in cases), 48)
        self.assertEqual(max(c["request"]["ready"] - c["start"] for c in cases), 634)
        self.assertEqual(
            max(at - c["start"] for c in cases for _, _, at, _ in c["receipts"]), 1480
        )

    def test_each_copy_first_vs_next_or_expired(self):
        counts = Counter()
        for j, shop in enumerate(self.shops):
            cases = self.base[j]["cases"]
            _, _, viable = offers(cases)
            displayed = {
                label: t
                for t, c in enumerate(shop["cases"], 1)
                for label, _, a, b, _ in c["screen"]["runs"]
                if b - a >= 500
            }
            for copy, stop in STOPS[j].items():
                _, prediction = expected(cases, stop)
                for mode in MODES:
                    actual = Counter()
                    for k, dates in viable.items():
                        when = displayed.get(copy + mode + "." + k)
                        if mode != "fast":
                            self.assertNotEqual(when, stop)
                        live = [t for t in dates if mode == "fast" or t != stop]
                        if when is not None:
                            self.assertIn(when, live)
                        if when == dates[0]:
                            actual["first"] += 1
                        elif not live:
                            actual["expired"] += 1
                        elif when == live[0]:
                            actual["next"] += 1
                        elif when:
                            actual["delayed"] += 1
                        else:
                            actual["lost"] += 1
                    self.assertEqual(
                        tuple(
                            actual[k]
                            for k in ("first", "next", "delayed", "lost", "expired")
                        ),
                        prediction[mode],
                    )
                    for k, n in actual.items():
                        counts[mode, k] += n
        for i, m in enumerate(MODES):
            self.assertEqual(counts[m, "first"], 192 if m == "fast" else 117)
            self.assertEqual(counts[m, "expired"], 0 if m == "fast" else 18)
            self.assertEqual(counts[m, "delayed"], 0)
            self.assertEqual(counts[m, "next"], [29, 57, 57, 32, 57, 0][i])
            self.assertEqual(counts[m, "lost"], [28, 0, 0, 25, 0, 0][i])

    def test_immediate_refetch_only_repairs_three_strict_low_misses(self):
        gaps = Counter()
        added = Counter()
        for j, shop in enumerate(self.shops):
            due = {}
            for t, c in enumerate(shop["cases"], 1):
                for k, (_, _, v) in c["seller"][2].items():
                    if v <= LIMIT:
                        due.setdefault(k, []).append(t)
            shown = {
                label: t
                for t, c in enumerate(shop["cases"], 1)
                for label, _, a, b, _ in c["screen"]["runs"]
                if b - a >= 500
            }
            for copy, stop in STOPS[j].items():
                for k, dates in due.items():
                    if dates[0] != stop:
                        continue
                    gap = dates[1] - stop if len(dates) > 1 else None
                    gaps[gap] += 1
                    low = shown.get(copy + "low." + k)
                    pull = shown.get(copy + "pull." + k)
                    two = shown.get(copy + "two." + k)
                    self.assertEqual(two, dates[1] if gap else None)
                    if low != pull:
                        self.assertIsNone(low)
                        self.assertEqual(pull, stop + 1)
                        added[copy, j] += 1
        self.assertEqual(gaps, Counter({None: 18, 1: 17, 2: 2, 3: 7, 4: 19, 5: 12}))
        self.assertEqual(added, Counter({("A", 1): 3}))
        # X31 has the same first and last delivered total on turns 7 and 12.
        cases = self.shops[0]["cases"]
        self.assertEqual(
            [
                c["seller"][2]["X31"][2]
                for c in cases
                if c["seller"][2]["X31"][2] <= LIMIT
            ],
            [9972, 9972],
        )
        final = cases[-1]["request"]["jobs"]
        self.assertIn("X31", final["Btwo"])
        self.assertNotIn("X31", final.get("Blow", []))
        self.assertNotIn("X31", final.get("Bpull", []))
