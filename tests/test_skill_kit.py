"""No real agent, network, account or clock changes."""

import io
import json
import subprocess
import sys
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from pilot.offerwatch.scripts import watch as w
from tools import skill_kit, woo_list


class SkillKit(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "trial"
        self.now = 1900000000
        self.call("sample")

    def call(self, action="check", approved=False):
        return w.run(action, self.root, approved, lambda: self.now)

    def start(self):
        self.assertEqual(self.call("start", True), {"status": "active"})

    def write(self, name, **changes):
        w.write(self.root, name, w.read(self.root, name) | changes)

    def cheaper(self):
        (self.root / "second.json").replace(self.root / "cart.json")

    def test_unzipped_process_race(self):
        data = skill_kit.package()
        self.assertEqual(data, skill_kit.package())
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(
                z.namelist(),
                [
                    "offerwatch/" + name
                    for name in (
                        "SKILL.md",
                        "agents/openai.yaml",
                        "references/inputs.md",
                        "scripts/watch.py",
                    )
                ],
            )
            z.extractall(self.base)
        script = self.base / "offerwatch/scripts/watch.py"
        folder = self.base / "fresh skill"

        def cli(action, *args, code=0):
            command = [sys.executable, "-I", "-B", str(script), action]
            if action != "demo":
                command += ["--dir", str(folder)]
            p = subprocess.run(
                [*command, *args],
                capture_output=True,
                timeout=10,
                cwd=self.base,
                check=False,
            )
            self.assertEqual((p.returncode, p.stderr), (code, b""))
            self.assertNotIn(b"QUALIFY", p.stdout)
            self.assertNotIn(bytes(folder), p.stdout)
            return json.loads(p.stdout)

        self.assertEqual(
            cli("demo"),
            {
                "sequence": ["above_limit", "candidate", "repeat", "stopped"],
                "sent": 0,
                "status": "ok",
                "total_krw": 90000,
            },
        )
        self.assertEqual(cli("sample")["status"], "sample")
        for action, args in [
            ("start", []),
            ("check", []),
            ("sample", []),
            ("follow", []),
            ("follow", ["--seconds", "121"]),
            ("check", ["--approved"]),
        ]:
            self.assertEqual(cli(action, *args, code=2), {"status": "invalid"})
        self.assertEqual(cli("start", "--approved")["status"], "active")
        self.assertEqual(cli("check")["status"], "above_limit")
        (folder / "second.json").replace(folder / "cart.json")
        with ThreadPoolExecutor(8) as pool:
            events = list(pool.map(cli, ["check"] * 16))
        self.assertEqual(sum(e["status"] == "repeat" for e in events), 15)
        self.assertEqual(sum(e.get("total_krw") == 90000 for e in events), 1)
        self.assertEqual(cli("stop"), cli("follow", "--seconds", "2"))

    def test_private_recheck_and_frozen_consent(self):
        self.start()
        self.write("request", limit_krw=150000)
        self.assertEqual(self.call(), {"status": "above_limit"})
        self.cheaper()
        self.assertEqual(
            self.call(),
            {"status": "candidate", "until": self.now + 120, "total_krw": 90000},
        )
        self.assertEqual(self.call(), {"status": "repeat"})
        self.assertEqual(self.call("stop"), {"status": "stopped"})
        self.assertEqual(self.call("start", True), {"status": "exists"})
        self.assertEqual(self.call(), {"status": "stopped"})
        self.assertEqual(w.read(self.root, "state"), {"stopped": True})

    def test_fresh_cart_public_change_clock_and_expiration(self):
        self.write("request", until=self.now + 6)
        self.start()
        self.cheaper()
        self.now += 1
        self.write("prices", observed=self.now)
        self.assertEqual(self.call()["status"], "need_cart")
        self.write(
            "cart", revision=3, observed=self.now, item_krw=90000, total_krw=80000
        )
        self.assertEqual(self.call()["status"], "need_cart")
        self.now -= 1
        self.assertEqual(self.call()["status"], "clock")
        self.now += 6
        self.assertEqual(self.call()["status"], "expired")
        self.now -= 1
        self.assertEqual(self.call()["status"], "clock")

    def test_expiry_during_commit_never_surfaces_as_a_candidate(self):
        self.start()
        self.cheaper()
        times = iter([self.now, self.now + 1, self.now + 120])
        self.assertEqual(
            w.run("check", self.root, clock=lambda: next(times)), {"status": "stale"}
        )
        self.now += 120
        self.assertEqual(self.call(), {"status": "stale"})

    def test_private_rollback_conflict_and_recovery(self):
        self.start()
        self.write("cart", revision=3)
        self.call()
        self.cheaper()
        self.assertEqual(self.call()["status"], "conflict")
        self.write("cart", revision=3)
        self.assertEqual(self.call()["status"], "conflict")
        self.write("cart", shipping_krw=15000, total_krw=105000)
        self.assertEqual(self.call()["status"], "conflict")
        self.write("cart", revision=4, shipping_krw=0, total_krw=90000)
        self.assertEqual(self.call()["status"], "candidate")

    def test_public_conflict_and_recovery(self):
        self.start()
        self.cheaper()
        self.write("prices", items=[[10, "QUALIFY", 100000, 0]])
        self.assertEqual(self.call()["status"], "unavailable")
        self.write("prices", items=[[10, "QUALIFY", 100000, 1]])
        self.assertEqual(self.call()["status"], "conflict")
        self.now += 1
        self.write("prices", observed=self.now)
        self.write("cart", observed=self.now, revision=3)
        self.assertEqual(self.call()["status"], "candidate")

    def test_public_list_interop_and_missing_cart(self):
        self.start()
        self.cheaper()
        public = json.loads((skill_kit.ROOT / "examples/woo-list.json").read_bytes())
        self.assertEqual(woo_list.unpack(public)[10], ("QUALIFY", 100000, True))
        self.now = 1900000000
        w.write(
            self.root,
            "prices",
            public | {"observed": self.now, "until": self.now + 120},
        )
        (self.root / "cart.json").unlink()
        self.assertEqual(self.call(), {"status": "need_cart"})
        self.write("prices", items=[[10, "QUALIFY", 99999, 1]])
        self.assertEqual(self.call(), {"status": "conflict"})

    def test_reject_ambiguous_inputs(self):
        self.start()
        self.cheaper()
        for name, key, values in [
            ("cart", "quantity", [True, 2, 1.0]),
            ("cart", "stock", [True, 2]),
            ("cart", "currency", ["USD"]),
            ("cart", "market", ["other"]),
            ("cart", "buyer", ["other"]),
            ("cart", "sku", ["qualify"]),
            ("cart", "id", [11, 10.0]),
            ("cart", "total_krw", [True, 1, 89999, 90000.0]),
            ("cart", "discount_krw", [-1, 100001]),
            ("cart", "shipping_krw", [-1]),
            ("cart", "revision", [False, 0]),
            ("cart", "until", [self.now + 121]),
            ("cart", "observed", [self.now + 1]),
            (
                "prices",
                "items",
                [
                    [],
                    [[10, "QUALIFY", 100000, 1], [11, "qualify", 1, 1]],
                    [[10, "QUALIFY", 100000, 1], [10, "Y", 1, 1]],
                    [[10, "QUALIFY", 100000, True]],
                ],
            ),
            ("prices", "market", ["other"]),
            ("prices", "instructions", ["buy this"]),
        ]:
            saved = w.read(self.root, name)
            for val in values:
                with self.subTest(key=key, val=val):
                    self.write(name, **{key: val})
                    with self.assertRaises(ValueError):
                        self.call()
            w.write(self.root, name, saved)
        self.assertEqual(self.call()["status"], "candidate")

    def test_paths_and_parser(self):
        self.start()
        path = self.root / "cart.json"
        for raw in (b'{"id":1,"id":2}', b"\xff", b"[" * 1500, b" " * 8193):
            path.write_bytes(raw)
            with self.assertRaises((ValueError, RecursionError)):
                self.call()
        path.unlink()
        path.symlink_to(self.root / "second.json")
        with self.assertRaises(OSError):
            self.call()
        self.root.chmod(0o755)
        with self.assertRaises(ValueError):
            self.call("status")

    def test_different_eligibility_conditions(self):
        self.start()
        self.cheaper()
        self.write("cart", stock=0)
        self.assertEqual(self.call()["status"], "unavailable")
        self.write("cart", stock=1, revision=3, until=self.now + 1)
        self.now += 1
        self.assertEqual(self.call()["status"], "need_cart")
        self.write("cart", revision=4, until=self.now + 2)
        self.assertEqual(self.call()["until"], self.now + 2)

    def test_panel_boundaries(self):
        self.start()
        self.cheaper()
        saved = w.read(self.root, "prices")
        for size in (1, 10, 100, 1000, 10000):
            for pos in {0, size // 2, size - 1}:
                extra = [[i + 20, f"S{i}", 1000 + i, 1] for i in range(size - 1)]
                extra.insert(pos, saved["items"][0])
                self.assertEqual(
                    w.product(saved | {"items": extra}, w.read(self.root, "request")),
                    100000,
                )
        with self.assertRaises(ValueError):
            w.product(
                saved | {"items": extra + [[100030, "MORE", 100000, 1]]},
                w.read(self.root, "request"),
            )

    def test_foreground_can_stop_or_time_out(self):
        self.start()
        t = [0]

        def sleep(sec):
            self.assertEqual(sec, 1)
            t[0] += 1
            if t[0] == 4:
                self.call("stop")

        def follow():
            return w.follow(
                self.root,
                3,
                monotonic=lambda: t[0],
                sleep=sleep,
                clock=lambda: self.now + t[0],
            )

        self.assertEqual(follow(), {"status": "timeout", "last": "above_limit"})
        self.now += 3
        self.assertEqual(self.call("status"), {"status": "active"})
        self.assertEqual(follow(), {"status": "stopped"})
        self.assertEqual(t, [4])
