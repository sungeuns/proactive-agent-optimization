"""Checks for commercial quantity combinations, version gaps and local MCP delivery."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from optional import catch_renew_lotsync as lab
from optional import catch_renew_lotsync_kit as kit
from optional import catch_renew_lotsync_shared as shared
from tools import offerwatch_renew_lotsync as sync
from tools import offerwatch_renew_lotsync_client as client
from tools import offerwatch_renew_lotsync_mcp as mcp

SKUS = client.SKUS
ENCODE = client.encode


def sample():
    return [json.loads(line) for line in kit.sample().splitlines()]


def frames(rows):
    return list(
        sync.stream(
            ["publish", "shop", *SKUS],
            io.BytesIO(b"".join(ENCODE(x) + b"\n" for x in rows)),
        )
    )


def watch():
    return sync.Watch("shop", SKUS, 2, 1, 4000, 292000)


class Logic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.local = sample()
        cls.frames = frames(cls.local)
        cls.a, cls.b, cls.c, cls.d, cls.e, cls.f = cls.frames

    def test_disclosure_and_clock(self):
        self.assertEqual([f["seq"] for f in self.frames], [1, 2, 3, 3, 4, 4])
        for f in self.frames:
            self.assertEqual(set(f), {"seq", "menu", "shop", "observed", "format"})
            self.assertEqual(set(f["menu"]), {"format", "skus", "units", "allowed"})
        self.assertEqual(self.b["menu"]["allowed"], ["11", "22"])
        self.assertEqual(self.c["menu"]["allowed"], ["12", "21"])

    def test_same_rule_renews_observation_only(self):
        p = sync.Publisher("shop", SKUS, self.c)
        d, changed = p.publish(**self.local[3])
        self.assertFalse(changed)
        self.assertEqual(d, self.d)
        d["menu"]["allowed"].clear()
        self.assertEqual(p.last, self.d)
        with self.assertRaises(ValueError):
            p.publish(**self.local[3])

    def test_invalid_input(self):
        for raw in (
            b'{"now":0,"now":1}',
            b'{"x":1.1}',
            b'{"x":NaN}',
            b"x" * 65537,
            b'{"now":false,"cancel":false,"frame":null}',
        ):
            with self.assertRaises(ValueError):
                list(
                    sync.stream(
                        ["follow", "shop", *SKUS, "2", "1", "4000", "292000"],
                        io.BytesIO(raw),
                    )
                )

    def test_expiry_replay_and_no_backfill(self):
        w = watch()
        at = self.c["observed"]
        w.step(at, self.b)
        self.assertEqual(w.step(at, self.c)["action"], "display")
        self.assertTrue(w.step(at + 2999, self.c)["visible"])
        self.assertEqual(w.step(at + 3000, self.c)["action"], "withdraw")
        self.assertFalse(w.step(at + 3001, self.d)["visible"])
        self.assertEqual(w.step(at + 3002, self.b)["source"], "older")
        self.assertFalse(w.step(at + 3003, self.c)["visible"])

    def test_gap_repair(self):
        w = watch()
        w.step(self.b["observed"], self.b)
        self.assertEqual(w.step(self.c["observed"])["action"], "hold")
        self.assertEqual(w.step(self.d["observed"], self.d)["action"], "display")
        self.assertEqual(w.step(self.e["observed"], self.e)["action"], "withdraw")
        self.assertFalse(w.step(self.f["observed"], self.c)["visible"])

    def test_missed_whole_window(self):
        w = watch()
        w.step(self.b["observed"], self.b)
        out = w.step(self.e["observed"], self.e)
        self.assertEqual((out["gap"], out["action"]), (1, "hold"))
        self.assertEqual(w.step(self.e["observed"], self.c)["source"], "older")

    def test_cancel_is_terminal(self):
        w = watch()
        t = self.c["observed"]
        w.step(t, self.b)
        w.step(t, self.c)
        self.assertEqual(w.step(t, cancel=True)["action"], "withdraw")
        for msg in (self.b, self.c, self.d, self.e):
            self.assertEqual(w.step(self.e["observed"], msg)["source"], "cancelled")

    def test_scope_and_types(self):
        b = self.b
        m = b["menu"]
        for f in (
            b | {"shop": "next"},
            b | {"seq": True},
            b | {"seq": 0},
            b | {"observed": -1},
            b | {"extra": True},
            b | {"menu": m | {"skus": SKUS[::-1]}},
            b | {"menu": m | {"allowed": ["22", "11"]}},
            b | {"menu": m | {"units": [True, 1]}},
        ):
            with self.assertRaises(ValueError):
                watch().step(b["observed"], f)
        with self.assertRaises(ValueError):
            watch().step(b["observed"] - 1, b)
        w = watch()
        w.step(1)
        with self.assertRaises(ValueError):
            w.step(0)

    def test_unknown_is_not_a_confirmed_denial(self):
        b = deepcopy(self.b)
        b["menu"].update(units=[None, None], allowed=None)
        w = watch()
        self.assertEqual(w.step(b["observed"], b)["verdict"], "review")
        self.assertEqual(w.step(self.c["observed"], self.c)["action"], "hold")

    def test_conflict_withdraws(self):
        w = watch()
        t = self.c["observed"]
        w.step(t, self.b)
        w.step(t, self.c)
        r = w.step(t, self.c | {"menu": self.b["menu"]})
        self.assertEqual((r["source"], r["action"]), ("conflict", "withdraw"))
        self.assertEqual(w.step(self.d["observed"], self.d)["verdict"], "review")
        self.assertEqual(w.step(self.e["observed"], self.e)["verdict"], "over")

    def test_replay_consent_and_cap(self):
        orders = [(1, 1), (1, 2), (2, 1), (2, 2)]
        for a, b in orders:
            cost = (a + b) * 96000 + 4000
            for n in (cost - 1, cost, cost + 1):
                w = sync.Watch("shop", SKUS, a, b, 4000, n)
                hits = [
                    i
                    for i, f in enumerate(self.frames)
                    if w.step(f["observed"], f)["action"] == "display"
                ]
                self.assertEqual(hits, ([] if n < cost else [1] if a == b else [2]))


class Session(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name).resolve() / "board.json"
        self.a, self.b, self.c, self.d, self.e, self.f = frames(sample())
        client.replace(self.path, self.b)
        self.s = mcp.Session(self.path, "shop", SKUS)
        self.s.listeners[None] = self.s.at

    def test_transition_and_recovery(self):
        client.replace(self.path, self.c)
        self.assertEqual(json.loads(self.s.read()), self.c)
        self.assertEqual(len(self.s.updates()), 1)
        self.assertFalse(self.s.updates())
        client.replace(self.path, self.d)
        self.assertFalse(self.s.updates())
        self.assertEqual(json.loads(self.s.read()), self.d)
        for invalid in (
            self.c,
            self.b,
            self.d | {"menu": self.b["menu"]},
            self.d | {"extra": 1},
            self.d | {"shop": "else"},
        ):
            client.replace(self.path, invalid)
            self.assertEqual(len(self.s.updates()), 1)
            with self.assertRaises(ValueError):
                self.s.read()
            self.assertFalse(self.s.updates())
            client.replace(self.path, self.d)
            self.assertEqual(len(self.s.updates()), 1)
            self.assertEqual(json.loads(self.s.read()), self.d)

    def test_refuse_links_and_local_inputs(self):
        other = self.path.with_suffix(".copy")
        os.link(self.path, other)
        with self.assertRaises(ValueError):
            self.s.read()
        client.replace(self.path, sample()[0]["local"])
        with self.assertRaises(ValueError):
            self.s.read()
        link = self.path.with_suffix(".lnk")
        link.symlink_to(other)
        with self.assertRaises(ValueError):
            mcp.Session(link, "shop", SKUS)

    def test_protocol(self):
        meta = {mcp.origin.PROTOCOL: mcp.origin.CURRENT, mcp.origin.CAPS: {}}
        req = {
            "jsonrpc": "2.0",
            "id": 7,
            "params": {"_meta": meta, "uri": mcp.URI},
            "method": "resources/read",
        }
        data = self.s.handle(req)["result"]["contents"]
        self.assertEqual(json.loads(data[0]["text"]), self.b)
        self.assertIn(
            "error",
            self.s.handle(req | {"params": {"_meta": meta, "uri": "file:///other"}}),
        )

    def test_packaged_demo(self):
        folder = self.path.parent
        (folder / "LotSync.pyz").write_bytes(kit.app())
        (folder / "sample.jsonl").write_bytes(kit.sample())
        raw = subprocess.check_output(
            [sys.executable, "-I", "-B", "-S", "LotSync.pyz", "demo", "sample.jsonl"],
            cwd=folder,
            timeout=25,
        )
        first, last = map(json.loads, raw.splitlines())
        self.assertEqual(
            [first["actions"], last["actions"]], [["display", "withdraw"], []]
        )
        self.assertEqual([first["reads"], last["reads"]], [5, 4])


class Measurement(unittest.TestCase):
    def test_screens(self):
        data = lab.report()
        self.assertEqual(lab.old.lab.canonical(data), lab.OUT.read_bytes())
        self.assertEqual(
            [lane["timely"]["500"] for lane in data["screens"]["lanes"]],
            [48, 48, 54, 60],
        )
        self.assertEqual(
            [lane["false"] for lane in data["screens"]["lanes"]], [24, 0, 0, 0]
        )
        self.assertEqual(data["screens"]["eligible"], 72)
        self.assertEqual(sum(row["reviews"] for row in data["sessions"]), 264)

    def test_corrupt_replay(self):
        for key in ("push", "changed", "posRead"):
            data = lab.load("first")
            obj = data["rows"][2]["store"]["sync"]
            obj[key] = not obj[key]
            with self.assertRaises((ValueError, RuntimeError, AssertionError)):
                lab.inspect(data)

    def test_sharing_equivalence(self):
        data = shared.inspect(json.loads(shared.OUT.read_bytes()))
        self.assertEqual(
            [data[name]["reads"] for name in shared.POLICIES], [35584, 1112, 278]
        )
        self.assertEqual(data["actions"]["display"], 9408)
        self.assertEqual(data["actions"]["withdraw"], 9408)
