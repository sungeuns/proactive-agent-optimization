"""Independent controls for commercial entry points and on-time delivery receipts."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from examples.lantern import rollcall as agent
from optional import lantern_rollcall_trial as trial
from tools import lantern_rollcall as feed
from tools import lantern_rollcall_seller as seller
from tools import lantern_rollcall_woo as woo


class Local(unittest.TestCase):
    def test_private_conditions(self):
        raw = seller.SAMPLE.read_bytes()
        scope, groups = seller.compile_batch(raw)
        self.assertEqual(scope, ("demo", 1800000000))
        self.assertEqual(
            groups,
            {
                "published": ["LOC01", "LOC05"],
                "empty": ["LOC02"],
                "incomplete": ["LOC03"],
                "private": ["LOC04"],
            },
        )
        for k in ("html", "json"):
            body = seller.publish(raw, k)
            self.assertEqual(
                feed.decode(body, shop=scope[0], slot=scope[1], kind=k),
                ("LOC01", "LOC05"),
            )
            for key in ("LOC02", "LOC03", "LOC04"):
                self.assertNotIn(key.encode(), body)
            for bad in (
                body + b"\n",
                body.replace(b"LOC05", b"LOC01"),
                body.replace(b"LOC01", b"LOC06"),
                body.replace(b"demo", b"Demo"),
                body.replace(b"1800000000", b"1800000001"),
            ):
                with self.assertRaises(ValueError):
                    feed.decode(bad, shop=scope[0], slot=scope[1], kind=k)
        for text in (
            raw.replace(b"demo", b"test", 1),
            raw.replace(b"0,?", b"0,0"),
            raw.replace(b"1,2", b"1,?"),
            raw.replace(b"LOC03", b"LOC01"),
            raw.replace(b"LOC01", b"=x"),
            raw.replace(b"1800000000", b"11", 1),
            raw + b"\x00",
            b"a" * 32769,
            raw.splitlines()[0] + b"\ndemo,1,A,1,1,0",
        ):
            with self.assertRaises(ValueError):
                seller.publish(text)

    def test_invalid_receipt_never_reserves(self):
        raw = b'{"shop":"lab","slot":1,"published":["X"]}'
        with self.assertRaises(ValueError):
            feed.encode("lab", 1, ["X"])
        for body in (
            raw.replace(b'"slot":', b'"slot":1,"slot":'),
            raw.replace(b"1", b"true"),
            b"[" * 2000,
            raw.replace(b'"X"', b'"http://host"'),
            b"null",
        ):
            with self.assertRaises(ValueError):
                feed.decode(body, shop="lab", slot=1)
        for num in (True, -1, 257, None):
            with self.assertRaises(ValueError):
                feed.select(["X"], ["X"], [], num)

    def test_restart_revocation_monotone_and_concurrent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state"

            def reserve(slot, allowed=("B", "A"), cap=2):
                return agent.reserve(
                    path,
                    feed.encode("demo", slot, ["A", "B", "C"], approved=True),
                    shop="demo",
                    slot=slot,
                    allowed=allowed,
                    limit=cap,
                )

            with ThreadPoolExecutor(5) as pool:
                self.assertEqual(
                    sorted(pool.map(lambda _: reserve(4, ["A"]), range(8))),
                    [[]] * 7 + [["A"]],
                )
            self.assertEqual(reserve(1), [])
            with self.assertRaises(ValueError):
                reserve(5, cap=3)
            self.assertEqual(reserve(5, ["A", "C"]), ["C"])
            self.assertEqual(reserve(6), [])

    def test_existing_api(self):
        raw = woo.SAMPLE.read_bytes()

        def pick(data, total=2, pages=1):
            return woo.candidates(
                data, total=total, pages=pages, active=["LOC01"], used=[], remaining=1
            )

        self.assertEqual(pick(raw), ["LOC01"])
        self.assertEqual(pick(b"[]", 0, 0), [])
        for bad in (
            raw.replace(b"true", b"1"),
            raw.replace(b"true", b"false"),
            raw.replace(b"LOC01", b"LOC02"),
            raw.replace(b'"sku"', b'"sku":"X","sku"'),
            b"{}",
        ):
            with self.assertRaises(ValueError):
                pick(bad)
        for counts in ((2, 2), (True, 1), (3, 1), (0, 0), (2, True)):
            with self.assertRaises(ValueError):
                pick(raw, *counts)


class Evidence(unittest.TestCase):
    def test_exact_screen_and_private_steps(self):
        costs = trial.verify(trial.load())
        self.assertEqual([c["shown"] for c in costs.values()], [2, 6, 12, 22, 22, 9])
        self.assertEqual(
            [c["boards"] + c["products"] for c in costs.values()],
            [50, 50, 50, 51, 51, 47],
        )
        self.assertEqual(
            sum(c["registered"] + c["products"] for c in costs.values()), 377
        )
        for c in costs.values():
            for key, value in c["traces"].items():
                if value.get("shown"):
                    self.assertGreater(int(key[-2:]), 4)
                    self.assertEqual(value["total"], 100000)
            self.assertNotIn("LOC04", c["traces"])

    def test_woocommerce_and_additional_controls(self):
        doc = trial.load(again=True)
        result = trial.verify(doc, True)
        self.assertEqual([c["shown"] for c in result.values()], [22, 22, 21, 22, 22, 9])
        self.assertEqual(
            [c["boards"] + c["products"] for c in result.values()],
            [49, 49, 50, 51, 51, 47],
        )
        self.assertEqual(
            sum(c["registered"] + c["products"] for c in result.values()), 323
        )
        for t, (_, info, _) in enumerate(doc["cases"][0]["bulk"]):
            source = info["spread"]["rows"]
            branch = trial.ORDER[t]
            self.assertEqual(
                source,
                [] if branch in trial.ALL[:2] else [{"sku": branch, "on_sale": True}],
            )
            self.assertEqual(source, [r for r in info["batch"]["rows"] if r["on_sale"]])
            self.assertEqual(
                woo.candidates(
                    trial.canonical(source),
                    pages=1,
                    total=len(source),
                    active=trial.ACTIVE,
                    used=[],
                    remaining=1,
                ),
                [branch] if branch in trial.ALL[2:] and branch != "LOC04" else [],
            )
        for key in ("batch", "spread"):
            self.assertEqual(result[key]["products"], 23)
            self.assertIsNone(result[key]["bytes"])
        self.assertEqual(result["spread"]["list_body"], 772)
        self.assertEqual(result["batch"]["list_body"], 22414)
        doc["cases"][0]["bulk"][1][1]["spread"]["rows"][0]["sku"] = "LOC04"
        with self.assertRaises(ValueError):
            trial.verify(doc, True)

    def test_tampering(self):
        doc = trial.load()
        case = doc["cases"][0]
        row = next(r for b in case["reads"] for r in b["users"] if "screen" in r)
        sample = next(f for f in row["screen"][1] if f[1].startswith("LOC"))
        for obj, field, wrong in (
            (sample, 1, "LOC04"),
            (row["cart"][1], "total", 100001),
            (row["db"], "key", "json-LOC04"),
            (case["stages"][2]["receipts"]["json"], 1, "{}"),
            (row["wire"], "request", 0),
            (case["stages"][0]["after"][1], "shipping", 0),
        ):
            old = obj[field]
            obj[field] = wrong
            with self.assertRaises(ValueError):
                trial.verify(doc)
            obj[field] = old
