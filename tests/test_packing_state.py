"""Watch lifecycle and durable debits. All network and cart outcomes are isolated."""

import json
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tools import packing as app

BASE = 1_900_000_000
NOW = BASE * 1000


def policy():
    return {
        "origin": "https://shop.example",
        "watch": [[13, "C", 100000], [11, "A", 100000], [12, "B", 100000]],
        "shipping": 2500,
        "lead": 7,
        "times": [BASE + 6, BASE + 11, BASE + 26],
        "until": BASE + 90,
    }


def isolated(root, script, *args, stdin=b""):
    return subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            "import sys;sys.path.insert(0,sys.argv.pop(1));from tools import packing as a;"
            + script,
            str(Path(app.__file__).resolve().parents[1]),
            *map(str, args),
        ],
        input=stdin,
        cwd=root,
        capture_output=True,
        timeout=10,
        check=False,
    )


class PackingLifecycle(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.root / "watch"
        self.clock = self.enterContext(patch.object(app.c, "millis", return_value=NOW))
        self.factory = Mock(return_value=SimpleNamespace(traffic=[]))
        self.collect = self.enterContext(patch.object(app, "collect", return_value=[]))
        self.choices = self.enterContext(
            patch.object(app, "candidates", return_value=[])
        )
        self.trial = self.enterContext(
            patch.object(app, "trial", return_value={"state": "empty"})
        )

    def arm(self, **kwargs):
        return app.begin(self.home, policy(), **kwargs)

    def tick(self, offset):
        self.clock.return_value = NOW + offset
        return app.tick(self.home, self.factory)

    def stored(self):
        return app.memory.current(self.home)

    def test_private_persistent_registration_refuses_replacement(self):
        self.assertEqual(
            self.arm(), {"created": NOW, "next": NOW + 6000, "state": "armed"}
        )
        for path, mode in (
            (self.home, 0o700),
            (self.home / "flight", 0o700),
            (self.home / "watch.json", 0o600),
        ):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), mode)
        initial = self.stored()
        self.assertEqual(initial["policy"], policy())
        self.assertEqual(initial["mode"], "cart")
        with self.assertRaises(FileExistsError):
            app.begin(self.home, policy() | {"shipping": 0})
        self.assertEqual(self.stored(), initial)
        self.assertEqual(self.tick(5999)["state"], "wait")
        self.assertEqual(app.pending(self.home), NOW + 6000)
        self.factory.assert_not_called()

    def test_refuse_invalid_consent_before_creating_state(self):
        p = policy()
        for change in (
            {"times": []},
            {"times": [BASE]},
            {"times": [BASE + 3, BASE + 7]},
            {"times": [BASE + 84]},
            {"times": [BASE + i * 5 for i in range(1, 102)], "until": BASE + 700},
            {"watch": []},
            {"watch": [p["watch"][0]] * 2},
            {"watch": [[i, f"A{i}", 100000] for i in range(1, 12)]},
            {"until": BASE + 30 * 86400 + 1},
            {"shipping": True},
            {"lead": 5},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                app.begin(self.home, p | change)
            self.assertFalse(self.home.exists())

    def test_ten_items_and_registered_last_lead_boundary(self):
        p = policy() | {
            "watch": [[i, f"A{i}", 100000] for i in range(1, 11)],
            "until": BASE + 33,
        }
        app.begin(self.home, p)
        self.clock.return_value = NOW + 26000
        self.assertEqual(app.pending(self.home), NOW + 6000)
        self.assertIsNone(self.tick(26000)["next"])
        self.collect.assert_called_once()

    def test_lab_controls_not_allowed_on_live_watch(self):
        for mode in set(app.MODES) - {"cart"}:
            for lab in (True, False):
                with self.subTest(mode=mode, lab=lab), self.assertRaises(ValueError):
                    self.arm(mode=mode, lab=lab)
        app.begin(self.home, policy() | {"origin": app.c.LAB}, mode="html", lab=True)
        with self.assertRaises(ValueError):
            self.tick(6000)
        self.factory.assert_not_called()
        self.assertEqual(self.stored()["index"], 0)

    def test_resume_coalesces_due_slots_and_keeps_next(self):
        self.arm()
        outcome = self.tick(11000)
        self.assertEqual(outcome["next"], NOW + 26000)
        self.assertEqual((self.stored()["index"], self.stored()["spent"]), (2, 0))
        self.assertEqual(self.tick(25999)["state"], "wait")
        self.assertIsNone(self.tick(27000)["next"])
        self.assertIsNone(app.pending(self.home))
        self.assertEqual(self.tick(27000)["state"], "done")
        self.assertEqual(self.collect.call_count, 2)
        self.trial.assert_not_called()

    def test_expiry_extinguishes_all_slots_and_rejects_rollback(self):
        self.arm()
        self.clock.return_value = NOW + 83001
        self.assertIsNone(app.pending(self.home))
        self.assertEqual(self.tick(83001)["state"], "expired")
        self.assertEqual(self.stored()["index"], 3)
        self.clock.return_value -= 1
        for get in (app.pending, lambda path: app.tick(path, self.factory)):
            with self.assertRaises(ValueError):
                get(self.home)
        self.factory.assert_not_called()

    def test_public_failure_burns_slot_not_cart(self):
        self.arm()
        self.collect.side_effect = [ConnectionResetError(), []]
        with self.assertRaises(ConnectionResetError):
            self.tick(6000)
        self.assertEqual((self.stored()["index"], self.stored()["spent"]), (1, 0))
        self.assertEqual(app.pending(self.home), NOW + 11000)
        self.assertEqual(self.tick(6000)["state"], "wait")
        self.assertEqual(self.tick(11000)["next"], NOW + 26000)
        self.assertEqual(self.collect.call_count, 2)
        self.trial.assert_not_called()

    def test_connection_factory_failure_not_replayed(self):
        self.arm()
        self.factory.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.tick(13000)
        self.assertEqual(self.tick(13000)["next"], NOW + 26000)
        self.factory.assert_called_once()
        self.collect.assert_not_called()

    def test_public_clock_budget_is_checked_after_read(self):
        self.arm()
        self.choices.return_value = [13]

        def delayed(*args):
            self.clock.return_value += app.n.AGE
            return []

        self.collect.side_effect = delayed
        with self.assertRaises(ValueError):
            self.tick(6000)
        self.assertEqual(self.stored()["spent"], 0)
        self.trial.assert_not_called()

    def test_crossing_lead_in_public_fetch_prevents_debit(self):
        self.arm()
        self.choices.return_value = [13]

        def delayed(*args):
            self.clock.return_value += 1
            return []

        self.collect.side_effect = delayed
        result = self.tick(83000)
        self.assertEqual((result["state"], result["spent"]), ("short", 0))
        self.trial.assert_not_called()

    def test_private_failure_debit_persists_across_later_slots(self):
        self.arm()
        self.choices.return_value = [13]

        def disconnect(*args, **kwargs):
            self.assertEqual(self.stored()["spent"], 1)
            self.assertIsNone(app.pending(self.home))
            raise ConnectionAbortedError()

        self.trial.side_effect = disconnect
        with self.assertRaises(ConnectionAbortedError):
            self.tick(6000)
        self.assertEqual(self.tick(26000)["state"], "done")
        self.factory.assert_called_once()
        self.trial.assert_called_once()

    def test_competing_workers_only_one_quote(self):
        self.arm()
        self.clock.return_value = NOW + 6000
        self.choices.return_value = [13]
        barrier = threading.Barrier(4)

        def worker(_):
            barrier.wait(timeout=5)
            return app.tick(self.home, self.factory)

        with ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(worker, range(4)))
        self.assertEqual(sum(r["state"] == "done" for r in replies), 3)
        self.trial.assert_called_once()
        self.collect.assert_called_once()
        self.assertEqual(self.stored()["spent"], 1)

    def test_stop_during_public_read_drops_result_and_wipes_policy(self):
        self.arm()

        def revoked(*args):
            self.assertEqual(app.stop(self.home)["hide"], [1])
            return []

        self.collect.side_effect = revoked
        with self.assertRaises(ValueError):
            self.tick(6000)
        self.assertEqual(self.stored(), {"stopped": True})
        with self.assertRaises(ValueError):
            app.pending(self.home)
        self.clock.return_value = NOW + 6001
        replacement = policy() | {"times": [BASE + 20]}
        with self.assertRaises(FileExistsError):
            app.begin(self.home, replacement)
        self.trial.assert_not_called()

    def test_stop_while_cart_in_flight_wins_before_completion(self):
        self.arm()
        self.choices.return_value = [13]
        entered = threading.Event()
        release = threading.Event()

        def blocked(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(timeout=5))
            return {"state": "empty"}

        self.trial.side_effect = blocked
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.tick, 6000)
            try:
                self.assertTrue(entered.wait(timeout=5))
                self.assertEqual(app.stop(self.home)["state"], "stopped")
            finally:
                release.set()
            with self.assertRaises(ValueError):
                future.result(timeout=5)
        self.assertEqual(self.stored(), {"stopped": True})
        with self.assertRaises(ValueError):
            self.tick(26000)
        self.trial.assert_called_once()

    def test_corrupt_index_or_format_cannot_consume_slot(self):
        self.arm()
        original = self.stored()
        for change in (
            {"index": -1},
            {"index": 4},
            {"index": True},
            {"spent": 3},
            {"spent": False},
            {"second": 1},
            {"spent": 2},
            {"mode": "refresh", "second": True},
            {"format": "other"},
        ):
            with app.memory.exclusive(self.home) as fd:
                app.memory.save(self.home, fd, original | change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.tick(6000)
        self.factory.assert_not_called()

    def test_unwritable_debit_prevents_cart(self):
        self.arm()
        self.choices.return_value = [13]
        save = app.memory.save

        def fail(folder, fd, state):
            if state.get("spent"):
                raise OSError("save unavailable")
            return save(folder, fd, state)

        with (
            patch.object(app.memory, "save", side_effect=fail),
            self.assertRaises(OSError),
        ):
            self.tick(6000)
        self.assertEqual((self.stored()["spent"], self.stored()["index"]), (0, 1))
        self.trial.assert_not_called()

    def test_process_exit_during_public_read_keeps_only_future_slots(self):
        self.arm()
        result = isolated(
            self.root,
            "import os;from types import SimpleNamespace;from pathlib import Path;"
            f"a.c.millis=lambda:{NOW + 11000};a.collect=lambda *args:os._exit(42);"
            "a.tick(Path(sys.argv[1]),lambda origin:SimpleNamespace(traffic=[]))",
            self.home,
        )
        self.assertEqual(result.returncode, 42, result.stderr)
        self.assertEqual((self.stored()["index"], self.stored()["spent"]), (2, 0))
        self.assertEqual(self.tick(11000)["state"], "wait")
        self.assertEqual(app.pending(self.home), NOW + 26000)
        self.assertIsNone(self.tick(26000)["next"])
        self.factory.assert_called_once()

    def test_process_exit_after_cart_debit_blocks_all_restart_attempts(self):
        self.arm(second=True)
        # This child never constructs a transport. Drop the process without
        # unwinding the flight lock once the private call is reached.
        result = isolated(
            self.root,
            "import os;from types import SimpleNamespace;from pathlib import Path;"
            f"a.c.millis=lambda:{NOW + 6000};a.collect=lambda *args:[];"
            "a.candidates=lambda *args:[13];a.trial=lambda *args,**kw:os._exit(41);"
            "a.tick(Path(sys.argv[1]),lambda origin:SimpleNamespace(traffic=[]))",
            self.home,
        )
        self.assertEqual(result.returncode, 41, result.stderr)
        self.assertEqual(self.stored()["spent"], 1)
        self.assertEqual(self.tick(26000)["state"], "done")
        self.assertIsNone(app.pending(self.home))
        self.factory.assert_not_called()

    def test_optional_permission_is_separate_and_strict(self):
        with self.assertRaises(ValueError):
            self.arm(second=1)
        with self.assertRaises(ValueError):
            app.begin(
                self.home,
                policy() | {"origin": app.c.LAB},
                "html",
                lab=True,
                second=True,
            )
        self.assertFalse(self.home.exists())
        self.arm()
        self.assertIs(self.stored()["second"], False)

    def test_sole_concurrent_registration(self):
        def register(cost):
            try:
                app.begin(self.home, policy() | {"shipping": cost})
                return cost
            except FileExistsError:
                return None

        with ThreadPoolExecutor(3) as pool:
            claimed = [
                v for v in pool.map(register, (1200, 2000, 3000)) if v is not None
            ]
        self.assertEqual(claimed, [self.stored()["policy"]["shipping"]])

    def test_run_sleeps_in_bounded_intervals_and_exhausts_empty_list(self):
        self.arm()
        step = app.tick

        def advance(delta):
            self.assertTrue(0 < delta <= 1)
            self.clock.return_value += round(1000 * delta)

        with (
            patch.object(app.time, "sleep", side_effect=advance),
            patch.object(app, "tick", side_effect=lambda h: step(h, self.factory)),
        ):
            self.assertIsNone(app.run(self.home)["next"])
            self.assertEqual(app.run(self.home)["state"], "done")
        self.assertEqual(self.clock.return_value, NOW + 26000)
        self.assertEqual(self.collect.call_count, 3)
        self.trial.assert_not_called()

    def test_revoked_between_private_calls(self):
        self.arm()
        self.choices.return_value = [13]

        def revoked(fetch, policy, mode, rows, created, active, *args, **kwargs):
            active()
            app.stop(self.home)
            active()
            self.fail("renewed a revoked watch")

        self.trial.side_effect = revoked
        with self.assertRaises(ValueError):
            self.tick(6000)
        self.trial.assert_called_once()
        self.assertEqual(self.stored(), {"stopped": True})

    def test_cli_new_process_for_every_step_requires_both_consents(self):
        def command(action, *flags, code=0):
            proc = isolated(
                self.root,
                f"a.c.millis=lambda:{NOW};a.c.HTTPS=lambda *args:sys.exit(43);a.main()",
                action,
                self.home,
                *flags,
                stdin=app.c.compact(policy()),
            )
            self.assertEqual(proc.returncode, code, proc.stderr)
            if code:
                self.assertNotIn(b"shop.example", proc.stderr)
                self.assertFalse(proc.stdout)
                return None
            return json.loads(proc.stdout)

        for flags in (
            ("--guest-cart",),
            ("--share-list",),
            ("--guest-cart", "--share-list", "--second-cart"),
        ):
            command("begin", *flags, code=2)
            self.assertFalse(self.home.exists())
        armed = command(
            "begin", "--guest-cart", "--share-list", "--second-cart-on-rerank"
        )
        self.assertIs(self.stored()["second"], True)
        self.assertEqual(command("pending")["next"], armed["next"])
        self.assertEqual(
            command("tick"),
            {"state": "wait", "next": NOW + 6000, "alerts": [], "hide": []},
        )
        self.assertEqual(
            command("stop"),
            {"state": "stopped", "next": None, "alerts": [], "hide": [1]},
        )
        command("tick", code=2)
        self.assertEqual(self.stored(), {"stopped": True})
