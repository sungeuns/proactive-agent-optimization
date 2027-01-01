"""Two excellent single-item forecasts can still produce one bad cart."""

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from copy import deepcopy
from itertools import product
from pathlib import Path

from optional import catch_renew_twinbell as observed
from optional import catch_renew_twinbell_audit as audit
from optional import catch_renew_twinbell_kit as kit
from optional import catch_renew_twinbell_limits as limits
from tools import offerwatch_renew_twinbell as rules
from tools import offerwatch_renew_twinbell_choices as choices

SKUS = ["OW-Q", "OW-S"]


def state(q, s=None, a=96000, b=96000):
    return {
        "relation": "shared" if s is None else "separate",
        "items": [
            {"sku": SKUS[0], "unit": a, "left": q},
            {"sku": SKUS[1], "unit": b, "left": q if s is None else s},
        ],
    }


def playback(values, steps=None):
    moments = steps if steps is not None else list(range(len(values)))
    return rules.replay(
        [
            json.dumps({"seq": i, "ms": m, "seller": s}).encode()
            for i, (s, m) in enumerate(zip(values, moments, strict=True), 1)
        ],
        SKUS,
        1,
        1,
        4000,
        196000,
    )


class Contract(unittest.TestCase):
    def test_independent_or_shared_unequal_prices(self):
        menus = set()
        combinations = 0
        for x, y in product(range(5), [None, 0, 1, 2, 3, 4]):
            for first, last in ((1, 2), (97000, 95999), (30000000, 30000000)):
                current = state(x, y, first, last)
                published = choices.publish(current)
                self.assertEqual(set(published), {"skus", "units", "allowed"})
                menus.add(tuple(published["allowed"]))
                for a, b in product((1, 2), repeat=2):
                    available = x >= a + b if y is None else x >= a and y >= b
                    for shipping in (0, 4000, 30000000):
                        amount = first * a + last * b + shipping
                        for budget in (amount - 1, amount, min(amount + 1, 150000000)):
                            computed = rules.evaluate(current, a, b, shipping, budget)
                            expected = (
                                "short"
                                if not available
                                else "over"
                                if budget < amount
                                else "possible"
                            )
                            self.assertEqual(computed["total"], amount)
                            self.assertEqual(computed["verdict"], expected)
                            self.assertEqual(
                                choices.choose(published, SKUS, a, b, shipping, budget),
                                {
                                    "enough": available,
                                    "total": amount,
                                    "verdict": expected,
                                },
                            )
                            combinations += 1
        self.assertEqual(combinations, 3240)
        self.assertEqual(menus, set(map(tuple, choices.ALLOWED)))

    def test_malformed_or_misleading(self):
        for field, value in (
            ("unit", 0),
            ("unit", False),
            ("unit", 30000001),
            ("sku", "ow-s"),
            ("sku", "invalid/"),
            ("left", True),
            ("left", 5),
            ("left", 1),
            ("extra", 2),
        ):
            s = state(2)
            s["items"][0][field] = value
            with self.assertRaises(ValueError):
                choices.publish(s)
        for raw in (b'{"x":1,"x":1}', b"1.0", b"NaN", b" " * 65537, b"\xff"):
            with self.assertRaises(ValueError):
                rules.parse(raw)
        menu = choices.publish(state(2))
        for bad in (
            ["12"],
            ["11", "22"],
            ["11", "11"],
            ["21", "11"],
            ["11", "13"],
            None,
            {},
        ):
            with self.assertRaises(ValueError):
                choices.choose({**menu, "allowed": bad}, SKUS, 1, 1, 4000, 196000)
        with self.assertRaises(ValueError):
            choices.choose(menu, SKUS[::-1], 1, 1, 4000, 196000)
        for qty in (0, True, 3, 1.5, None):
            with self.assertRaises(ValueError):
                rules.evaluate(state(4), qty, 1, 4000, 196000)

    def test_no_reactivation_on_gaps_or_unknown(self):
        unknown = state(None, None, None, None)
        unknown["relation"] = "unknown"
        self.assertEqual(
            choices.choose(choices.publish(unknown), SKUS, 1, 2, 0, 1)["verdict"],
            "review",
        )
        values = [
            state(3, a=97000),
            state(2),
            state(2),
            unknown,
            state(2),
            state(1),
            state(3),
        ]
        results = playback(values)
        self.assertEqual(
            [r["open"] for r in results],
            [None, "price", None, None, None, None, "return"],
        )
        self.assertEqual([r["seq"] for r in results if r["withdraw"]], [4])
        self.assertEqual(
            [r["display"] for r in results],
            [None, 196000, 196000, None, None, None, 196000],
        )
        self.assertTrue(playback([state(1), state(2)], [0, 2999])[-1]["open"])
        self.assertIsNone(playback([state(1), state(2)], [0, 3000])[-1]["open"])
        self.assertTrue(
            playback([state(1), state(2), state(2)], [0, 3, 3003])[-1]["withdraw"]
        )
        with self.assertRaises(ValueError):
            playback([state(1), state(2)], [0, 0])
        bad = state(1)
        bad["items"].reverse()
        with self.assertRaises(ValueError):
            playback([bad])
        with self.assertRaises(ValueError):
            rules.replay(
                [json.dumps({"seq": 2, "ms": 3, "seller": state(2)}).encode()],
                SKUS,
                1,
                1,
                4000,
                196000,
            )


class Evidence(unittest.TestCase):
    def test_unseen_stock_levels_and_custom_quantity_maximum(self):
        results = limits.report()
        self.assertEqual(results, json.loads(limits.OUT.read_bytes()))
        for mode, v in results.items():
            totals = v["totals"]
            self.assertEqual(set(v["byStock"]), {"5", "6", "7"})
            self.assertEqual((totals["success"], totals["carts"]), (869, 1532))
            self.assertEqual(
                (totals["confirmCandidates"], totals["lostByPrefilter"]), (1316, 0)
            )
            expected = (383, 111, 869) if mode == "capped" else (0, 0, 0)
            self.assertEqual(
                (totals["unknown"], totals["falsePublic"], totals["lostIfSilent"]),
                expected,
            )

    def test_same_public_responses_and_individual_carts(self):
        for mode in ("grid", "mirror"):
            doc = observed.load(mode)
            rows = doc["rows"]

            def find(pool, rows=rows):
                return next(
                    r["store"]
                    for r in rows
                    if r["request"]["pool"] == pool
                    and r["request"]["stock"] == 3
                    and r["store"]["free"] == [1, 1]
                )

            a, b = find("shared"), find("separate")
            self.assertEqual(observed.signature(a), observed.signature(b))
            self.assertEqual(
                [x["cart"] for x in a["carts"][:4]], [x["cart"] for x in b["carts"][:4]]
            )
            self.assertIsNone(a["carts"][4]["cart"])
            self.assertEqual(b["carts"][4]["cart"], 196000)

    def test_independent_recalculation(self):
        proof = observed.report()
        self.assertEqual(json.loads(observed.OUT.read_bytes()), proof)
        self.assertEqual(
            [lane["timely"]["500"] for lane in proof["screens"]["lanes"]],
            [12, 12, 18, 28],
        )
        data = proof["grid"]["perInstallation"]
        self.assertEqual(data["totals"]["methods"]["singles"]["false"], 66)
        self.assertEqual(data["ambiguity"]["withIndividualCarts"]["minErrors"], 35)
        self.assertEqual(
            data["totals"]["methods"]["seller"], {"false": 0, "miss": 0, "unknown": 0}
        )
        result = audit.measured()
        self.assertEqual(result, json.loads(audit.OUT.read_bytes()))
        self.assertEqual(
            result["perInstallation"]["counts"]["combined"],
            result["ambiguousFromPriorInputs"],
        )
        self.assertEqual(result["perInstallation"]["counts"]["errors"], 0)

    def test_changing_a_ledger_or_checkout_breaks_replay(self):
        start = observed.load("first")
        for mutate in (
            lambda r: r["trial"]["stream"]["reviews"][0].update(qty=1),
            lambda r: r["rows"][1]["packets"][0].update(stamp=0),
            lambda r: r["rows"][1]["store"]["carts"][2].update(cart=196000),
            lambda r: r["rows"][1]["store"]["seller"].update(relation="separate"),
        ):
            d = deepcopy(start)
            mutate(d)
            with self.assertRaises((ValueError, AssertionError, RuntimeError)):
                observed.timeline(d)

    def test_zip_sources(self):
        with zipfile.ZipFile(io.BytesIO(kit.bundle())) as z:
            self.assertIsNone(z.testzip())
            data = json.loads(z.read("observations.json"))
            self.assertEqual(len(data), 6)
            self.assertEqual(data[0]["seller"].encode(), z.read("seller.json"))
            self.assertEqual(
                choices.publish(json.loads(data[2]["seller"])),
                json.loads(z.read("menu.json")),
            )
            trail = rules.replay(
                z.read("history.jsonl").splitlines(), SKUS, 1, 1, 4000, 196000
            )
            self.assertEqual([r["ms"] for r in trail if r["open"]], [993])
            self.assertEqual([r["ms"] for r in trail if r["withdraw"]], [1878])

    @unittest.skipUnless(
        shutil.which("node") and sys.platform.startswith("linux"),
        "Requires Linux and Node.js",
    )
    def test_local_mcp_without_cart_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for k, raw in kit.engine().items():
                (folder / k).write_bytes(raw)
            path = folder / "observations.json"
            rows = [{"seller": r["seller"]} for r in json.loads(path.read_bytes())]
            path.write_text(json.dumps(rows[::-1]))
            args = [sys.executable, "-I", "-B", "-S", "pipe_demo.py"]
            events = subprocess.run(
                args, cwd=folder, capture_output=True, check=True, timeout=30
            )
            result = [json.loads(x) for x in events.stdout.splitlines()]
            self.assertEqual(
                [v["action"] for v in result[:-1]], ["hold", "display", "withdraw"]
            )
            self.assertEqual(
                result[-1],
                {
                    "frames": 3,
                    "reviews": 1,
                    "displays": 1,
                    "withdrawals": 1,
                    "mcpReads": 3,
                    "visible": 0,
                    "external": 0,
                },
            )
            path.write_text(json.dumps(rows[1:]))
            fail = subprocess.run(
                args, cwd=folder, capture_output=True, check=False, timeout=15
            )
            self.assertNotEqual(fail.returncode, 0)
            self.assertFalse(fail.stdout)
