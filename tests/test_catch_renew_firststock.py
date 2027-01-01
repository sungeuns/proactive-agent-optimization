"""Verify one-won, restock, privacy, missing-edition and cross-shop behavior."""

import json
import subprocess
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from optional import catch_renew_firststock as native
from optional import catch_renew_firststock_changes as check
from optional import catch_renew_firststock_proof as audit
from tools import offerwatch_renew_firststock_mcp as mcp

changes, public, trial = check.changes, check.public, audit.trial


def page(v, shop="trial"):
    return public.catalog_page(shop, [public.publish("S", audit.story(v))])


def full(v, shop="trial"):
    return public.text(page(v, shop), "json")


def step(v):
    return changes.packet(page(v[:-1]), page(v))


class Changes(unittest.TestCase):
    def test_divergent_runs(self):
        a = changes.Reader(full([5]))
        token = a.enroll(0)
        a.apply(step([5, 11]))
        before = deepcopy(vars(a))
        with self.assertRaises(ValueError):
            a.apply(step([5, 5, 4]))
        with self.assertRaises(ValueError):
            a.restore(full([5, 5, 4]))
        with self.assertRaises(ValueError):
            a.restore(full([5, 11, 4], "unrelated"))
        self.assertEqual(before, vars(a))
        a.restore(full([5, 11, 4]))
        self.assertEqual(a.candidate(0, token, 10, "either", 3000), "discount")

    def test_origin(self):
        a = changes.Reader(full([5]))
        b = changes.Reader(full([11], "foreign"))
        key = b.enroll(0)
        local = a.enroll(0)
        a.apply(step([5, 4]))
        with self.assertRaises(ValueError):
            a.candidate(0, key, 10, "either", 2000)
        self.assertIsNone(a.candidate(0, local, 10, "either", 2000))

    def test_recovery(self):
        a = changes.Reader(full([5]))
        k = a.enroll(0)
        path = [5, "out", "unknown", 4, 11, 5]
        a.apply(step(path[:2]))
        with self.assertRaises(ValueError):
            a.enroll(0)
        with self.assertRaises(ValueError):
            a.apply(step(path[:4]))
        a.restore(full(path[:4]))
        self.assertEqual(a.candidate(0, k, 10, "either", 4000), "restock")
        newer = a.enroll(0)
        a.apply(step(path[:5]))
        a.apply(step(path))
        self.assertEqual(a.candidate(0, k, 10, "either", 6000), "both")
        self.assertEqual(a.candidate(0, newer, 10, "either", 6000), "discount")
        self.assertIsNone(a.candidate(0, k, 10, "either", 200000))

    def test_invalid_change_is_atomic(self):
        a = changes.Reader(full([5]))
        prior = deepcopy(vars(a))
        packet = json.loads(step([5, 11]))
        for edits in [
            [[0, 11], [0, 11]],
            [[0, 11, 1]],
            [[0, False]],
            [[0, 11], [1, None]],
        ]:
            with self.assertRaises(ValueError):
                a.apply(json.dumps([*packet[:-1], edits]))
            self.assertEqual(vars(a), prior)

    def test_unknown_is_not_out(self):
        for state, expected in (("unknown", None), ("out", "restock")):
            a = changes.Reader(full([5]))
            k = a.enroll(0)
            a.apply(step([5, state]))
            a.apply(step([5, state, 5]))
            self.assertEqual(a.candidate(0, k, 10, "either", 3000), expected)

    def test_comparison(self):
        result = check.check()
        self.assertEqual(result["steady"]["eligible"], 23044)
        self.assertLess(
            result["steady"]["bytes"] * 11, result["steady"]["referenceBytes"]
        )
        self.assertGreater(
            result["repeated"]["wire1000"], result["repeated"]["referenceWire1000"]
        )


class Contract(unittest.TestCase):
    def test_csv(self):
        raw = trial.example()
        self.assertEqual(
            trial.read(raw), trial.read(b"\xef\xbb\xbf" + raw.replace(b"\n", b"\r\n"))
        )
        for data in [
            raw + b"\n",
            raw.replace(b"ITEM-1", b"ITEM-0"),
            raw.replace(b"out", b"available"),
            raw.replace(b",in\n", b",out\n"),
            raw.replace(b",,,", b",5,0,"),
            raw.rsplit(b"\n", 2)[0],
            raw.replace(b",95000,", b",+95000,"),
        ]:
            with self.assertRaises(ValueError):
                trial.read(data)

    def test_browser_cli(self):
        def browser(key):
            return subprocess.check_output(
                ["node", "tests/renew-firststock-browser.cjs", key], cwd=native.cap.ROOT
            )

        self.assertEqual(browser("--sample"), trial.example())
        data = trial.read(trial.example())
        rows = browser("--cases").splitlines()
        self.assertEqual(len(rows), 720)
        cache = {}
        for row in rows:
            sku, limit, delay, intent, *wanted = json.loads(row)
            key = limit, delay, intent
            if key not in cache:
                cache[key] = trial.compare(data, limit, intent, delay)
            r = cache[key]
            self.assertEqual(
                wanted,
                [
                    r[k]["reason"].get(sku)
                    for k in ("blocked", "price", "join", "proof")
                ],
            )
            self.assertEqual(r["proof"]["reason"], r["json"]["reason"])
            self.assertEqual(r["proof"]["reason"], r["html"]["reason"])

    def test_saved(self):
        def value(v, shop="trial"):
            return public.text(page(v, shop), "proof")

        initial = value([5])
        end = value([5, "out", 5])
        self.assertEqual(
            trial.private_check(initial, end, "S", "either", 10, 3000)["reason"],
            "restock",
        )
        for mode, t in (("discount", 3000), ("restock", 200000)):
            self.assertEqual(
                trial.private_check(initial, end, "S", mode, 10, t), {"action": "hold"}
            )
        with self.assertRaises(ValueError):
            trial.private_check(value([5], "shop"), end, "S", "either", 10, 3000)

    def test_resource(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder).resolve() / "catalog.json"
            p.write_text(public.text(page([5]), "proof"))
            session = mcp.Session(p)
            first = session.text
            for invalid in (
                first + " ",
                first.replace("trial", "other"),
                first.replace('"lane"', '"other":0,"lane"'),
                first.replace('"lane"', '"lane":2,"lane"'),
                first.replace('"stock":"in"', '"stock":"out"'),
                " " * 16385,
            ):
                p.write_text(invalid)
                with self.assertRaises(ValueError):
                    session.read()
                self.assertEqual(first, session.text)

    def test_proof(self):
        r = audit.check()
        self.assertEqual(sum(r["exhaustive"].values()), 583200)
        self.assertEqual(r["gap"]["newVisible"], 5)

    def test_lab(self):
        result = native.check()["total"]
        self.assertEqual(
            [result[k]["shown"] for k in native.live.MODES], [0, 2, 6, 8, 8, 8]
        )
        original = native.frozen()
        call = next(
            c
            for r in original["stores"][0]["checks"]
            if r["mode"] == "proof"
            for c in r["calls"]
            if c.get("reason") == "both"
        )
        call["reason"] = "discount"
        with self.assertRaises(ValueError):
            native.summarize(original)
