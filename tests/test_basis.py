"""Reconstruct both cold trials without using the publisher or its verifier."""

import json
import re
import unittest
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "results/measured/basis.json"
PREVIOUS = RAW.with_name("gauge-screen.json")
PIN = "862bb0f8ed0f7421d8a6d2be87583aad1106b154d29f1d562df0c3b9a42de314"
REFERENCE = "e304a993ddb200b6b88ec7b30559833af1324d44b658bed8e91c5fa41d12d9ff"
INPUTS = (
    "research/basis-plan.ko.md",
    "results/measured/gauge-screen.json",
    "optional/gauge_store.php",
    "optional/gauge_screen.php",
    "optional/basis.php",
    "optional/basis.cjs",
    "optional/fold.cjs",
    "tools/gauge_caps.cjs",
    "tools/basis_groups.cjs",
)
MODES = ("direct", "full", "group", "markup", "wide")
SKUS = [f"X{i:02}" for i in range(48)]
WINDOW = 3200
SCENES = [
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
]
EVEN = [
    9943,
    9949,
    9955,
    9962,
    9968,
    9974,
    9981,
    9987,
    9993,
    9999,
    10006,
    10012,
    10018,
    10025,
    10031,
    10037,
]


def unique(fields):
    obj = dict(fields)
    if len(obj) != len(fields):
        raise ValueError("duplicate field")
    return obj


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def price(s, scene, i):
    """Independent tariff calculation, including API-only changes in 63122."""
    shipping = {
        "plus": 302,
        "minus": 300,
        "zone": 271,
        "class": 263 if i % 2 == s else 301,
        "single": 266 if i == 23 + s else 301,
        "patch": 259 if i % 5 == 2 else 301,
        "across": 241,
        "blend": 276,
        "routeDrop": 241 if i % 4 == 3 else 301,
    }.get(scene, 301)
    fee = {
        "blend": 5,
        "pack": int(i % 3 == 1),
        "added": int(i % 4 == 1),
        "route": int(i % 4 == 3),
    }.get(scene, 0)
    return [shipping, fee, 9700 + i + shipping + fee]


def first_turns(s, limit):
    sequence = SCENES[::-1] if s else SCENES
    return {
        k: next(t for t, scene in enumerate(sequence) if price(s, scene, i)[2] <= limit)
        for i, k in enumerate(SKUS)
    }


def body_size(s, rev, path, at, end, rows):
    # Only length is observable. The issuance time lies between received and at,
    # both 13-digit millisecond timestamps, so either has the recorded width.
    tag = "gauge-krw-1"
    scope = ["AB"[s], "sale", "region"]
    cuts = EVEN if path == "wide" else [9999, 10000, 10001]
    values = [[k, sum(c < rows[k][2] for c in cuts)] for k in SKUS]
    if path == "markup":
        fields = [tag, *scope, ",".join(map(str, cuts)), str(rev), str(at), str(end)]
        cells = "".join(f"<tr><th>{k}</th><td>{ix}</td></tr>" for k, ix in values)
        body = (
            "<table><caption>"
            + " ".join(fields)
            + "</caption><tbody>"
            + cells
            + "</tbody></table>"
        )
    else:
        body = json.dumps(
            [tag, scope, cuts, rev, at, end, values], separators=(",", ":")
        )
    return len(body.encode())


class BasisTrials(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(RAW.read_bytes(), object_pairs_hook=unique)
        cls.shops = cls.data["shops"]
        cls.base = json.loads(PREVIOUS.read_bytes(), object_pairs_hook=unique)["shops"]

    def test_inputs_and_price_html(self):
        self.assertEqual(digest(RAW), PIN)
        self.assertEqual(digest(PREVIOUS), REFERENCE)
        self.assertEqual(
            self.data["sources"], {Path(p).name: digest(ROOT / p) for p in INPUTS}
        )
        self.assertEqual(len(self.shops), 2)
        for s, shop in enumerate(self.shops):
            prior = self.base[s]
            self.assertIs(shop["swap"], bool(s))
            self.assertEqual(shop["browser"], prior["browser"])
            self.assertEqual(shop["versions"], prior["versions"])
            self.assertEqual(shop["orders"], 0)
            self.assertEqual(
                [c["scene"] for c in shop["cases"]], SCENES[::-1] if s else SCENES
            )
            self.assertEqual(list(prior["html"]), SKUS)
            for i, k in enumerate(SKUS):
                for tag, amount in [("ins", 9700 + i), ("del", 11000)]:
                    parts = re.findall(f"<{tag} .*?</{tag}>", prior["html"][k])
                    self.assertEqual(len(parts), 1)
                    self.assertIn(f">{amount:,}<", parts[0])
            size = len("".join(prior["html"].values()).encode())
            self.assertEqual(size, 24912)
            for c in shop["cases"]:
                self.assertEqual(c["events"][0]["bytes"], size)

    def test_actual_seller_rows_and_expansion_by_fee_component(self):
        for s, shop in enumerate(self.shops):
            for t, c in enumerate(shop["cases"]):
                old = self.base[s]["cases"][t]
                name = c["scene"]
                self.assertEqual(old["scene"], name)
                rows = {k: price(s, name, i) for i, k in enumerate(SKUS)}
                self.assertEqual(rows, old["truth"])
                self.assertEqual(rows, c["calls"]["all"][2])
                heads = {}
                items = []
                for i, k in enumerate(SKUS):
                    ship, packing, _ = rows[k]
                    marker = ship != 301 and name in {
                        "class",
                        "single",
                        "patch",
                        "routeDrop",
                    }
                    items.append(
                        [
                            k,
                            9700 + i,
                            "S1" if marker else "S0",
                            "F1" if packing == 1 else "F0",
                        ]
                    )
                    heads.setdefault((ship, packing), k)
                self.assertEqual(c["items"], items)
                selected = c["calls"]["select"][2]
                self.assertEqual(list(selected), list(heads.values()))
                for k, unit, _, _ in items:
                    representative = heads[tuple(rows[k][:2])]
                    fee = selected[representative][2] - (9700 + int(representative[1:]))
                    self.assertEqual(unit + fee, rows[k][2])
                self.assertEqual(list(c["events"][0]["jobs"]["select"]), list(selected))

    def test_cart_charges_and_individual_campaigns(self):
        charges, batches = Counter(), Counter()
        for s, shop in enumerate(self.shops):
            first = first_turns(s, 10000)
            wide = first_turns(s, 9999)
            for t, c in enumerate(shop["cases"]):
                rows = self.base[s]["cases"][t]["truth"]
                todo = {
                    "all": SKUS,
                    "select": list(c["calls"]["select"][2]),
                    "direct": [k for k in SKUS if t <= first[k]],
                    "wide": [k for k in SKUS if t == wide[k]],
                }
                for key in ("group", "markup", "full"):
                    todo[key] = [k for k in SKUS if t == first[k]]
                expected = {k: v for k, v in todo.items() if v}
                self.assertEqual(set(c["calls"]), set(expected))
                for path, keys in expected.items():
                    actual = c["calls"][path][2]
                    self.assertEqual(list(actual), keys)
                    self.assertEqual(actual, {k: rows[k] for k in keys})
                    charges[path] += len(actual)
                    batches[path] += 1
        paths = (*MODES, "all", "select")
        self.assertEqual([charges[p] for p in paths], [415, 96, 96, 96, 96, 1152, 38])
        self.assertEqual([batches[p] for p in paths], [13, 8, 8, 8, 7, 24, 24])
        self.assertEqual(charges.total(), 1989)
        # One empty cart, destination update and add-item per charged row.
        self.assertEqual(3 * charges.total(), 5967)

    def test_temporal_dependencies_and_bodies(self):
        previous = 0
        sizes = Counter()
        for s, shop in enumerate(self.shops):
            for t, c in enumerate(shop["cases"]):
                start, end = c["start"], c["start"] + WINDOW
                self.assertEqual(
                    datetime.fromtimestamp(start / 1000, timezone.utc)
                    .date()
                    .isoformat(),
                    "2026-12-27",
                )
                self.assertTrue(
                    previous < start < c["at"] <= c["events"][0]["at"] < end
                )
                self.assertTrue(0 < c["elapsed"] <= (c["at"] - start + 1) * 1_000_000)
                previous = start + c["screen"]["last"]
                returns = c["events"][1:]
                self.assertEqual([e["path"] for e in returns], list(c["calls"]))
                trigger = {
                    None: ("all", "select", "direct"),
                    "all": ("full",),
                    "select": ("group", "markup", "wide"),
                }
                last = c["at"]
                for e in c["events"]:
                    path = e.get("path")
                    following = trigger.get(path, ())
                    wanted = {
                        name: list(c["calls"][name][2])
                        for name in following
                        if name in c["calls"]
                    }
                    self.assertEqual(e["jobs"], wanted)
                    if path:
                        a, b, _, elapsed = c["calls"][path]
                        self.assertTrue(a < b <= e["received"] <= e["at"] < end)
                        self.assertLessEqual(last, e["received"])
                        self.assertTrue(0 < elapsed <= (b - a + 1) * 1_000_000)
                        rows = self.base[s]["cases"][t]["truth"]
                        body = {
                            m: body_size(s, t + 1, m, e["received"], end, rows)
                            for m in following
                        }
                        self.assertEqual(e["sizes"], body)
                        sizes.update(body)
                    for name in wanted:
                        self.assertLessEqual(e["at"], c["calls"][name][0])
                    last = e["at"]
        self.assertEqual(
            sizes, {"full": 13638, "group": 13638, "markup": 38622, "wide": 16175}
        )

    def test_confirmed_writes_frames_and_first_opportunities(self):
        first, later = Counter(), Counter()
        spans = []
        visible = {m: [] for m in MODES}
        frames = 0
        for s, shop in enumerate(self.shops):
            shown = set()
            due = first_turns(s, 10000)
            for t, c in enumerate(shop["cases"]):
                screen = c["screen"]
                frames += screen["frames"]
                self.assertEqual((screen["late"], screen["remaining"]), (0, 0))
                self.assertTrue(0 <= screen["first"] < screen["cleared"])
                self.assertTrue(WINDOW - 60 <= screen["cleared"] < WINDOW)
                self.assertGreaterEqual(screen["last"], WINDOW + 120)
                self.assertTrue(0 < screen["maxGap"] < 500)
                self.assertLessEqual(
                    screen["last"], screen["maxGap"] * screen["frames"]
                )
                approved = {}
                for e in c["events"][1:]:
                    m = e["path"]
                    if m not in MODES:
                        continue
                    for sku, (_, _, price_paid) in c["calls"][m][2].items():
                        if price_paid <= 10000:
                            approved[f"{m}.{sku}"] = (f"{price_paid:,}원", e)
                writes = {}
                for label, amount, stamp in screen["writes"]:
                    value, event = approved[label]
                    self.assertEqual(value, amount)
                    self.assertTrue(
                        event["received"] <= stamp + c["start"] <= event["at"]
                    )
                    self.assertLess(stamp, WINDOW - 60)
                    writes[label] = stamp
                self.assertEqual(list(writes), list(approved))
                self.assertEqual(len(writes), len(screen["writes"]))
                self.assertEqual(len(writes), len(screen["runs"]))
                for label, amount, begin, end, n in screen["runs"]:
                    self.assertNotIn(label, shown)
                    shown.add(label)
                    self.assertEqual(approved[label][0], amount)
                    self.assertTrue(writes[label] <= begin <= end <= screen["cleared"])
                    self.assertGreaterEqual(begin, screen["first"])
                    self.assertTrue(1 < n <= screen["frames"])
                    self.assertLessEqual(end - begin, (n - 1) * screen["maxGap"])
                    self.assertGreaterEqual(end - begin, 500)
                    spans.append(end - begin)
                    mode, sku = label.split(".")
                    visible[mode].append(begin)
                    self.assertGreaterEqual(t, due[sku])
                    (first if t == due[sku] else later)[mode] += 1
            self.assertEqual(len(shown), 240)
        self.assertEqual([first[k] for k in MODES], [96, 96, 96, 96, 94])
        self.assertEqual(later, {"wide": 2})
        self.assertEqual(
            (frames, len(spans), min(spans), max(spans)), (4802, 480, 1701, 2401)
        )
        self.assertEqual(
            [(min(visible[m]), max(visible[m])) for m in MODES],
            [(728, 1329), (1161, 1427), (801, 1061), (789, 1078), (851, 1078)],
        )
