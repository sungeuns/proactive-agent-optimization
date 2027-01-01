"""Independent check of the fixed RuleRelay timing capture. No service or browser."""

import csv
import io
import json
import re
import unittest
from pathlib import Path

from optional.catch_renew_rulerelay import frozen

SOURCE = Path(__file__).resolve().parents[1] / "results/measured"
# Absolute offsets from registration's next second, end exclusive.
ORIGINAL = {
    0: (2, 3, 10, 2),
    1: (11, 17, 6, 2),
    2: (24, 27, 8, 2),
    3: (32, 34, 9, 2),
    4: (43, 46, 12, 2),
    7: (74, 77, 3, 2),
    8: (82, 85, 10, 2),
    9: (91, 94, 12, 2),
    10: (103, 108, 7, 2),
    12: (122, 126, 4, 2),
    13: (131, 133, 5, 2),
}
EDITS = {
    21: (22, 24, 8, 2),
    31: (36, 38, 9, 2),
    41: None,
    52: (54, 55, 11, 2),
    63: (63, 65, 7, 2),
    72: (74, 77, 9, 2),
    81: (82, 85, 10, 3),
    92: (91, 97, 12, 2),
    104: (103, 105, 7, 2),
    111: (112, 114, 15, 2),
    124: (122, 126, 8, 2),
    132: None,
    144: (144, 149, 14, 2),
}
POLL = {f"poll{i}" for i in range(5)}
CHANNELS = {"first", "saved", "periodic", "all", "loss", "hold", "relay", "text"}
CAP = 280000


def extract_cart(raw):
    if raw.startswith("{"):
        doc = json.loads(raw)
        q = doc["quote"]
        return doc["at"], doc["until"], q["basket_minor"], q["lines"]
    at, until = re.search(r"From (\d+) until (\d+)", raw).groups()
    total = re.search(r"Total (\d+) KRW", raw)[1]
    lines = [
        [sku, int(q), int(amount)]
        for sku, q, amount in re.findall(
            r"<tr><td>([AB])</td><td>(\d+)</td><td>\d+</td><td>(\d+)</td></tr>", raw
        )
    ]
    return int(at), int(until), int(total), lines


def accepted(t):
    if t == -1:
        return CHANNELS
    arms = {"all"}
    if t % 5 == 0:
        arms.add("periodic")
    if t not in (111, 144):
        arms.add("loss")
        if t in EDITS:
            arms.add("saved")
        if t not in range(49, 61) and t not in range(99, 116):
            arms.update(("hold", "relay", "text"))
    return arms


def encoded_size(packet, html):
    if not html:
        return len(json.dumps(packet, separators=(",", ":")).encode())
    rows = "".join(f"<p>{a} / {b}</p>" for a, b in packet["windows"])
    details = " / ".join(str(packet[k]) for k in ("issued", "until", "changed"))
    return len(f"<article><h1>Demo</h1><p>{details}</p>{rows}</article>".encode())


class RuleRelayTimingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = frozen()
        cls.records = cls.raw["records"]
        cls.base = cls.raw["base"]

    def test_native_timeline_and_public_projection(self):
        plan = ORIGINAL.copy()
        disabled = set()
        previous = None
        changed = None
        edits = []
        same_times = []
        checks = 0
        self.assertEqual([r["t"] for r in self.records], list(range(-1, 150)))
        for r in self.records:
            t = r["t"]
            self.assertNotIn("rows", r)
            self.assertEqual(r["signal"] is not None, t in EDITS)
            if t in EDITS:
                if EDITS[t] is None:
                    disabled.add(t // 10)
                else:
                    plan[t // 10] = EDITS[t]
            if t != -1 and t % 5 and t not in EDITS:
                self.assertIsNone(r["packet"])
                self.assertIsNone(r["native"])
                continue
            checks += 1
            native = r["native"]
            self.assertEqual(native["product"], 10)
            self.assertLessEqual(r["begin"], native["at"])
            self.assertLessEqual(native["at"], native["sent"])
            self.assertLessEqual(native["sent"], r["now"])
            rows = list(csv.DictReader(io.StringIO(native["csv"])))
            self.assertEqual(len(rows), 3 + len(plan))
            self.assertTrue(all(row["enabled"] == "0" for row in rows[:3]))
            terms = []
            seen = {}
            for row in rows[3:]:
                i = int(row["title"].removeprefix("Local "))
                self.assertNotIn(i, seen)
                self.assertEqual(row["enabled"], str(int(i not in disabled)))
                self.assertEqual(row["deleted"], "0")
                self.assertEqual(row["discount_type"], "wdr_bulk_discount")
                (product,) = json.loads(row["filters"])
                self.assertEqual(
                    (product["type"], product["method"], product["value"]),
                    ("products", "in_list", [10]),
                )
                bulk = json.loads(row["bulk_adjustments"])
                (bracket,) = bulk["ranges"]
                self.assertEqual(
                    (bulk["operator"], bracket["type"]), ("product", "percentage")
                )
                self.assertEqual(bracket["from"], bracket["to"])
                qty, pct = bracket["from"], bracket["value"]
                start = int(row["date_from"]) - 32400
                end = int(row["date_to"]) - 32400 + 1
                seen[i] = (start - self.base // 1000, end - self.base // 1000, pct, qty)
                if row["enabled"] == "1" and qty == 2:
                    terms.append((start * 1000, end * 1000, pct))
            self.assertEqual(seen, plan)
            terms.sort()
            windows = [list(span[:2]) for span in terms]
            if terms != previous:
                edits.append(t)
                changed = native["at"]
                if previous and [list(span[:2]) for span in previous] == windows:
                    same_times.append(t)
            self.assertEqual(
                r["packet"],
                {
                    "channel": "Demo",
                    "issued": native["at"],
                    "until": native["at"] + 6000,
                    "changed": changed,
                    "windows": windows,
                },
            )
            previous = terms
        self.assertEqual(checks, 44)
        self.assertEqual(edits, [-1, *EDITS])
        self.assertEqual(same_times, [72, 124])

    def test_received_packets_timer_hints_and_loss(self):
        last = None
        packets = {k: [] for k in POLL | CHANNELS}
        retained = []
        for r in self.records:
            t, now = r["t"], r["now"]
            arriving = accepted(t) if r["packet"] else set()
            for k in arriving:
                packets[k].append(r["packet"])
            received = "relay" in arriving
            if received:
                last = r["packet"]
                retained.append(t)
            state = r["status"]
            self.assertEqual(state["text"], state["relay"])
            live = now < last["until"]
            future = [at for window in last["windows"] for at in window if at > now]
            for agent in ("relay", "hold", "text"):
                observed = state[agent]
                self.assertEqual(observed["status"], "replace" if received else "timer")
                self.assertEqual(observed["stale"], not live)
                if live or agent == "hold":
                    times = [*future, last["until"]] if live else future
                    self.assertEqual(observed["next"], min(times, default=None))
                if observed["why"] == "gap":
                    self.assertFalse(live)
                    self.assertNotEqual(agent, "hold")
            self.assertEqual(r["chosen"].get("relay"), r["chosen"].get("text"))
        self.assertTrue({111, 144}.isdisjoint(retained))
        self.assertTrue({45, 63, 95, 120, 145}.issubset(retained))
        self.assertTrue(
            set(retained).isdisjoint(set(range(49, 61)) | set(range(99, 116)))
        )
        for name, inputs in packets.items():
            self.assertEqual(
                self.raw["cost"][name],
                [len(inputs), sum(encoded_size(p, name == "text") for p in inputs)],
            )

    def test_same_truth_as_feedbridge_and_exact_foreground(self):
        first = json.loads((SOURCE / "catch-renew-feedbridge.json").read_bytes())
        self.assertEqual(self.raw["plugin"], first["plugin"])
        previous = {}
        visits = {name: [] for name in POLL | CHANNELS}
        displays = {name: [] for name in visits}
        intervals = {}
        entered = None
        for reference, r in zip(first["records"], self.records, strict=True):
            t = r["t"]
            self.assertEqual(reference["tick"], t)
            self.assertEqual(r["page"], reference["page"])
            at, until, total, lines = extract_cart(r["quote"])
            self.assertEqual((total, lines), extract_cart(reference["quote"])[2:])
            self.assertEqual(lines, [["A", 2, total - 97000], ["B", 1, 97000]])
            self.assertEqual(until - at, 60000)
            if total <= CAP:
                if entered is None:
                    entered = t
                intervals[entered] = t + 1
            else:
                entered = None
            start = self.base + t * 1000
            points = [
                start,
                r["begin"],
                r["now"],
                at,
                r["receive"],
                r["view"]["stamp"],
                r["ack"],
            ]
            self.assertEqual(points, sorted(points))
            self.assertEqual(r["view"]["foreground"], "visible")
            expected = {}
            for name in r["chosen"]:
                visits[name].append(t)
                if name in previous:
                    old, expires = previous[name]
                    if r["receive"] < expires and total <= CAP < old:
                        expected[name] = total
                previous[name] = (total, until)
            self.assertEqual(r["show"], expected)
            self.assertEqual(r["view"]["seen"], expected)
            for name in expected:
                self.assertIsNotNone(entered)
                self.assertNotIn(entered, [e for e, _ in displays[name]])
                displays[name].append((entered, r["ack"]))
        self.assertEqual(
            list(intervals), [2, 11, 22, 36, 54, 63, 74, 91, 103, 112, 124, 131, 144]
        )
        for name, events in displays.items():
            self.assertEqual(visits[name][0], -1)
            self.assertLessEqual(len(visits[name]) - 1, 30)
            if name in POLL:
                self.assertEqual(visits[name][1:], list(range(int(name[-1]), 150, 5)))
            for event, ack in events:
                self.assertLess(ack, self.base + 1000 * intervals[event])
        self.assertEqual(displays["relay"], displays["text"])

    def test_budget_and_repair_from_only_what_each_agent_received(self):
        # Use the arriving sequence only. The hidden end times are not a wake-up signal.
        for agent in CHANNELS:
            retry = agent in ("relay", "text")
            held = None
            active = []
            due = None
            was_stale = False
            reads = 0
            for row in self.records:
                t, now = row["t"], row["now"]
                old = held
                if row["packet"] and agent in accepted(t):
                    held = row["packet"]
                stale = now >= held["until"]
                current = [pair for pair in held["windows"] if pair[0] <= now < pair[1]]
                reason = None
                if t == -1:
                    reason = "register"
                elif active != current:
                    reason = "boundary"
                elif current and old["changed"] != held["changed"]:
                    reason = "change"
                elif retry and was_stale and not stale:
                    reason = "resume"
                elif retry and stale and (due is None or now >= due):
                    reason = "gap"
                if not stale:
                    due = None
                elif retry and reason:
                    due = now + 2000
                if retry:
                    deadlines = [n for p in held["windows"] for n in p if n > now]
                    deadlines.append(due if stale else held["until"])
                    self.assertEqual(row["status"][agent]["next"], min(deadlines))
                if agent in row["status"]:
                    self.assertEqual(row["status"][agent]["why"], reason, (agent, t))
                self.assertEqual(
                    row["chosen"].get(agent), reason if reads < 30 else None, (agent, t)
                )
                if reason and t != -1 and reads < 30:
                    reads += 1
                active = current
                was_stale = stale

    def test_repair_tradeoff_in_this_run(self):
        # Match by entry time: a display at 113 seconds belongs to the 112-second offer.
        seen = {k: set() for k in POLL | CHANNELS}
        reads = {k: [] for k in seen}
        entry = None
        for row in self.records:
            t = row["t"]
            if extract_cart(row["quote"])[2] > CAP:
                entry = None
            elif entry is None:
                entry = t
            for name in row["view"]["seen"]:
                seen[name].add(entry)
            if t >= 0:
                for name in row["chosen"]:
                    reads[name].append(t)
        results = {k: (len(seen[k]), len(reads[k])) for k in CHANNELS}
        self.assertEqual(
            results,
            {
                "all": (13, 29),
                "first": (5, 22),
                "saved": (11, 25),
                "periodic": (9, 30),
                "loss": (12, 27),
                "hold": (11, 24),
                "relay": (10, 30),
                "text": (10, 30),
            },
        )
        self.assertEqual(seen["relay"] - seen["hold"], {54, 112})
        self.assertEqual(seen["hold"] - seen["relay"], {124, 131, 144})
        self.assertEqual(reads["relay"][-1], 122)
        at124 = self.records[125]
        self.assertEqual(at124["status"]["relay"]["why"], "change")
        self.assertNotIn("relay", at124["chosen"])
        self.assertEqual(at124["chosen"]["hold"], "change")
