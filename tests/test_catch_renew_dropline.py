"""Independent reconstruction of the two schedules and ABBA screen observations."""

import json
import random
import unittest
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from itertools import pairwise
from statistics import median
from unittest.mock import patch

from optional import catch_renew_dropline as trial
from optional import catch_renew_dropline_reuse as reuse
from optional import catch_renew_dropline_stress as stress

ORDER = ("poll", "pollHistory", "html", "notice", "loss", "repair")
GAPS = (150, 200, 250, 300, 400, 500)


def runs():
    return [stress.frozen(), *(r["observations"] for r in reuse.frozen()["runs"])]


def schedule(short):
    waits = list(GAPS) * 5 if short else [600, 1000, 1700, 3000] * 6
    random.Random(34632 if short else 34631).shuffle(waits)
    time = 0
    for i, gap in enumerate(waits):
        yield time, 110000 - 5000 * (i % 3)
        time += gap
        if not short and (i + 1) % 4 == 0:
            yield time, 95000
            time += 1300
        yield time, 120000
        time += 730 if short else 1100 + 200 * (i % 3)


def oracle(d):
    # Independently partition the path into contiguous affordable runs. The
    # dispatch's own entry number is *not* the true start for sampled HTML.
    fs = d["frames"]
    eligible = {}
    for i, r in enumerate(fs):
        if r["amount"] <= 110000:
            eligible[i] = eligible.get(i - 1, i)
    entries = set(eligible.values())
    view = {}
    for mode in ORDER:
        attempts = [r for r in d["checks"] if r["mode"] == mode]
        first = {}
        late = shown = 0
        for r in attempts:
            t = r["paint"]
            if t is None:
                continue
            shown += 1
            rev = r["rev"]
            if not fs[rev]["end"] <= t < fs[rev + 1]["begin"]:
                late += 1
                continue
            start = eligible[rev]
            first[start] = min(t, first.get(start, t))
        elapsed = [t - fs[e]["end"] for e, t in first.items()]
        view[mode] = {
            "hits": len(first),
            "checks": len(attempts),
            "late": late,
            "duplicates": shown - late - len(first),
            "suppressed": len(attempts) - shown,
            "median": median(elapsed) if elapsed else None,
            "missed": sorted(entries - first.keys()),
        }
    return {
        "entries": len(entries),
        "modes": view,
        "ticks": len(d["timer"]),
        "physical": len({r["id"] for r in d["checks"]}),
    }


class DropLineTest(unittest.TestCase):
    def test_data_identity_and_refusal_of_unpinned_inputs(self):
        for mod, path in (
            (trial, trial.MAIN),
            (stress, stress.OUT),
            (reuse, reuse.OUT),
        ):
            with self.subTest(file=path.name):
                self.assertEqual(sha256(path.read_bytes()).hexdigest(), mod.PIN)
                self.assertEqual(json.loads(path.read_bytes()), mod.frozen())
                with patch.object(mod, "PIN", "0" * 64), self.assertRaises(ValueError):
                    mod.frozen()

    def test_timestamps_schedules_sse_and_client_inputs(self):
        self.assertEqual(list(schedule(False)), trial.live.design())
        self.assertEqual(list(schedule(True)), stress.design())
        for idx, d in enumerate((trial.frozen(), *runs())):
            fs = d["frames"]
            self.assertEqual(
                (d["period"], d["cap"], d["omit"]), (1500 if idx else 3600, 110000, 3)
            )
            self.assertEqual(
                [(r["target"] - d["anchor"], r["amount"]) for r in fs[1:]],
                list(schedule(bool(idx))),
            )
            self.assertEqual(fs[0]["amount"], 120000)
            drops = []
            starts = []
            for (a, b), sent, seen in zip(
                pairwise(fs), d["sent"], d["events"], strict=True
            ):
                i = b["rev"]
                self.assertEqual((i, sent["rev"], seen["rev"]), (a["rev"] + 1, i, i))
                self.assertLessEqual(a["returned"], b["begin"])
                self.assertLessEqual(b["end"], sent["at"])
                self.assertLessEqual(sent["at"], seen["at"])
                note = None
                if b["amount"] < a["amount"]:
                    drops.append(i)
                    note = {"amount": b["amount"], "before": a["amount"]}
                if a["amount"] > 110000 >= b["amount"]:
                    starts.append(i)
                payload = {
                    "rev": i,
                    "html": b["html"],
                    "note": note,
                    "skip": bool(note and len(drops) % 3 == 0),
                }
                frame = (
                    "data: "
                    + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                    + "\n\n"
                )
                self.assertEqual(sent["bytes"], len(frame.encode()))
            self.assertEqual(d["omitted"], drops[2::3])
            self.assertEqual(len(drops), 30)
            for mode in ("html", "notice", "loss", "repair"):
                actual = [
                    r["rev"]
                    for r in d["checks"]
                    if r["mode"] == mode and r["cause"] == "stream"
                ]
                expected = [
                    i
                    for i in starts
                    if mode in ("html", "notice") or i not in drops[2::3]
                ]
                self.assertEqual(sorted(actual), expected)
            previous = 120000
            poll = []
            history = []
            for tick in d["timer"]:
                i = tick["rev"]
                amount = fs[i]["amount"]
                if amount <= 110000:
                    entry = 1 + max(j for j in range(i) if fs[j]["amount"] > 110000)
                    history.append((i, entry))
                    if previous > 110000:
                        poll.append((i, i))
                previous = amount
            for mode, expected in (
                ("poll", poll),
                ("pollHistory", history),
                ("repair", [(i, e) for i, e in history if e in drops[2::3]]),
            ):
                self.assertEqual(
                    [
                        (r["rev"], r["entry"])
                        for r in d["checks"]
                        if r["cause"] == "timer" and r["mode"] == mode
                    ],
                    expected,
                )

    def test_verdict_precedence_and_actual_http_reads(self):
        for d in (trial.frozen(), *runs()):
            fs = d["frames"]
            jobs = {r["id"]: r for r in d["quotes"]}
            http = d["requests"]
            self.assertEqual(
                [r["rev"] for r in http if r["url"] == "/current"],
                [0] + [r["rev"] for r in d["timer"]],
            )
            self.assertEqual(
                Counter(r["rev"] for r in http if r["url"] == "/head"),
                Counter(r["latest"] for r in d["checks"]),
            )
            self.assertEqual(set(jobs), {r["id"] for r in d["checks"]})
            for r in d["checks"]:
                q = jobs[r["id"]]
                self.assertEqual((q["rev"], q["amount"]), (r["rev"], r["amount"]))
                self.assertLessEqual(q["returned"], r["done"])
                if q["amount"] != fs[r["rev"]]["amount"]:
                    reason = "changed"
                elif r["latest"] != r["rev"]:
                    reason = "superseded"
                elif not 0 <= r["gate"] - q["end"] <= 1000:
                    reason = "expired"
                else:
                    reason = "shown"
                self.assertEqual(r["reason"], reason)
                self.assertEqual(r["paint"] is not None, reason == "shown")
                if reason == "shown":
                    self.assertEqual(r["text"], f"OW-D · {q['amount']:,}원")
            pairs = [
                {r["rev"]: r["id"] for r in d["checks"] if r["mode"] == name}
                for name in ("html", "notice")
            ]
            self.assertEqual(pairs[0], pairs[1])

    def test_original_and_stress_reconstruction(self):
        d = trial.frozen()
        ref = oracle(d)
        self.assertEqual(trial.score(d), ref)
        self.assertEqual((ref["entries"], ref["ticks"], ref["physical"]), (24, 21, 36))
        self.assertEqual(
            [ref["modes"][k]["hits"] for k in ORDER], [6, 7, 24, 24, 16, 20]
        )
        self.assertEqual(ref["modes"]["notice"]["median"], 265.5)
        for raw in runs():
            result = stress.report(raw)
            self.assertEqual(result["summary"], oracle(raw))
            fs = raw["frames"]
            for gap in GAPS:
                selected = [
                    r
                    for r in raw["checks"]
                    if r["mode"] == "notice"
                    and fs[r["rev"] + 1]["target"] - fs[r["rev"]]["target"] == gap
                ]
                spans = [
                    fs[r["rev"] + 1]["begin"] - fs[r["rev"]]["end"] for r in selected
                ]
                self.assertEqual(len(spans), 5)
                got = result["groups"][str(gap)]
                self.assertEqual(got["actual"], [min(spans), median(spans), max(spans)])
                self.assertEqual(got["reasons"], Counter(r["reason"] for r in selected))
                self.assertEqual(
                    got["hits"],
                    sum(
                        r["paint"] is not None
                        and r["paint"] < fs[r["rev"] + 1]["begin"]
                        for r in selected
                    ),
                )

    def test_cold_warm_abba_including_late_observations(self):
        result = reuse.summarize(reuse.frozen())
        self.assertEqual(
            [x["worker"] for x in result], ["cold", "warm", "warm", "cold"]
        )
        self.assertEqual([x["physical"] for x in result], [32, 37, 37, 33])
        self.assertEqual(
            [x["hits"] for x in result],
            [
                [1, 1, 15, 13, 9, 9],
                [6, 5, 30, 30, 20, 21],
                [6, 5, 30, 30, 20, 21],
                [1, 1, 15, 14, 10, 10],
            ],
        )
        self.assertEqual([x["notice_ms"] for x in result], [250, 56, 54.5, 251.5])
        self.assertEqual([x["cart_ms"][1] for x in result], [209.5, 9, 9, 211])
        self.assertEqual([x["late"][3] for x in result], [6, 0, 0, 6])
        for r, d in zip(result, runs(), strict=True):
            ref = oracle(d)["modes"]
            self.assertEqual(r["late"], [ref[k]["late"] for k in ORDER])
            durations = [q["returned"] - q["start"] for q in d["quotes"]]
            margins = [
                d["frames"][x["rev"] + 1]["begin"] - x["paint"]
                for x in d["checks"]
                if x["mode"] == "notice" and x["paint"] is not None
            ]
            for key, samples in (("cart_ms", durations), ("remaining_ms", margins)):
                self.assertEqual(r[key], [min(samples), median(samples), max(samples)])
            self.assertEqual(sum(r["success"]), ref["notice"]["hits"])

    def test_late_means_exact_price_ended_even_inside_same_opportunity(self):
        data = trial.frozen()
        fs = data["frames"]
        r = next(
            x
            for x in data["checks"]
            if x["mode"] == "notice" and fs[x["rev"] + 1]["amount"] == 95000
        )
        for offset in (-1, 0, 1):
            r["paint"] = fs[r["rev"] + 1]["begin"] + offset
            view = trial.score(data)["modes"]["notice"]
            self.assertEqual(
                (view["hits"], view["late"]), (24, 0) if offset < 0 else (23, 1)
            )

    def test_quote_age_gate_and_suppressed_or_late_accounting(self):
        # A synthetic in-memory boundary case on a long, stable price revision.
        data = trial.frozen()
        r = next(x for x in data["checks"] if x["mode"] == "notice" and x["rev"] == 12)
        expiry = data["quotes"][r["id"] - 1]["end"] + 1000
        self.assertLess(expiry + 1, data["frames"][13]["begin"])
        r.update(gate=expiry, paint=expiry + 1)
        self.assertEqual(trial.score(data)["modes"]["notice"]["hits"], 24)
        r.update(gate=expiry + 1, paint=expiry + 2)
        with self.assertRaises(ValueError):
            trial.score(data)
        r.update(reason="expired", paint=None)
        r.pop("text")
        result = trial.score(data)["modes"]["notice"]
        self.assertEqual(
            (result["suppressed"], result["late"], result["missed"]), (1, 0, [12])
        )
        r.update(gate=expiry)
        with self.assertRaises(ValueError):
            trial.score(data)

    def test_shared_cart_does_not_create_a_second_success(self):
        # Duplicate a logical read with the same in-flight cart job and revision.
        data = trial.frozen()
        row = next(x for x in data["checks"] if x["mode"] == "notice")
        data["checks"].append(dict(row))
        for endpoint in ("/quote/1", "/head"):
            data["requests"].append(
                dict(next(x for x in data["requests"] if x["url"] == endpoint))
            )
        result = trial.score(data)
        self.assertEqual(result, oracle(data))
        self.assertEqual(result["physical"], 36)
        self.assertEqual(result["modes"]["notice"]["duplicates"], 1)
        self.assertEqual(result["modes"]["notice"]["hits"], 24)

    def test_raw_tampering(self):
        for field, value in (
            ("amount", 1),
            ("gate", 0),
            ("latest", 999),
            ("text", "invalid"),
            ("cause", "timer"),
            ("entry", 0),
        ):
            raw = trial.frozen()
            r = next(x for x in raw["checks"] if x["mode"] == "notice")
            r[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                trial.score(raw)
        for name in ("omitted", "requests", "events", "quotes"):
            raw = trial.frozen()
            raw[name].pop()
            with self.subTest(name=name), self.assertRaises(ValueError):
                trial.score(raw)
        d = stress.frozen()
        stale = next(x for x in d["checks"] if x["reason"] == "superseded")
        stale["latest"] = stale["rev"]
        with self.assertRaises(ValueError):
            stress.report(d)
        original = reuse.frozen()
        for action in ("sequence", "label", "binding", "clock"):
            seq = deepcopy(original)
            if action == "sequence":
                seq["runs"].reverse()
            elif action == "label":
                seq["runs"][1]["worker"] = "cold"
            elif action == "binding":
                seq["first"] = "unknown"
            else:
                seq["runs"][1]["start"] = seq["runs"][0]["start"]
            with self.subTest(action=action), self.assertRaises(ValueError):
                reuse.summarize(seq)
