"""Independent audit of the isolated Stow displays, using only saved records."""

import json
import re
import unittest
from collections import Counter
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results/measured/stow-screen.json"
REF = DATA.with_name("gauge-screen.json")
FROZEN = "941309392ef2456772fa08f6c700062980202842006587822430e5778fdbd5e3"
REFERENCE = "e304a993ddb200b6b88ec7b30559833af1324d44b658bed8e91c5fa41d12d9ff"
SOURCES = (
    "research/stow-plan.ko.md",
    "research/stow-classes-plan.ko.md",
    "optional/stow_store.php",
    "optional/gauge_store.php",
    "results/measured/gauge-screen.json",
    "research/stow-screen-plan.ko.md",
    "optional/stow_screen.cjs",
    "optional/stow_store.py",
    "optional/fold.cjs",
    "tools/stow.cjs",
    "tools/rebound_drop.cjs",
)
ITEMS = {f"X{i:02d}": 9700 + i for i in range(48)}
ARMS = ("unit", "table", "fresh", "ready")
PRICE = 10000
WINDOW = 4000
SINGLE = [["cart", 200], ["cart/update-customer", 200], ["cart/add-item", 201]]
COLD = [["cart", 200], ["batch", 207]]
WARM = [["batch", 207]]
CALLS = {"unit": SINGLE, "table": SINGLE, "fresh": COLD, "ready": WARM}


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Repeated field")
    return data


def size(value):
    return len(json.dumps(value, separators=(",", ":")).encode())


def broadcast(cases):
    """Union of first two eligible dates at all relevant caps, below the anchor."""
    allowed = set()
    for sku, unit in ITEMS.items():
        prices = [c["truth"][sku][2] for c in cases]
        for cap in range(min(prices), unit + 301):
            eligible = [(t, sku) for t, p in enumerate(prices) if p <= cap]
            allowed.update(eligible[:2])
    return allowed


class StowScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(DATA.read_bytes(), object_pairs_hook=unique)
        cls.shops = cls.raw["shops"]
        cls.gauge = json.loads(REF.read_bytes(), object_pairs_hook=unique)["shops"]

    def test_inputs(self):
        self.assertEqual(sha(DATA), FROZEN)
        self.assertEqual(sha(REF), REFERENCE)
        self.assertEqual(
            self.raw["sources"], {Path(k).name: sha(ROOT / k) for k in SOURCES}
        )
        self.assertEqual(len(self.shops), 2)
        prior = 0
        for j, (shop, ref) in enumerate(zip(self.shops, self.gauge, strict=True)):
            self.assertIs(shop["swap"], bool(j))
            self.assertEqual(shop["versions"], ref["versions"])
            self.assertEqual(shop["browser"], ref["browser"])
            self.assertEqual(shop["orders"], 0)
            self.assertEqual(shop["html"], ref["html"])
            self.assertEqual(list(shop["html"]), list(ITEMS))
            for sku, html in shop["html"].items():
                parts = re.findall(r"<ins[^>]*>.*?<bdi>([0-9,]+)<", html)
                self.assertEqual(parts, [f"{ITEMS[sku]:,}"])
            self.assertEqual(len(shop["cases"]), 12)
            for c, old in zip(shop["cases"], ref["cases"], strict=True):
                self.assertEqual(c["scene"], old["scene"])
                start = c["start"]
                a, b, rows = c["seller"]
                self.assertTrue(
                    prior < start <= a < b <= c["request"]["at"] < start + WINDOW - 60
                )
                prior = start + c["screen"]["last"]
                self.singletons(rows, list(ITEMS), old["truth"], COLD)

    def singletons(self, rows, keys, answers, calls):
        for r, key in zip(rows, keys, strict=True):
            self.assertEqual(r["units"], {key: ITEMS[key]})
            self.assertEqual([r["ship"], r["fees"], r["total"]], answers[key])
            self.assertEqual(r["total"], ITEMS[key] + r["ship"] + r["fees"])
            self.assertEqual(r["rate"], "flat_rate")
            self.assertEqual(r["changes"], 2)
            self.assertEqual([x[:2] for x in r["calls"]], calls)
            self.assertTrue(all(n > 0 for _, _, n in r["calls"]))
            self.assertGreater(r["ns"], 0)

    def test_preexisting_anchors_and_explicit_single_sku_groups(self):
        keys = list(ITEMS)
        answers = {k: [301, 0, v + 301] for k, v in ITEMS.items()}
        snapshot = {
            "issuer": "lab",
            "zone": "63122",
            "currency": "KRW",
            "revision": 1,
            "from": 100,
            "until": 200,
            "kind": "solo",
            "quantity": 1,
            "items": [
                {
                    "sku": k,
                    "unit": v,
                    "shipping": 301,
                    "fees": 0,
                    "total": v + 301,
                    "stock": True,
                }
                for k, v in ITEMS.items()
            ],
        }
        self.assertEqual(size(snapshot), 3817)
        for shop in self.shops:
            initial = shop["initial"]
            self.singletons(initial["seller"], keys, answers, COLD)
            self.singletons(initial["check"], keys, answers, SINGLE)
            self.assertEqual(
                initial["accepted"],
                {
                    "approved": {
                        "watch": keys,
                        "now": [],
                        "denied": [],
                        "fallback": [],
                    },
                    "batches": [keys[:16], keys[16:32], keys[32:]],
                    "bytes": size(snapshot),
                },
            )

    def test_identical_notices_and_wire_sizes(self):
        rows = json_bytes = table_bytes = 0
        for j, shop in enumerate(self.shops):
            old = self.gauge[j]["cases"]
            dates = broadcast(old)
            self.assertEqual(len(dates), [191, 144][j])
            for t, c in enumerate(shop["cases"]):
                sent = [[k, old[t]["truth"][k][2]] for k in ITEMS if (t, k) in dates]
                self.assertEqual(c["request"]["issued"], sent)
                html = (
                    "<table><tbody>"
                    + "".join(f"<tr><th>{k}</th><td>{p}</td></tr>" for k, p in sent)
                    + "</tbody></table>"
                )
                self.assertEqual(
                    c["request"]["bytes"],
                    {"json": size(sent), "table": len(html.encode())},
                )
                rows += len(sent)
                json_bytes += size(sent)
                table_bytes += len(html.encode())
        self.assertEqual((rows, json_bytes, table_bytes), (335, 4502, 12223))

    def test_one_personal_check_each_and_actual_route_costs(self):
        calls, changes, requests, sizes = Counter(), Counter(), Counter(), Counter()
        for j, shop in enumerate(self.shops):
            archive = self.gauge[j]["cases"]
            due = {
                k: next(i for i, c in enumerate(archive) if c["truth"][k][2] <= PRICE)
                for k in ITEMS
            }
            seen = set()
            for turn, c in enumerate(shop["cases"]):
                exact = [k for k in ITEMS if due[k] == turn]
                unit = [k for k, p in ITEMS.items() if turn == 0 and p <= PRICE]
                jobs = {k: v for k in ARMS if (v := unit if k == "unit" else exact)}
                self.assertEqual(c["request"]["jobs"], jobs)
                self.assertEqual(set(c["checks"]), set(jobs))
                self.assertEqual(list(c["checks"]), [r[0] for r in c["receipts"]])
                prev = c["request"]["at"]
                gold = archive[turn]["truth"]
                for mode, stamp, n in c["receipts"]:
                    a, b, rows = c["checks"][mode]
                    self.assertTrue(
                        c["request"]["at"] <= a < b <= stamp < c["start"] + WINDOW - 60
                    )
                    self.assertLessEqual(prev, stamp)
                    prev = stamp
                    self.singletons(rows, jobs[mode], gold, CALLS[mode])
                    self.assertEqual(n, sum(gold[k][2] <= PRICE for k in jobs[mode]))
                    for key, row in zip(jobs[mode], rows, strict=True):
                        self.assertNotIn((mode, key), seen)
                        seen.add((mode, key))
                        requests[mode] += 1
                        calls[mode] += len(row["calls"])
                        changes[mode] += row["changes"]
                        sizes[mode] += sum(nbytes for _, _, nbytes in row["calls"])
            self.assertEqual(seen, {(mode, key) for mode in ARMS for key in ITEMS})
        for counter, expected in [
            (requests, [96] * 4),
            (changes, [192] * 4),
            (calls, [288, 288, 192, 96]),
            (sizes, [469344, 473513, 551369, 454769]),
        ]:
            self.assertEqual([counter[m] for m in ARMS], expected)

    def test_visible_before_expiry_with_matching_amount_and_no_repeat(self):
        shown = Counter()
        frames = max_gap = 0
        durations = []
        arrivals = []
        for j, shop in enumerate(self.shops):
            seen = set()
            for t, c in enumerate(shop["cases"]):
                screen = c["screen"]
                self.assertTrue(
                    0 <= screen["first"] < WINDOW - 60 <= screen["cleared"] < WINDOW
                )
                self.assertTrue(
                    WINDOW + 120
                    <= screen["last"]
                    <= screen["frames"] * screen["maxGap"]
                )
                self.assertEqual((screen["remaining"], screen["late"]), (0, 0))
                frames += screen["frames"]
                max_gap = max(max_gap, screen["maxGap"])
                gold = self.gauge[j]["cases"][t]["truth"]
                accepted = {}
                for mode, stamp, _ in c["receipts"]:
                    for key in c["request"]["jobs"][mode]:
                        price = gold[key][2]
                        if price <= PRICE:
                            accepted[f"{mode}.{key}"] = (
                                stamp - c["start"],
                                f"{price:,}원",
                            )
                writes = {}
                for label, amount, at in screen["writes"]:
                    self.assertNotIn(label, writes)
                    receipt, value = accepted[label]
                    self.assertTrue(receipt <= at < WINDOW - 60)
                    self.assertEqual(value, amount)
                    writes[label] = at
                self.assertEqual(list(writes), list(accepted))
                self.assertEqual({r[0] for r in screen["runs"]}, set(accepted))
                for label, amount, start, end, count in screen["runs"]:
                    self.assertNotIn(label, seen)
                    seen.add(label)
                    self.assertTrue(
                        screen["first"] <= start <= end <= screen["cleared"]
                    )
                    self.assertLessEqual(writes[label], start)
                    self.assertEqual(accepted[label][1], amount)
                    self.assertTrue(1 < count <= screen["frames"])
                    self.assertTrue(
                        500 <= end - start <= (count - 1) * screen["maxGap"]
                    )
                    durations.append(end - start)
                    arrivals.append(start)
                    shown[label.partition(".")[0]] += 1
        self.assertEqual((frames, max_gap, len(durations)), (5975, 22, 300))
        self.assertEqual((min(durations), max(durations)), (2700, 3133))
        self.assertEqual((min(arrivals), max(arrivals)), (806, 1228))
        self.assertEqual([shown[m] for m in ARMS], [12, 96, 96, 96])
