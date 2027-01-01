"""Local corrections change wake times only. Regrade the real two-stage trials."""

import base64
import copy
import hmac
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from threading import Event
from unittest.mock import patch

from optional import retime_check as checks
from tools import retime as r
from tools import retime_kit as kit
from tools.agenda_demo import BASE, Local, offer, policy
from tools.retime_demo import demo

T = 1000 * BASE


def signed(secret, body):
    return base64.b64encode(hmac.digest(secret.encode(), body, "sha256")).decode()


class Watch(unittest.TestCase):
    def setUp(self):
        self.now = T
        self.enterContext(patch.object(r.c, "millis", lambda: self.now))
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.folder / "watch"
        self.key = self.folder / "shop"
        self.secret = "a" * 64
        self.write()
        self.grant = policy()
        self.msg = {
            "product": 11,
            "sku": "LEAD-B",
            "read": BASE + 2,
            "previous": BASE + 180,
            "check_at": BASE + 20,
        }

    def write(self, origin=r.c.LAB):
        self.key.write_bytes(r.c.compact({"origin": origin, "secret": self.secret}))
        self.key.chmod(0o600)

    def begin(self, **opts):
        r.begin(self.home, self.grant, self.key, corrections=True, **opts)

    def observe(self, **opts):
        self.begin(**opts)
        out = r.tick(self.home, lambda _: Local(offer(BASE, BASE + 180, BASE + 210)))
        self.now += 2200
        return out

    def send(self, **edits):
        raw = r.c.compact({"action": r.ACTION, "arg": self.msg | edits})
        return r.receive(self.home, self.key, raw, signed(self.secret, raw))

    def test_explicit_consent(self):
        for flag in (None, False, 1, "yes"):
            with self.assertRaises(ValueError):
                r.begin(self.home, self.grant, self.key, corrections=flag)
        self.assertFalse(self.home.exists())

    def test_key_file(self):
        self.key.chmod(0o644)
        with self.assertRaises(ValueError):
            self.begin()
        self.write()
        other = self.folder / "other"
        other.symlink_to(self.key)
        with self.assertRaises(ValueError):
            r.credential(other)
        os.link(self.key, self.folder / "copy")
        with self.assertRaises(ValueError):
            self.begin()

    def test_wrong_store(self):
        self.write("https://shop.example")
        with self.assertRaises(ValueError):
            self.begin()
        self.assertFalse(self.home.exists())

    def test_rotated_key_requires_reenrollment(self):
        before = self.observe()
        self.secret = "b" * 64
        self.write()
        with self.assertRaises(ValueError):
            self.send()
        self.assertEqual(r.a.pending(self.home), before["next"])

    def test_no_observation_no_correction(self):
        self.begin()
        self.now += 2200
        self.assertEqual(self.send()["state"], "unchanged")
        self.assertEqual(r.a.pending(self.home), T)

    def test_correction_only_changes_clock(self):
        old = self.observe()
        self.assertEqual(old["next"], T + 181000)
        self.assertEqual(self.send(), {"state": "earlier", "next": T + 21000})
        self.assertEqual(self.send()["state"], "unchanged")
        state = r.a.state(self.home)
        self.assertEqual((state["reads"], state["spent"], state["sent"]), (1, 0, False))
        self.assertNotIn(self.secret, (self.home / "watch.json").read_text())
        with patch.object(r.a, "quote") as cart:
            self.assertEqual(r.tick(self.home)["state"], "wait")
            cart.assert_not_called()

    def test_exact_signature_and_unexpected_instructions(self):
        old = self.observe()
        raw = r.c.compact({"action": r.ACTION, "arg": self.msg})
        sig = signed(self.secret, raw)
        for body, code in (
            (raw + b" ", sig),
            (raw, sig[:-1]),
            (raw, "한" * 44),
            (raw, ""),
            (raw, None),
        ):
            with self.assertRaises(ValueError):
                r.receive(self.home, self.key, body, code)
        for body in (
            raw.replace(b'"arg":', b'"arg":{},"arg":'),
            raw.replace(r.ACTION.encode(), b"wc_other"),
            raw + b" " * 520,
        ):
            with self.assertRaises(ValueError):
                r.receive(self.home, self.key, body, signed(self.secret, body))
        for extra in (
            {"url": "https://other.example"},
            {"unit": 1},
            {"product": True},
            {"product": 12},
            {"sku": "LEAD-A"},
            {"read": BASE + 3},
            {"read": BASE + 20},
            {"check_at": BASE + 180},
            {"previous": 1.0},
        ):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.send(**extra)
        self.assertEqual(r.a.pending(self.home), old["next"])

    def test_old_message_does_not_replace_newer(self):
        self.observe()
        self.now = T + 4000
        self.send(read=BASE + 4)
        for row in (
            {"previous": BASE + 20, "read": BASE + 3, "check_at": BASE + 8},
            {"previous": BASE + 180, "read": BASE + 4, "check_at": BASE + 8},
            {"previous": BASE + 20, "read": BASE, "check_at": BASE + 8},
        ):
            self.assertEqual(
                self.send(**row), {"state": "unchanged", "next": T + 21000}
            )
        self.assertEqual(
            self.send(previous=BASE + 20, read=BASE + 4, check_at=BASE + 10)["next"],
            T + 11000,
        )

    def test_chained_before_first_poll(self):
        self.grant.update(cadence=15)
        self.observe()
        self.assertEqual(self.send(), {"next": T + 15000, "state": "tracked"})
        self.assertEqual(
            self.send(previous=BASE + 20, check_at=BASE + 10)["next"], T + 11000
        )

    def test_minimum_interval(self):
        self.grant.update(interval=40)
        self.observe()
        self.assertEqual(self.send()["next"], T + 40000)

    def test_reserved_unless_enabled(self):
        self.grant.update(reads=2)
        old = self.observe()
        self.assertEqual(self.send(), {"next": old["next"], "state": "reserved"})

    def test_last_can_move_only_once_per_notice(self):
        self.grant.update(reads=2)
        self.observe(last=True)
        self.assertEqual(self.send()["next"], T + 21000)
        self.now = T + 21000
        hold = r.tick(
            self.home, lambda _: Local(offer(BASE + 21, BASE + 180, BASE + 210))
        )
        self.assertIsNone(hold["next"])
        self.assertEqual(self.send()["state"], "unchanged")

    def test_grace_edge(self):
        self.observe(late=True)
        self.now = T + 22001
        self.assertEqual(self.send()["state"], "late")
        self.now = T + 23000
        self.assertEqual(
            self.send(check_at=BASE + 21), {"state": "earlier", "next": self.now}
        )

    def test_last_has_no_grace(self):
        self.grant.update(reads=2)
        self.observe(last=True, late=True)
        self.now = T + 20000
        self.assertEqual(self.send()["state"], "late")

    def test_stale(self):
        self.observe()
        self.now = T + 62000
        with self.assertRaises(ValueError):
            self.send(check_at=BASE + 130)
        self.assertEqual(
            self.send(read=BASE + 3, check_at=BASE + 130)["state"], "earlier"
        )

    def test_concurrent_receipts(self):
        self.observe()
        with ThreadPoolExecutor(6) as pool:
            replies = list(pool.map(lambda _: self.send()["state"], range(20)))
        self.assertEqual(replies.count("earlier"), 1)
        self.assertEqual(replies.count("unchanged"), 19)
        self.assertEqual(r.a.state(self.home)["reads"], 1)

    def test_stopped_during_read(self):
        self.begin()
        waiting, go = Event(), Event()

        def fetch(_):
            waiting.set()
            self.assertTrue(go.wait(4))
            return Local(offer(BASE, BASE + 180, BASE + 210))

        with ThreadPoolExecutor(1) as pool:
            cmd = pool.submit(r.tick, self.home, fetch)
            self.assertTrue(waiting.wait(4))
            r.a.stop(self.home)
            go.set()
            with self.assertRaises(ValueError):
                cmd.result(timeout=5)
        self.now += 2200
        with self.assertRaises(ValueError):
            self.send()
        self.assertEqual(r.memory.current(self.home), {"stopped": True})

    def test_no_reuse_after_interrupted_commit(self):
        self.grant.update(cadence=10)
        self.observe()
        self.now = T + 10000
        with self.assertRaises(KeyError):
            r.tick(self.home, lambda _: Local({}))
        self.now += 2000
        self.assertEqual(self.send(read=BASE + 11)["state"], "unchanged")
        self.assertEqual(r.a.state(self.home)["reads"], 2)

    def test_run_polls_revision_without_extra_request(self):
        self.grant.update(cadence=10)
        self.observe()
        sleeps = []

        def sleep(sec):
            self.now += round(sec * 1000)
            sleeps.append(sec)
            if len(sleeps) == 1:
                self.send(check_at=BASE + 3)

        def factory(origin):
            self.assertEqual(origin, self.grant["origin"])
            return Local(offer(self.now // 1000, BASE + 3, BASE + 120, unit=97501))

        with patch.object(r.time, "sleep", sleep):
            result = r.run(self.home, factory)
        self.assertEqual(result["state"], "above")
        self.assertEqual(result["at"], T + 14000)
        self.assertEqual(result["reads"], 3)
        self.assertTrue(all(0 < x <= 0.25 for x in sleeps))

    def test_kit_is_reproducible(self):
        data = kit.package()
        actual = self.folder / kit.ZIP.name
        actual.write_bytes(data)
        self.assertEqual(data, kit.package())
        with zipfile.ZipFile(BytesIO(data)) as z:
            self.assertIn("offerwatch-retime/offerwatch-retime.php", z.namelist())
            self.assertIn("offerwatch-agenda/offerwatch-agenda.php", z.namelist())
            self.assertIn("Agenda.ko.md", z.namelist())
        cli = [sys.executable, "-I", "-B", actual]
        result = json.loads(subprocess.check_output([*cli, "demo"], timeout=10))
        self.assertEqual(result, demo())
        self.assertEqual(result["confirmed_total"], 100000)
        for option in ("--guest-cart", "--recheck", "--corrections"):
            args = [
                x for x in ("--guest-cart", "--recheck", "--corrections") if x != option
            ]
            job = subprocess.run(
                [*cli, "begin", self.home, "--store-key", self.key, *args],
                input=r.c.compact(self.grant),
                capture_output=True,
                check=False,
                timeout=10,
            )
            self.assertEqual(job.returncode, 2)
            self.assertFalse(self.home.exists())


class Evidence(unittest.TestCase):
    def setUp(self):
        self.base = json.loads(checks.lab.REPORT.read_bytes())

    def test_screen_outcomes(self):
        for data, spread, expected in (
            (self.base, False, [2, 3, 6, 2, 4, 3, 5]),
            (json.loads(checks.lab.EXTRA.read_bytes()), True, [3, 2, 0, 0, 2, 4, 2]),
        ):
            results = checks.verify(data, spread=spread)
            self.assertEqual(
                [
                    sum(case["methods"][k]["visible"] > 0 for case in results.values())
                    for k in checks.lab.MODES
                ],
                expected,
            )

    def test_corrupted_observation(self):
        for problem in (
            "shift",
            "number",
            "overlap",
            "wrong",
            "late",
            "traffic",
            "receipt",
            "price",
            "signal",
        ):
            data = copy.deepcopy(self.base)
            lane = data["cases"]["blind"]["lanes"]["move"]
            final = lane["checks"][-1]
            if problem == "shift":
                data["cases"]["blind"]["edit"]["result"]["jobs"][0] += 1
            if problem == "number":
                final["alerts"][0]["number"] = 2
            if problem == "overlap":
                above = data["cases"]["above"]
                above["lanes"]["move"]["checks"][1]["public"][0][1] = (
                    above["finish"] - 1
                )
            if problem == "wrong":
                lane["frames"]["states"][1][1] = "wrong"
            if problem == "late":
                lane["closed"] = final["alerts"][0]["expires"] + 1
            if problem == "traffic":
                final["private"][-1][2] = 400
            if problem == "receipt":
                lane["receive"]["result"]["next"] -= 1
            if problem == "price":
                final["proof"]["unit"] -= 1
            if problem == "signal":
                data["cases"]["blind"]["webhook"]["verified"]["check_at"] += 1
            with self.subTest(problem=problem), self.assertRaises(ValueError):
                checks.verify(data)
