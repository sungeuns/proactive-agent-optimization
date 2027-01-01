"""Independent millisecond masks and browser event checks for two DropGate captures."""

import hashlib
import json
import random
import unittest
from bisect import bisect_right
from collections import Counter
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results/measured/catch-renew-dropgate.json"
FIRST = "560e43fb37fb2ba9b7b184800d1984f489e9928c8baaeb270b8bdf710b2c1b59"
PIN = "9d9ba1f7d884885ab3d6e0439547145a49d277b44e75179248fd31490a680a32"
MODES = [
    "price",
    "stock",
    "fast",
    "after",
    "early",
    "pause",
    "lag",
    "loss",
    "gap",
    "repair",
]
HIGH = (120000, 1, 0)
LOW = (105000, 1, 0)
EMPTY = (105000, 0, 0)
ROUTES = {
    "sold": (LOW, EMPTY),
    "feeHigh": (LOW, (105000, 1, 5001)),
    "feeEdge": (LOW, (105000, 1, 5000)),
    "cheaper": (LOW, (100000, 1, 0)),
    "unchanged": (LOW, LOW),
    "restock": (EMPTY, LOW),
    "waive": ((105000, 1, 6000), LOW),
    "raise": (LOW, HIGH),
}


def total(s):
    return s["price"] + s["fee"] if s["stock"] else None


def visible_value(s):
    value = total(s)
    return value if value and value <= 110000 else None


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def integrate(r):
    # Expand both timelines at integer-ms resolution instead of interval scoring.
    states = r["states"][1:]
    truth = {}
    for j, s in enumerate(states):
        end = states[j + 1]["begin"] if j + 1 < len(states) else r["stop"]
        truth.update(dict.fromkeys(range(s["end"], end), visible_value(s)))
    pixels = {}
    for j, frame in enumerate(r["samples"]):
        start = frame["at"]
        end = r["samples"][j + 1]["at"] if j + 1 < len(r["samples"]) else r["stop"]
        pixels.update(
            dict.fromkeys(range(start, min(start + 50, end)), frame["values"])
        )
    span = truth.keys() & pixels.keys()
    score = []
    for k in range(10):
        good = empty = wrong = extra = 0
        for t in span:
            want = truth[t]
            actual = pixels[t][k]
            if want is None:
                extra += int(actual is not None)
            elif actual == want:
                good += 1
            elif actual is None:
                empty += 1
            else:
                wrong += 1
        score.append((good, empty, wrong, extra))
    return (len(truth), len(span), sum(truth[t] is not None for t in span), score)


def transitions(r, mode):
    changes = []
    for sent in r["events"]:
        v = sent["version"]
        s = r["states"][v]
        last = r["states"][v - 1]
        if sent["op"] == "start":
            if mode == "early":
                changes.append((sent["at"], None))
        elif sent["op"] == "pending":
            if mode in ("pause", "gap", "repair", "lag"):
                changes.append((sent["deferred" if mode == "lag" else "at"], None))
        elif not (s["omit"] and mode in ("gap", "repair", "loss")):
            if (
                mode in ("stock", "price", "fast")
                and s["price"] == last["price"]
                and (mode != "stock" or s["stock"] == last["stock"])
            ):
                continue
            changes.append((sent["deferred" if mode == "lag" else "at"], None))
    for c in r["checks"]:
        if c["mode"] == mode and c["result"] != "superseded":
            q = r["quotes"][c["id"] - 1]
            value = (q["amount"], q["end"] + 1000) if c["result"] == "show" else None
            changes.append((c["done"], value))
    changes.sort(key=lambda pair: pair[0])
    return changes


def differences(r, mode):
    k = MODES.index(mode)
    events = transitions(r, mode)
    times = [a for a, _ in events]
    for item in r["samples"]:
        t = item["at"]
        i = bisect_right(times, t) - 1
        val = events[i][1] if i >= 0 else None
        want = val[0] if val and t < val[1] else None
        actual = item["values"][k]
        if actual != want:
            j = bisect_right(times, t - 1) - 1
            pre = events[j][1] if j >= 0 else None
            previous = pre[0] if pre and t - 1 < pre[1] else None
            yield (t - times[i], actual, previous)


class Screen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(DATA.read_bytes())
        cls.runs = cls.doc["runs"]

    def test_pins(self):
        self.assertEqual(hashlib.sha256(DATA.read_bytes()).hexdigest(), PIN)
        first = encode(self.doc | {"runs": self.runs[:1]}) + b"\n"
        self.assertEqual(hashlib.sha256(first).hexdigest(), FIRST)
        self.assertEqual([r["shop"] for r in self.runs], [1, 2])

    def test_sequence(self):
        leads = (15, 40, 75)
        plan = [(name, t) for name in ROUTES for t in leads]
        random.Random(34811).shuffle(plan)
        for r in self.runs:
            self.assertEqual((r["cap"], r["errors"], r["modes"]), (110000, [], MODES))
            states = r["states"]
            self.assertEqual(
                (len(states), len(r["events"]), len(r["sent"])), (97, 288, 288)
            )
            lost = []
            for v, s in enumerate(states[1:], 1):
                i, j = divmod(v - 1, 4)
                name, t = plan[i]
                self.assertEqual(
                    (s["version"], s["block"], s["scene"], s["lead"]),
                    (v, i + 1, name, t),
                )
                self.assertEqual(s["stage"], ("start", "change", "recover", "close")[j])
                self.assertEqual(s["hold"], (375, 520, 380, 170)[j])
                self.assertEqual(s["omit"], leads[j] == t if j < 3 else False)
                if s["omit"]:
                    lost.append(v)
                self.assertEqual(
                    (s["price"], s["stock"], s["fee"]), (*ROUTES[name], LOW, HIGH)[j]
                )
                self.assertIn(f"&#8361;</span>{s['price']:,}</bdi>", s["html"])
                stamps = [
                    s[k]
                    for k in ("start", "pending", "notice", "begin", "end", "returned")
                ]
                self.assertEqual(stamps, sorted(stamps))
                self.assertIn(s["begin"] - s["pending"] - t, (0, 1))
                self.assertLessEqual(
                    s["returned"] + s["hold"],
                    states[v + 1]["start"] if v < 96 else r["stop"],
                )
                for n, (op, stamp) in enumerate(
                    zip(
                        ("start", "pending", "save"),
                        ("start", "notice", "returned"),
                        strict=True,
                    ),
                    3 * v - 3,
                ):
                    a, b = r["sent"][n], r["events"][n]
                    self.assertEqual(
                        (a["version"], a["op"], b["version"], b["op"]), (v, op, v, op)
                    )
                    self.assertTrue(s[stamp] <= a["at"] <= b["at"])
                    if op != "start":
                        self.assertGreaterEqual(b["deferred"] - b["at"], 75)
                    body = {"op": op, "version": v}
                    if op == "save":
                        body.update({k: s[k] for k in ("stock", "html", "omit")})
                    self.assertEqual(a["bytes"], len(encode(body)) + 8)
            self.assertEqual(lost, r["omitted"])
            plan.reverse()

    def test_grouped_carts(self):
        for r in self.runs:
            checks = r["checks"]
            quotes = r["quotes"]
            req = [a for a in r["requests"] if a["url"] == "/cart"]
            self.assertEqual(
                Counter(a["id"] for a in req), Counter(c["id"] for c in checks)
            )
            self.assertEqual(
                len(r["heads"]), sum(a["url"] == "/current" for a in r["requests"])
            )
            for a in req:
                self.assertEqual(
                    quotes[a["id"] - 1]["key"], f"{a['version']}/{int(a['pending'])}"
                )
            for i, q in enumerate(quotes, 1):
                self.assertEqual(q["id"], i)
                ts = [q[k] for k in ("asked", "start", "begin", "end", "returned")]
                self.assertEqual(ts, sorted(ts))
                self.assertEqual(q["status"], 201 if q["amount"] else 400)
                # Adjacent half-open intervals may touch at a single timestamp.
                overlap = any(
                    s["begin"] < q["end"] and s["end"] > q["begin"] for s in r["states"]
                )
                self.assertEqual(q["version"] is None, overlap)
                if not overlap:
                    version = max(
                        s["version"] for s in r["states"] if s["end"] <= q["begin"]
                    )
                    self.assertEqual(q["version"], version)
                    self.assertEqual(q["amount"], total(r["states"][version]))
            for c in checks:
                q = quotes[c["id"] - 1]
                self.assertLessEqual(q["returned"], c["done"])
                if c["reason"] == "commit":
                    ev = r["events"][3 * c["version"] - 1]
                    self.assertGreaterEqual(
                        c["at"], ev["deferred" if c["mode"] == "lag" else "at"]
                    )
                if c["result"] == "superseded":
                    continue
                if (
                    q["version"] is None
                    or q["version"] < c["version"]
                    or not 0 <= c["done"] - q["end"] < 1000
                ):
                    expected = "uncertain"
                elif q["amount"] is None:
                    expected = "empty"
                else:
                    expected = "show" if q["amount"] <= 110000 else "high"
                self.assertEqual(c["result"], expected)
        self.assertEqual(
            sum(q["version"] is None for r in self.runs for q in r["quotes"]), 27
        )

    def test_repair_and_shared_cost(self):
        for r, expected in zip(
            self.runs, [(1336, 629, 289), (1334, 628, 284)], strict=True
        ):
            self.assertEqual(
                tuple(len(r[key]) for key in ("checks", "quotes", "heads")), expected
            )
            heads = [a for a in r["requests"] if a["url"] == "/current"]
            for req, res in zip(heads, r["heads"], strict=True):
                self.assertTrue(res["at"] <= req["at"] <= res["read"])
                for key in ("pending", "version"):
                    self.assertEqual(req[key], res[key])
            for mode in MODES:
                jobs = [c for c in r["checks"] if c["mode"] == mode]
                self.assertEqual(
                    sorted(c["attempt"] for c in jobs), list(range(1, len(jobs) + 1))
                )
                saves = {c["version"] for c in jobs if c["reason"] == "commit"}
                repair = {c["version"] for c in jobs if c["reason"] == "head"}
                desired = set()
                for prev, now in pairwise(r["states"]):
                    if (mode == "stock" and not now["stock"]) or now["price"] > 110000:
                        continue
                    if (
                        mode in ("price", "fast", "stock")
                        and now["html"] == prev["html"]
                        and (mode != "stock" or now["stock"] == prev["stock"])
                    ):
                        continue
                    desired.add(now["version"])
                lost = desired.intersection(r["omitted"])
                self.assertEqual(
                    saves,
                    desired - lost if mode in ("loss", "gap", "repair") else desired,
                )
                self.assertEqual(repair, lost if mode == "repair" else set())

    def test_rendered(self):
        for r, ties in zip(self.runs, (32, 38), strict=True):
            diffs = [d for m in MODES for d in differences(r, m)]
            self.assertEqual(len(diffs), ties)
            # Millisecond stamps cannot order two actions in the same tick.
            for delta, actual, before in diffs:
                self.assertEqual((delta, actual), (0, before))
            for a, b in pairwise(r["samples"]):
                self.assertTrue(0 < b["at"] - a["at"] <= 50)
                self.assertEqual(len(a["values"]), 10)

    def test_exclusions(self):
        s = {"price": 105000, "stock": 1, "fee": 0, "end": 100}
        r = {
            "states": [{}, s, s | {"begin": 175, "end": 200, "fee": 5001}],
            "samples": [{"at": t, "values": [105000] * 10} for t in (100, 221)],
            "stop": 300,
        }
        self.assertEqual(integrate(r), (175, 100, 50, [(50, 0, 0, 50)] * 10))

    def test_totals(self):
        scores = []
        for r, expected in zip(
            self.runs, [(56394, 36608), (55558, 36252)], strict=True
        ):
            span, sampled, eligible, score = integrate(r)
            self.assertEqual(span, sampled)
            self.assertEqual((sampled, eligible), expected)
            writes = sum(s["end"] - s["begin"] for s in r["states"][2:])
            self.assertEqual(span + writes, r["stop"] - r["states"][1]["end"])
            scores.append(score)
        combined = [
            tuple(map(sum, zip(a, b, strict=True)))
            for a, b in zip(*scores, strict=True)
        ]
        self.assertEqual(
            combined,
            [
                (52252, 14980, 5628, 6097),
                (57992, 9240, 5628, 3888),
                (67045, 4738, 1077, 1524),
                (68631, 3735, 494, 1441),
                (45105, 27755, 0, 0),
                (64258, 8602, 0, 0),
                (60527, 11524, 809, 1970),
                (54362, 14919, 3579, 3993),
                (42319, 30541, 0, 0),
                (59525, 13335, 0, 0),
            ],
        )
