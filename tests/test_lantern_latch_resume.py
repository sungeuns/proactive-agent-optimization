"""Faults, bounds, independent price paths and held-out CLI usage."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from itertools import product
from pathlib import Path
from zipfile import ZipFile

from optional import lantern_latch_found as found
from optional import lantern_latch_kit as kit
from optional import lantern_latch_reconnect as wire
from optional import lantern_latch_windows as windows
from tools import lantern_latch_recover as device
from tools import lantern_latch_resume as public

HEAD = {"item": 10, "series": "ShopTrial", "sku": "LOC01", "seq": 1}


def make(path):
    result = None
    for i, p in enumerate(path, 1):
        result = public.advance(
            result, HEAD | {"seq": i, "totals": [["00000", "99999", p]]}
        )
    return result


class SharedHistory(unittest.TestCase):
    def test_every_return_and_equal_boundary(self):
        for path in product((1, 2, 3), repeat=5):
            doc = make(path)
            current = HEAD | {"seq": len(path)}
            for n in range(1, 6):
                active = HEAD | {"seq": n}
                self.assertEqual(
                    public.quote(doc, "00000", n), (max(path[n - 1 :]), path[-1])
                )
                for cap in (1, 2, 3):
                    start = None
                    for offset in range(n, len(path)):
                        if path[offset] > cap:
                            start = None
                        elif path[offset - 1] > cap:
                            start = offset + 1
                    self.assertEqual(
                        device.candidate(doc, active, "99999", cap, current), start
                    )
                    if path[n - 1] <= cap:
                        valid = path[-1] == path[n - 1] and all(
                            p <= cap for p in path[n - 1 :]
                        )
                        self.assertEqual(
                            public.decide(doc, active, "00000", path[n - 1], cap, 5),
                            "keep" if valid else "close",
                        )

    def test_price_boundaries_split_and_merge(self):
        a = make([10])
        b = public.advance(
            a,
            HEAD
            | {
                "seq": 2,
                "totals": [
                    ["00000", "63121", 10],
                    ["63122", "63122", 11],
                    ["63123", "99999", 10],
                ],
            },
        )
        c = public.advance(b, HEAD | {"seq": 3, "totals": [["00000", "99999", 10]]})
        for code in ("00000", "63121", "63122", "63123", "99999"):
            self.assertEqual(
                public.decide(c, HEAD, code, 10, 10, 3),
                "close" if code == "63122" else "keep",
            )
        d = public.advance(c, HEAD | {"seq": 4, "totals": [["00000", "99999", 11]]})
        self.assertEqual(d["peaks"], [["00000", "99999", [[4, 11]]]])

    def test_late_retraction_cannot_close_next_episode(self):
        c = make([10, 11])
        later = HEAD | {"seq": 3}
        self.assertEqual(public.decide(c, later, "00000", 10, 10, 3), "ignore")
        self.assertEqual(public.decide(c, HEAD, "00000", 10, 10, 3), "close")
        for board in (HEAD | {"seq": 4}, HEAD | {"seq": 3, "item": 11}):
            with self.assertRaises(ValueError):
                public.advance(c, board | {"totals": [["00000", "99999", 8]]})
        d = make(range(34, 0, -1))
        self.assertEqual(d["first"], 2)
        self.assertEqual(public.quote(d, "99999", 2), (33, 1))
        self.assertEqual(public.decide(d, HEAD, "00000", 1, 40, 34), "close")
        with self.assertRaises(ValueError):
            device.candidate(d, HEAD, "99999", 1, HEAD | {"seq": 34})

    def test_wire_data_is_bounded_and_canonical(self):
        item = make([12, 10, 11])
        encoded = public.f.encode(item)
        html = public.page(item)
        for body in (encoded, html):
            self.assertEqual(public.read(body), item)
        for body in (
            b"",
            b"{}",
            encoded + b" ",
            html + b"<script>",
            html.replace(b"=11", b"=11.0"),
            encoded.replace(b'"first":1', b'"first":1,"first":1'),
            b"x" * (public.f.MAX + 1),
        ):
            with self.assertRaises(ValueError):
                public.read(body)
        for entries in (
            [],
            [[1, 12]],
            [[1, 11], [3, 11]],
            [[2, 8], [3, 11]],
            [[3, 11], [3, 10]],
            [[True, 12], [3, 9]],
        ):
            doc = deepcopy(item)
            doc["peaks"][0][2] = entries
            with self.assertRaises(ValueError):
                public.validate(doc)

    def test_known_start_windows(self):
        report = windows.measure()
        self.assertEqual(windows.FILE.read_bytes(), windows.replay.canonical(report))
        self.assertEqual(report["total"]["comparisons"], 28800)
        self.assertEqual(report["total"]["peaks"], 6177)
        self.assertEqual(report["gaps"]["1"]["last_2"], 250)

    def test_recorded_pixels_and_http(self):
        live = found.read()
        results = found.verify(live)
        self.assertEqual(results["controls"], 240)
        for k, n in zip(found.ARMS, (2, 4, 6, 6), strict=True):
            self.assertEqual(results["decisions"][k]["delivered"], n)
            self.assertEqual(results["decisions"][k]["silent"], 4)
        live["rows"][0]["requests"]["/html"][-1] = 4
        with self.assertRaises(ValueError):
            found.verify(live)
        replay = wire.read()
        data = wire.verify(replay)
        self.assertEqual(data["requests"], {"ok": 64, "disconnected": 87})
        for mode in ("short", "long"):
            self.assertEqual(
                [data["summary"][mode][k]["errors"] for k in wire.ARMS], [5, 2, 0, 0]
            )
        replay["rows"][7]["requests"]["/peaks"][-1] = None
        with self.assertRaises(ValueError):
            wire.verify(replay)
        self.assertEqual(
            wire.exposure([(20, 100001), (30, 99000)], 100000, 65), (10, 35)
        )
        self.assertEqual(
            wire.exposure([(20, 100000), (30, 99000)], 100000, 65), (10, 0)
        )

    def test_public_and_private_command_line_paths(self):
        _, content = kit.build()
        with tempfile.TemporaryDirectory() as tmp, ZipFile(io.BytesIO(content)) as arc:
            arc.extractall(tmp)
            path = Path(tmp) / kit.NAME

            def cli(tool, args, raw, ok=True):
                r = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        f"tools/lantern_latch_{tool}.py",
                        *args,
                    ],
                    cwd=path,
                    input=raw,
                    timeout=10,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(r.returncode == 0, ok, r.stderr)
                self.assertNotIn(b"ShopTrial", r.stderr)
                return r.stdout

            journal = (path / "route.jsonl").read_bytes()
            for ext in ("json", "html"):
                raw = cli(
                    "snapshot",
                    ["publish"] + (["--html"] if ext == "html" else []),
                    journal,
                )
                self.assertEqual(raw, (path / f"public.{ext}").read_bytes())
                self.assertEqual(
                    json.loads(cli("snapshot", ["check", "watch.json"], raw)),
                    {"may_display": False, "origin": 11, "result": "recheck"},
                )
                source = (path / f"inside.{ext}").read_bytes()
                self.assertEqual(cli("resume", ["99000"], source), b"close\n")
                self.assertEqual(cli("resume", ["100000"], source), b"keep\n")
            self.assertEqual(cli("snapshot", ["publish"], journal[:-1], False), b"")
            private = path / "watch.json"
            private.write_bytes(private.read_bytes() + b" " * 2100 + b"{}")
            self.assertEqual(cli("snapshot", ["check", "watch.json"], raw, False), b"")
