"""Offline replay of the observed cart, message, DOM and frame evidence."""

import json
import re
import unittest
from collections import Counter
from hashlib import sha256
from html import unescape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "results/measured/gauge-store.json"
SCREEN = ROOT / "results/measured/gauge-screen.json"
PIN = "e304a993ddb200b6b88ec7b30559833af1324d44b658bed8e91c5fa41d12d9ff"
STORE_PIN = "2299a634f15ef04fca6e78a3faa15739f2f5f02040c2c499d982ea965de582fc"
ARMS = ("slots", "every", "sample", "memory", "table", "json")
ITEMS = tuple(f"X{i:02}" for i in range(48))
NAMES = (
    "plus",
    "minus",
    "zone",
    "class",
    "single",
    "patch",
    "across",
    "blend",
    "pack",
    "added",
    "route",
    "routeDrop",
)
LIMIT = 10000
WINDOW = 2400
SOURCE_FILES = (
    "research/gauge-screen-plan.ko.md",
    "results/measured/gauge-store.json",
    "optional/gauge_store.php",
    "optional/gauge_screen.php",
    "optional/gauge_screen.cjs",
    "optional/fold.cjs",
)


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate field")
    return obj


def eligible_indices(shop):
    # Solve the exact 10,000-won cutoffs directly. For instance the patch
    # leaves X42 at 10,001 and the extra 5 won in blend excludes X20.
    return {
        "plus": set(),
        "minus": {0},
        "zone": set(range(30)),
        "class": set(range(shop, 38, 2)),
        "single": {23 + shop},
        "patch": set(range(2, 42, 5)),
        "across": set(range(48)),
        "blend": set(range(20)),
        "pack": set(),
        "added": set(),
        "route": set(),
        "routeDrop": set(range(3, 48, 4)),
    }


def campaign(shop):
    names = NAMES[::-1] if shop else NAMES
    groups = eligible_indices(shop)
    first = {
        sku: next(n for n, name in enumerate(names) if i in groups[name])
        for i, sku in enumerate(ITEMS)
    }
    memory = {
        sku: next(
            n
            for n, name in enumerate(names)
            if name != "routeDrop" and i in groups[name]
        )
        for i, sku in enumerate(ITEMS)
    }
    # A drop for X00 or X01 first occurs in minus for A and blend for B.
    sample_time = names.index(("minus", "blend")[shop])
    selected = []
    for t in range(len(names)):
        selected.append(
            {
                "slots": list(ITEMS[t::12]),
                "every": [s for s in ITEMS if first[s] >= t],
                "sample": list(ITEMS) if t == sample_time else [],
                "memory": [s for s in ITEMS if memory[s] == t],
                "table": [s for s in ITEMS if first[s] == t],
                "json": [s for s in ITEMS if first[s] == t],
            }
        )
    return names, first, selected


def won(fragment, tag):
    (part,) = re.findall(f"<{tag}[^>]*>(.*?)</{tag}>", fragment, re.DOTALL)
    (amount,) = re.findall(
        r"[0-9]+(?:,[0-9]{3})*", unescape(re.sub("<[^>]*>", "", part))
    )
    return int(amount.replace(",", ""))


def transmitted(html, limits):
    # Payload bodies only. The harness passed input fields over local pipes.
    sizes = [len(html[s].encode("utf-8")) for s in ITEMS]
    for source in ("total", "api"):
        cells = (
            f"<tr><th>{sku}</th><td>{amount}</td></tr>"
            for sku, amount in zip(ITEMS, limits[source], strict=True)
        )
        sizes.append(len(("<table>" + "".join(cells) + "</table>").encode()))
    encoded = json.dumps(
        list(zip(ITEMS, limits["api"], strict=True)), separators=(",", ":")
    )
    return sizes + [len(encoded.encode())]


class GaugeScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = json.loads(STORE.read_bytes(), object_pairs_hook=unique)["shops"]
        cls.data = json.loads(SCREEN.read_bytes(), object_pairs_hook=unique)
        cls.shops = cls.data["shops"]

    def test_sources_scope_and_twelve_events_per_store(self):
        self.assertEqual(sha256(SCREEN.read_bytes()).hexdigest(), PIN)
        self.assertEqual(sha256(STORE.read_bytes()).hexdigest(), STORE_PIN)
        self.assertEqual(
            self.data["sources"],
            {
                Path(name).name: sha256((ROOT / name).read_bytes()).hexdigest()
                for name in SOURCE_FILES
            },
        )
        self.assertEqual(len(self.shops), 2)
        for j, shop in enumerate(self.shops):
            self.assertIs(shop["swap"], bool(j))
            self.assertEqual(shop["versions"], self.base[j]["versions"])
            self.assertEqual(shop["orders"], 0)
            self.assertEqual(tuple(c["scene"] for c in shop["cases"]), campaign(j)[0])
            self.assertEqual(list(shop["html"]), list(ITEMS))
            self.assertEqual(shop["browser"], self.shops[0]["browser"])
            for index, sku in enumerate(ITEMS):
                self.assertEqual(won(shop["html"][sku], "ins"), 9700 + index)
                self.assertEqual(won(shop["html"][sku], "del"), 11000)

    def test_eligibility_offline_caps_samples_and_encoded_sizes(self):
        for j, shop in enumerate(self.shops):
            baseline = self.base[j]["cases"]["same"]["api"]["rows"]["63122"]
            self.assertTrue(all(total > LIMIT for _, _, total in baseline.values()))
            for c in shop["cases"]:
                name = c["scene"]
                fixture = self.base[j]["cases"][name]
                expected = fixture["api"]["rows"]["63122"]
                self.assertEqual(tuple(c["truth"]), ITEMS)
                self.assertEqual(c["truth"], expected)
                self.assertEqual(c["samples"], {s: expected[s] for s in ITEMS[:2]})
                self.assertEqual(
                    {i for i, s in enumerate(ITEMS) if expected[s][2] <= LIMIT},
                    eligible_indices(j)[name],
                )
                caps = {}
                for kind in ("total", "api"):
                    block = fixture[kind]["rows"]["63122"]
                    caps[kind] = []
                    for sku in ITEMS:
                        total = block[sku][2]
                        cap = 10000 if total <= LIMIT else 10500
                        self.assertTrue(cap - 500 < total <= cap)
                        caps[kind].append(cap)
                self.assertEqual(c["caps"], caps)
                self.assertEqual(
                    c["requests"]["bytes"], transmitted(shop["html"], caps)
                )

    def test_first_opportunity_and_best_single_shared_turn(self):
        # Every registration is counted once regardless of later opportunities.
        # All 48 watches use the same turn within one store in this counterfactual.
        hist = [
            (0, 1, 29, 4, 0, 1, 13, 0, 0, 0, 0, 0),
            (12, 0, 0, 0, 15, 21, 0, 0, 0, 0, 0, 0),
        ]
        best = []
        best_ever = []
        for j, shop in enumerate(self.shops):
            discovery = {}
            moments = []
            for t, c in enumerate(shop["cases"]):
                live = {s for s, row in c["truth"].items() if row[2] <= LIMIT}
                moments.append(live)
                for s in live:
                    discovery.setdefault(s, t)
            self.assertEqual(discovery, campaign(j)[1])
            counts = Counter(discovery.values())
            self.assertEqual(tuple(counts[k] for k in range(12)), hist[j])
            winners = [t for t in range(12) if counts[t] == max(counts.values())]
            self.assertEqual(len(winners), 1)
            index = winners[0]
            best.append((index + 1, counts[index], len(moments[index])))
            any_turn = max(range(12), key=lambda t: len(moments[t]))
            best_ever.append((any_turn + 1, counts[any_turn], len(moments[any_turn])))
        self.assertEqual(best, [(3, 29, 30), (6, 21, 48)])
        self.assertEqual(sum(record[1] for record in best), 50)
        self.assertEqual(sum(record[2] for record in best), 78)
        # The best common turn for any hit is not necessarily best for first.
        self.assertEqual(best_ever, [(7, 13, 48), (6, 21, 48)])

    def test_charged_queries_and_actual_receiver_eligibility(self):
        costs = Counter()
        first = Counter()
        any_hit = Counter()
        for j, shop in enumerate(self.shops):
            _, when, chosen = campaign(j)
            seen = set()
            for turn, (c, want) in enumerate(zip(shop["cases"], chosen, strict=True)):
                self.assertEqual(tuple(c["requests"]["want"]), ARMS)
                self.assertEqual(c["requests"]["want"], want)
                self.assertEqual(set(c["checked"]), {k for k in want if want[k]})
                for arm, keys in want.items():
                    costs[arm] += len(keys)
                    if not keys:
                        continue
                    _, _, rows = c["checked"][arm]
                    self.assertEqual(list(rows), keys)
                    for sku, (shipping, fees, total) in rows.items():
                        self.assertEqual([shipping, fees, total], c["truth"][sku])
                        self.assertEqual(total, 9700 + int(sku[1:]) + shipping + fees)
                        if total <= LIMIT:
                            self.assertNotIn((arm, sku), seen)
                            seen.add((arm, sku))
                            first[arm] += turn == when[sku]
                            any_hit[arm] += 1
        self.assertEqual([costs[k] for k in ARMS], [96, 415, 96, 96, 96, 96])
        self.assertEqual([first[k] for k in ARMS], [8, 96, 16, 84, 96, 96])
        self.assertEqual([any_hit[k] for k in ARMS], [22, 96, 21, 96, 96, 96])

    def test_each_frame_is_after_its_quote_and_disappears_before_expiry(self):
        last = 0
        for shop in self.shops:
            displayed = set()
            for c in shop["cases"]:
                req = c["requests"]
                start = req["start"]
                asked = req["request"]
                screen = c["response"]["screen"]
                self.assertLess(last, start)
                self.assertLessEqual(start, asked)
                last = start + screen["last"]
                self.assertEqual((screen["late"], screen["remaining"]), (0, 0))
                self.assertTrue(
                    0 <= screen["first"] < screen["cleared"] < screen["last"]
                )
                self.assertTrue(WINDOW - 60 <= screen["cleared"] < WINDOW)
                self.assertGreaterEqual(screen["last"], WINDOW + 120)
                self.assertTrue(0 < screen["maxGap"] < WINDOW)
                self.assertLessEqual(
                    screen["last"], screen["frames"] * screen["maxGap"]
                )
                got = {}
                writes = {}
                arrivals = c["response"]["arrivals"]
                self.assertEqual([a for a, _, _ in arrivals], list(c["checked"]))
                previous = asked
                for a, arrival, count in arrivals:
                    opened, closed, rows = c["checked"][a]
                    self.assertTrue(asked <= opened < closed <= arrival <= last)
                    self.assertLessEqual(previous, arrival)
                    previous = arrival
                    approved = {
                        f"{a}.{sku}": f"{total:,}원"
                        for sku, (_, _, total) in rows.items()
                        if total <= LIMIT
                    }
                    self.assertEqual(count, len(approved))
                    got.update(
                        {
                            name: (value, arrival - start)
                            for name, value in approved.items()
                        }
                    )
                for label, value, t in screen["writes"]:
                    self.assertNotIn(label, writes)
                    expected, arrival = got[label]
                    self.assertEqual(value, expected)
                    self.assertTrue(arrival <= t < WINDOW - 60)
                    writes[label] = t
                self.assertEqual(set(writes), set(got))
                visible = set()
                for label, value, t, end, n in screen["runs"]:
                    self.assertNotIn(label, displayed)
                    displayed.add(label)
                    visible.add(label)
                    self.assertEqual(value, got[label][0])
                    self.assertTrue(writes[label] <= t <= end <= screen["cleared"])
                    self.assertTrue(screen["first"] <= t <= end < WINDOW)
                    self.assertTrue(0 < n <= screen["frames"])
                    self.assertLessEqual(end - t, (n - 1) * screen["maxGap"])
                self.assertEqual(visible, set(writes))

    def test_first_and_later_actual_alerts_at_least_500_ms(self):
        # Independently track when each watch becomes eligible using only
        # withheld totals. Derive alerts from frame intervals, not DOM writes.
        scores = []
        spans = []
        for shop in self.shops:
            prior = set()
            first = Counter()
            later = Counter()
            for c in shop["cases"]:
                live = {s for s, row in c["truth"].items() if row[2] <= LIMIT}
                screen = c["response"]["screen"]
                self.assertLess(screen["maxGap"], 500)
                for label, value, start, end, frames in screen["runs"]:
                    arm, sku = label.split(".")
                    self.assertIn(sku, live)
                    self.assertEqual(value, f"{c['truth'][sku][2]:,}원")
                    self.assertGreater(frames, 1)
                    self.assertTrue(0 <= start <= end < WINDOW)
                    self.assertGreaterEqual(end - start, 500)
                    spans.append(end - start)
                    bucket = later if sku in prior else first
                    bucket[arm] += 1
                prior.update(live)
            self.assertEqual(prior, set(ITEMS))
            scores.append([tuple(count[k] for k in ARMS) for count in (first, later)])
        self.assertEqual(
            scores,
            [
                [(4, 48, 1, 48, 48, 48), (10, 0, 0, 0, 0, 0)],
                [(4, 48, 15, 36, 48, 48), (4, 0, 5, 12, 0, 0)],
            ],
        )
        self.assertEqual((len(spans), min(spans), max(spans)), (427, 1650, 2116))

    def test_merchant_inputs_separate_from_private_and_withheld_queries(self):
        caps = Counter()
        samples = holdout = buyers = 0
        for j, shop in enumerate(self.shops):
            for c in shop["cases"]:
                samples += len(c["samples"])
                holdout += len(c["truth"])
                buyers += sum(len(body) for _, _, body in c["checked"].values())
                # Each underlying Gauge process computes both postcodes, even
                # though only a single postcode goes on the simulated wire.
                for method in c["caps"]:
                    groups = self.base[j]["cases"][c["scene"]][method]["rows"]
                    caps[method] += sum(len(block) for block in groups.values())
        self.assertEqual(caps, {"api": 2304, "total": 2304})
        self.assertEqual((samples, holdout, buyers), (48, 1152, 895))
