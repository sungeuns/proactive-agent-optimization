"""Only local fixtures and saved screens, no store or network access required."""

import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from optional import revisit_live as lab
from tools import revisit as w
from tools import revisit_kit

SITE = "https://offerwatch.invalid"
B = [11, "LEAD-B"]


def pack(data):
    return json.dumps(data).encode()


class PrivateWatch(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name).resolve() / "watch"
        self.t = 1_800_000_000_000
        self.grant = {
            "origin": SITE,
            "until": self.t // 1000 + 2000,
            "watch": [[*B, 100000]],
        }

    def run_cli(self, op, raw=b"", **kwargs):
        return w.run(self.path, op, raw, clock=lambda: self.t, **kwargs)

    def register(self, **kwargs):
        return self.run_cli("start", pack(self.grant), **kwargs)

    def page(self, value=100000, *, item=B, offset=0):
        s = self.t // 1000 + offset
        return pack(
            {
                "origin": SITE,
                "format": "offerwatch-kr-1",
                "read": s,
                "rows": [[*item, value, 0, s + 900]],
            }
        )

    def receipt(self, batch, value, *, item=B, time=None):
        return {
            "origin": SITE,
            "context": w.CONTEXT,
            "token": batch["token"],
            "quotes": [[*item, self.t if time is None else time, value, 0, 0, value]],
        }

    def submit(self, value, actual=None):
        self.t += 1000
        batch = self.run_cli("plan", self.page(value))
        if not batch["items"]:
            return None
        return self.run_cli("confirm", pack(self.receipt(batch, actual or value)))[
            "alerts"
        ]

    def test_initial_affordable_and_silence(self):
        self.register()
        self.assertEqual(self.submit(99999), [])
        self.assertIsNone(self.submit(99000))
        self.assertEqual(self.submit(110000), [])
        self.assertEqual(self.submit(100000)[0]["number"], 1)
        self.assertIsNone(self.submit(130000))
        self.assertIsNone(self.submit(100000))

    def test_rearm_only_with_real_cart(self):
        self.register(twice=True)
        self.assertEqual(self.submit(110000), [])
        self.assertEqual(self.submit(100000, 102200), [])
        self.assertEqual(self.submit(100000)[0]["number"], 1)
        self.assertEqual(self.submit(103000, 99500), [])
        self.assertIsNone(self.submit(100000))
        self.assertFalse(self.run_cli("plan", self.page(item=[10, "LEAD-A"]))["items"])
        self.assertIsNone(self.submit(100000))
        self.assertEqual(self.submit(110000), [])
        self.assertEqual(self.submit(100000)[0]["number"], 2)
        self.assertIsNone(self.submit(120000))

    def test_revocation_destroys_pending_work(self):
        self.register(twice=True)
        self.submit(110000)
        self.t += 1000
        batch = self.run_cli("plan", self.page())
        self.run_cli("stop")
        self.assertEqual(w.current(self.path), {"stopped": True})
        with self.assertRaises(ValueError):
            self.run_cli("confirm", pack(self.receipt(batch, 100000)))
        with self.assertRaises(ValueError):
            self.run_cli("plan", self.page())
        with self.assertRaises(FileExistsError):
            self.register()

    def test_no_extra_check_without_authorization(self):
        self.register()
        with self.assertRaises(ValueError):
            self.run_cli("plan", direct=True)

    def test_stale_board_wrong_item_and_rollback(self):
        self.register()
        self.submit(120000)
        for bad in (
            self.page(offset=-1),
            self.page(offset=1),
            self.page(offset=-900),
            self.page(item=[11, "OTHER"]),
            self.page().replace(b".invalid", b".example"),
            self.page() + b"x",
            b'{"rows":[],"rows":[]}',
        ):
            with self.assertRaises(ValueError):
                self.run_cli("plan", bad)
        self.t -= 100
        with self.assertRaises(ValueError):
            self.run_cli("plan", self.page())

    def test_expired_confirmation_and_grant(self):
        self.grant["until"] = self.t // 1000 + 45
        self.register()
        batch = self.run_cli("plan", self.page())
        self.t += 30000
        with self.assertRaises(ValueError):
            self.run_cli("confirm", pack(self.receipt(batch, 110000)))
        batch = self.run_cli("plan", self.page())
        self.assertEqual(batch["expires"], self.grant["until"] * 1000)
        self.t += 15000
        with self.assertRaises(ValueError):
            self.run_cli("confirm", pack(self.receipt(batch, 110000)))
        with self.assertRaises(ValueError):
            self.run_cli("plan", self.page())
        self.assertEqual(self.run_cli("stop"), {"stopped": True})

    def test_wrong_receipt_never_updates_the_baseline(self):
        self.register()
        self.submit(110000)
        self.t += 1000
        for error in (
            {"origin": "https://other.invalid"},
            {"context": "USD"},
            {"token": "x"},
            {"extra": 1},
            {"quotes": [[*B, self.t, 97000, 2500, 500, 99500]]},
            {"quotes": [[*B, self.t, 97000, 2500, False, 99500]]},
            {"quotes": [[*B, self.t, 97000, 2500, -1, 99499]]},
            {"quotes": [[*B, self.t, 97000, 2500, 0, 99500]] * 2},
            {"quotes": [[10, "LEAD-A", self.t, 1, 0, 0, 1]]},
            {"quotes": [[*B, self.t - 1, 1, 0, 0, 1]]},
            {"quotes": [[*B, self.t + 1, 1, 0, 0, 1]]},
        ):
            batch = self.run_cli("plan", self.page())
            reply = self.receipt(batch, 99500)
            with self.assertRaises(ValueError):
                self.run_cli("confirm", pack(reply | error))
            with self.assertRaises(ValueError):
                self.run_cli("confirm", pack(reply))
        self.assertEqual(self.submit(99999)[0]["number"], 1)

    def test_duplicate_token_superseded_and_concurrent_processes(self):
        self.register(twice=True)
        self.submit(110000)
        self.t += 1000
        old = self.run_cli("plan", self.page())
        latest = self.run_cli("plan", self.page())
        self.assertNotEqual(old["token"], latest["token"])
        with self.assertRaises(ValueError):
            self.run_cli("confirm", pack(self.receipt(old, 99000)))
        batch = self.run_cli("plan", self.page())
        raw = pack(self.receipt(batch, 99000))

        def submit(_):
            try:
                return len(self.run_cli("confirm", raw)["alerts"])
            except ValueError:
                return 0

        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(pool.map(submit, range(32))), 1)
        self.assertIsNone(self.submit(99000))

    def test_multi_sku_partial_replies_are_atomic(self):
        self.grant["watch"].append([12, "LEAD-C", 110000])
        self.register(direct=True)
        for price, expected in [(120000, []), (100000, [11])]:
            self.t += 1
            batch = self.run_cli("plan", direct=True)
            self.assertEqual(batch["items"], [B, [12, "LEAD-C"]])
            reply = self.receipt(batch, price)
            self.assertEqual(
                [r["id"] for r in self.run_cli("confirm", pack(reply))["alerts"]],
                expected,
            )
        self.assertEqual(self.run_cli("plan", direct=True)["items"], [[12, "LEAD-C"]])

    def test_private_folder_and_grant_validation(self):
        self.grant["watch"] = [[1, "FIRST", 12345]]
        self.register()
        self.assertEqual((self.path / "watch.json").stat().st_mode & 0o777, 0o600)
        self.path.chmod(0o755)
        with self.assertRaises(ValueError):
            self.run_cli("plan", self.page())
        self.path.chmod(0o700)
        (self.path / "watch.json").chmod(0o640)
        with self.assertRaises(ValueError):
            self.run_cli("plan", self.page())
        (self.path / "watch.json").chmod(0o600)
        self.assertEqual(self.run_cli("stop"), {"stopped": True})

    def test_stop_preserves_unrelated_files(self):
        self.path.mkdir(mode=0o700)
        unrelated = self.path / "watch.json"
        unrelated.write_bytes(b'{"owner":"other app"}')
        unrelated.chmod(0o600)
        with self.assertRaises(ValueError):
            self.run_cli("stop")
        self.assertEqual(unrelated.read_bytes(), b'{"owner":"other app"}')

    def test_portable_demo_and_arbiter(self):
        kit = self.path.parent / "OfferWatch-Revisit.zip"
        kit.write_bytes(revisit_kit.package())
        exe = [sys.executable, "-I", "-B", kit]
        demo = json.loads(subprocess.check_output([*exe, "demo"], cwd=self.path.parent))
        self.assertEqual(demo["once"], [3])
        self.assertEqual(demo["twice"], [3, 8])
        self.assertFalse(self.path.exists())
        for flag in ["--t", "--d", "--twic"]:
            bad = subprocess.run(
                [*exe, "start", self.path, flag],
                check=False,
                input=pack(self.grant),
                capture_output=True,
            )
            self.assertEqual(bad.returncode, 2)
            self.assertFalse(self.path.exists())
        code = subprocess.run(
            check=False,
            args=[*exe, "start", self.path],
            input=b'{"token":"never-log-this"}',
            capture_output=True,
        )
        self.assertEqual(code.returncode, 2)
        self.assertEqual(code.stdout, b"")
        self.assertNotIn(b"never-log", code.stderr)


class ScreenTrials(unittest.TestCase):
    def test_rebuild_pages_carts_and_pixel_grades(self):
        for delayed, path in ((False, lab.FIRST), (True, lab.SECOND), (True, lab.OUT)):
            data = json.loads(path.read_bytes())
            summary = lab.verify(data, delayed=delayed, second=path == lab.SECOND)
            self.assertEqual([summary[a]["hits"] for a in lab.ARMS], [1, 2, 2, 0, 2])
            self.assertEqual([summary[a]["carts"] for a in lab.ARMS], [2, 4, 4, 1, 8])
            self.assertEqual(sum(v["unknown"] for v in summary.values()), 0)
            self.assertEqual(summary["cached"]["miss"], 2)
            self.assertEqual(summary["once"]["steps"][6]["state"], "quiet")
            self.assertTrue(
                all(v >= (23000 if delayed else 0) for v in summary["json"]["lags"])
            )

    def test_tampering_rejected(self):
        for field in ("bytes", "checked", "digest", "cart", "alerts"):
            data = json.loads(lab.OUT.read_bytes())
            data["steps"][2]["runs"][0]["html"][field] = 0
            with self.assertRaises(ValueError):
                lab.verify(data)

    def test_missing_and_wrong_display_are_distinct(self):
        for trace, outcome in (([[0, "blank"]], "miss"), (None, "incorrect")):
            data = json.loads(lab.OUT.read_bytes())
            sample = data["steps"][2]["samples"][1]
            if trace:
                sample["states"] = trace
            else:
                sample["states"][1][1] = "wrong"
            score = lab.verify(data)["json"]
            self.assertEqual(
                (score[outcome], score["hits"], score["unknown"]), (1, 1, 0)
            )

    def test_ambiguous_is_not_a_success(self):
        data = json.loads(lab.OUT.read_bytes())
        data["steps"][2]["samples"][1]["states"][1][1] = "unknown"
        score = lab.verify(data)["json"]
        self.assertEqual((score["unknown"], score["hits"]), (1, 1))
