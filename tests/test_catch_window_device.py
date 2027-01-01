"""Independent interval subset enumeration and private-device lifecycle checks."""

import itertools
import random
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from optional import catch_window as lab
from tools import offerwatch_catch_window as w
from tools import offerwatch_catch_window_device as device

BASE = 1800000000000
PERIOD = 8000


def stamp(i):
    return BASE + i * PERIOD


def slot(i):
    return {"at_ms": stamp(i)}


def item(key, start, end):
    return {"sku": key, "start_ms": start, "end_ms": end}


def independent(rows, p, after, remaining):
    """Enumerate complete subsets using the time constraints, without bit masks."""

    def covered(t):
        return {
            row["sku"]
            for row in rows
            if row["sku"] in p["skus"]
            and t >= after
            and t - row["start_ms"] >= p["settle_ms"]
            and t + p["grace_ms"] + p["reserve_ms"] < min(row["end_ms"], p["until_ms"])
        }

    lookup = {t: covered(t) for t in p["slots_ms"]}
    subsets = (
        seq
        for k in range(remaining + 1)
        for seq in itertools.combinations(p["slots_ms"], k)
    )

    def rank(seq):
        names = set().union(*(lookup[s] for s in seq))
        return -len(names), len(seq), seq

    chosen = min(subsets, key=rank)
    seen = set()
    out = []
    for t in chosen:
        out.append({"at_ms": t, "skus": sorted(lookup[t] - seen)})
        seen.update(lookup[t])
    return {"watched": len(p["skus"]), "schedule": out, "covered": len(seen)}


class Planner(unittest.TestCase):
    def test_irregular_slots_and_partial_schedules(self):
        rng = random.Random(240412)
        for index in range(400):
            slots = [BASE]
            for _ in range(rng.randrange(9)):
                slots.append(slots[-1] + rng.randint(15000, 45000))
            size = rng.randint(1, 12)
            full = []
            for j in range(size):
                a = rng.randint(BASE - 12000, slots[-1] + 10000)
                full.append(item(f"X{j:02d}", a, a + rng.randint(1, 70000)))
            p = lab.policy(full, slots, rng.randint(1, min(len(slots), 5)))
            p["settle_ms"] = rng.randrange(4001)
            p["reserve_ms"] = rng.randint(3000, 10000)
            p["grace_ms"] = rng.randrange(1500)
            p["until_ms"] = slots[-1] + rng.randint(1, 25000)
            rows = [row for row in full if rng.random() < 0.75] + [
                item("XX", BASE - 15000, slots[-1] + 100000)
            ]
            remaining = rng.randint(0, p["visits"])
            after = rng.randint(BASE - 16000, slots[-1] + 1)
            with self.subTest(index=index):
                self.assertEqual(
                    w.plan(rows, p, after_ms=after, visits=remaining),
                    independent(rows, p, after, remaining),
                )

    def test_settle_and_strict_finish_deadline(self):
        rows = [
            item("A", BASE - 1000, BASE + 5501),
            item("B", BASE - 1000, BASE + 5500),
            item("C", BASE - 999, BASE + 6000),
        ]
        p = lab.policy(rows, [BASE], 1)
        self.assertEqual(w.plan(rows, p)["schedule"], [{"at_ms": BASE, "skus": ["A"]}])
        self.assertEqual(w.plan(rows, p | {"until_ms": BASE + 5500})["covered"], 0)
        self.assertEqual(w.plan(rows, p, visits=0)["schedule"], [])
        self.assertEqual(w.plan(rows, p, after_ms=BASE + 1)["schedule"], [])
        with self.assertRaises(ValueError):
            w.plan(rows, p, visits=2)

    def test_minimum_visits_then_earlier_tie_break(self):
        rows = lab.rows(((0, 1), (1, 3), (3, 5)), BASE, PERIOD)
        p = lab.policy(rows, [stamp(i) for i in range(6)], 3)
        self.assertEqual(
            w.plan(rows, p)["schedule"],
            [slot(0) | {"skus": ["WX-1"]}, slot(3) | {"skus": ["WX-2", "WX-3"]}],
        )
        self.assertEqual(
            w.plan(rows[:2], p)["schedule"], [slot(1) | {"skus": ["WX-1", "WX-2"]}]
        )

    def test_largest_supported_scope_and_sparse_bit_positions(self):
        rows = [item(f"S{i:03d}", BASE - 2000, stamp(192)) for i in range(256)]
        p = lab.policy(rows, [stamp(i) for i in range(192)], 16)
        self.assertEqual(
            w.plan([rows[0], rows[-1]], p)["schedule"],
            [slot(0) | {"skus": ["S000", "S255"]}],
        )
        self.assertEqual(w.plan(rows, p)["covered"], 256)
        with self.assertRaises(ValueError):
            w.plan(rows + [item("Z", BASE - 2000, stamp(192))], p)

    def test_same_visible_utc_and_json_dates(self):
        rows = [item("a", 1, 123456), item("b", BASE + 1, w.MAX)]
        raw = w.visible(rows).encode()
        self.assertEqual(w.from_html(raw), w.validate(w.read(w.encode(rows).encode())))
        for fragment in (
            raw.replace(b".001Z", b".002Z", 1),
            raw.replace(b"Z", b"+00:00", 1),
            raw + b" ",
            raw.replace(b"<article>", b"<article hidden>"),
        ):
            with self.assertRaises(ValueError):
                w.from_html(fragment)

    def test_no_extra_authority_or_duplicate_keys(self):
        for raw in (
            b'{"sku":"A","sku":"B"}',
            b'{"start_ms":1.2}',
            b"NaN",
            b" " * 131073,
        ):
            with self.assertRaises(ValueError):
                w.read(raw)
        one = item("A", BASE, stamp(5))
        for rows in (
            [one, one],
            [one | {"url": "example"}],
            [one | {"sku": "X/Y"}],
            [one | {"end_ms": True}],
            [one | {"end_ms": BASE}],
        ):
            with self.assertRaises(ValueError):
                w.validate(rows)

    def test_policy_rejects_missing_consent_and_overlapping_grace(self):
        rows = lab.rows(lab.GROUPS, BASE, PERIOD)
        p = lab.policy(rows, [BASE, stamp(1)], 2)
        for patch_data in (
            {"consent": 1},
            {"consent": False},
            {"reserve_ms": 2999},
            {"visits": True},
            {"visits": 3},
            {"skus": ["A", "A"]},
            {"slots_ms": [BASE, BASE + 500]},
            {"until_ms": stamp(1)},
        ):
            with self.assertRaises(ValueError):
                w.plan(rows, p | patch_data)


class Device(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "private.db"
        self.rows = lab.rows(lab.GROUPS, BASE, PERIOD)
        self.policy = lab.policy(self.rows, [stamp(i) for i in range(8)], 2)
        self.init = {"policy": self.policy, "rows": self.rows}

    def call(self, t, op="take", data=None):
        return device.device(self.path, op, data, clock=lambda: t)

    def start(self, rows=None):
        return self.call(
            BASE - 1, "start", self.init if rows is None else self.init | {"rows": rows}
        )

    def assert_guard(self, act, t, expected):
        result = self.call(t, "guard", {"ticket": act["ticket"]})
        self.assertEqual(result["status"], expected)
        if expected == "current":
            self.assertEqual(result["until_ms"], act["until_ms"])

    def test_restart_after_each_command_and_wallet(self):
        initial = self.start()
        self.assertEqual(initial["covered"], 6)
        self.assertEqual(
            initial["schedule"],
            [
                slot(2) | {"skus": ["WX-1", "WX-2", "WX-3"]},
                slot(5) | {"skus": ["WX-4", "WX-5", "WX-6"]},
            ],
        )
        self.assertEqual(self.call(stamp(2) - 1), initial)
        a = self.call(stamp(2) + 500)
        self.assertEqual(a["left"], 1)
        self.assert_guard(a, stamp(2) + 500, "current")
        self.assertEqual(self.call(stamp(2) + 500)["status"], "planned")
        self.assert_guard(a, a["until_ms"] - 1, "current")
        self.assert_guard(a, a["until_ms"], "spent")
        b = self.call(stamp(5))
        self.assertEqual(b["left"], 0)
        self.assertEqual(b["skus"], initial["schedule"][1]["skus"])
        self.assertEqual(self.call(stamp(5))["status"], "spent")
        self.assert_guard(b, stamp(5), "current")
        self.assert_guard(a, stamp(5), "spent")

    def test_one_ms_late_replans_without_charging(self):
        self.start()
        late = self.call(stamp(2) + 501)
        self.assertEqual((late["left"], late["covered"]), (2, 5))
        self.assertEqual([r["at_ms"] for r in late["schedule"]], [stamp(3), stamp(5)])
        self.assertEqual(self.call(stamp(3))["skus"], ["WX-2", "WX-3", "WX-4", "WX-5"])
        self.assertEqual(self.call(stamp(5))["skus"], ["WX-6"])

    def test_reject_ticket_overlap_and_allow_exact_handoff(self):
        # The first ticket can remain usable at visit + grace + reserve.
        rows = [item("A", BASE - 1000, BASE + 5501), item("B", BASE, BASE + 20000)]
        for gap in (501, 1000, 5499, 5500):
            config = lab.policy(rows, [BASE, BASE + gap], 2)
            with self.subTest(gap=gap), self.assertRaises(ValueError):
                self.call(BASE - 1, "start", {"policy": config, "rows": rows})
            self.assertFalse(self.path.exists())
        config = lab.policy(rows, [BASE, BASE + 5501], 2)
        self.call(BASE - 1, "start", {"policy": config, "rows": rows})
        first = self.call(BASE + 500)
        self.assertEqual(first["skus"], ["A"])
        self.assertEqual(first["until_ms"], BASE + 5501)
        self.assert_guard(first, BASE + 5500, "current")
        second = self.call(BASE + 5501)
        self.assertEqual(second["skus"], ["B"])
        self.assert_guard(first, BASE + 5501, "spent")
        self.assert_guard(second, BASE + 5501, "current")

    def test_invalid_ticket_and_start_retry_do_not_consume_pending(self):
        self.start()
        a = self.call(stamp(2))
        self.assert_guard({"ticket": "not-issued"}, stamp(2), "spent")
        with self.assertRaises(FileExistsError):
            self.start()
        self.assert_guard(a, stamp(2), "current")

    def test_cancellation_racing_duplicate_workers_cannot_leave_a_valid_ticket(self):
        self.start()
        with ThreadPoolExecutor(max_workers=6) as pool:
            commands = ["take"] * 3 + ["cancel"] + ["take"] * 3
            results = list(pool.map(self.call, [stamp(2)] * len(commands), commands))
        self.assertEqual(results[3], {"status": "cancelled"})
        tickets = [row for row in results if row["status"] == "check"]
        self.assertLessEqual(len(tickets), 1)
        for ticket in tickets:
            self.assert_guard(ticket, stamp(2), "cancelled")
        self.assertEqual(self.call(stamp(2)), {"status": "cancelled"})

    def test_all_missed_then_consent_expires(self):
        self.start()
        self.assertEqual(self.call(stamp(7) + 501), {"status": "empty", "left": 2})
        self.assertEqual(self.call(self.policy["until_ms"]), {"status": "expired"})
        self.assertEqual(self.call(BASE, "replace", self.rows), {"status": "expired"})
        self.assertNotIn(b"WX-1", self.path.read_bytes())

    def test_cancel_retires_ticket_and_cannot_be_reopened(self):
        self.start()
        a = self.call(stamp(2))
        self.assertEqual(self.call(stamp(2), "cancel"), {"status": "cancelled"})
        self.assert_guard(a, stamp(2), "cancelled")
        self.assertEqual(
            self.call(stamp(5), "replace", self.rows)["status"], "cancelled"
        )
        self.assertEqual(self.call(stamp(5))["status"], "cancelled")
        with self.assertRaises(FileExistsError):
            self.start()
        self.assertNotIn(b"WX-1", self.path.read_bytes())

    def test_clock_rollback_revokes_without_refunding(self):
        self.start()
        a = self.call(stamp(2))
        self.assert_guard(a, stamp(2) - 1, "clock_rollback")
        self.assert_guard(a, stamp(2), "spent")
        r = self.call(stamp(2), "next")
        self.assertEqual(r["left"], 1)
        self.assertEqual(r["covered"], 3)

    def test_replacement_withdrawal_and_unwatched_sku(self):
        hidden = item("ZZ-PRIVATE", BASE - 5000, stamp(7))
        r = self.start([hidden])
        self.assertEqual(r, {"status": "empty", "left": 2})
        self.assertNotIn(b"ZZ-PRIVATE", self.path.read_bytes())
        r = self.call(BASE, "replace", self.rows)
        self.assertEqual(r["covered"], 6)
        a = self.call(stamp(2))
        self.assertEqual(
            self.call(stamp(2), "replace", []), {"status": "empty", "left": 1}
        )
        self.assert_guard(a, stamp(2), "spent")
        r = self.call(stamp(2), "replace", self.rows)
        self.assertEqual(r["covered"], 3)
        self.assertEqual(r["left"], 1)
        self.assertEqual(r["schedule"][0]["at_ms"], stamp(5))

    def test_invalid_replacement_rolls_back(self):
        self.start()
        a = self.call(stamp(2))
        with self.assertRaises(ValueError):
            self.call(stamp(2), "replace", self.rows + self.rows)
        self.assert_guard(a, stamp(2), "current")
        self.assertEqual(self.call(stamp(3), "next")["covered"], 3)

    def test_concurrent_duplicate_wakes(self):
        self.start()
        with ThreadPoolExecutor(max_workers=6) as pool:
            for index in (2, 5):
                results = list(pool.map(self.call, [stamp(index)] * 12))
                self.assertEqual(sum(r["status"] == "check" for r in results), 1)
                issued = next(r for r in results if r["status"] == "check")
                self.assert_guard(issued, stamp(index), "current")
                self.assertEqual({r["left"] for r in results}, {int(index == 2)})

    def test_wait_rechecks_cancellation(self):
        self.start()
        fake_time = BASE
        sleeps = []

        def wait(seconds):
            sleeps.append(seconds)
            original(self.path, "cancel", clock=lambda: fake_time)

        original = device.device

        def status_without_reentry(path, op):
            return original(path, op, clock=lambda: fake_time)

        with (
            patch.object(device, "time", SimpleNamespace(sleep=wait)),
            patch.object(device, "now", lambda: fake_time),
            patch.object(device, "device", status_without_reentry),
        ):
            r = device.wait(self.path)
        self.assertEqual(r, {"status": "cancelled"})
        self.assertEqual(sleeps, [1.0])

    def test_only_private_files_and_folders(self):
        self.path.parent.chmod(0o755)
        try:
            with self.assertRaises(ValueError):
                self.start()
        finally:
            self.path.parent.chmod(0o700)
        self.start()
        self.path.chmod(0o640)
        with self.assertRaises(ValueError):
            self.call(BASE)
        self.path.chmod(0o600)
        link = self.path.with_name("other.db")
        link.symlink_to(self.path)
        with self.assertRaises(ValueError):
            device.device(link, "take", clock=lambda: BASE)

    def test_late_enrollment_never_creates_db(self):
        with self.assertRaises(ValueError):
            self.call(BASE, "start", self.init)
        self.assertFalse(self.path.exists())
