"""Crash boundaries, durable watch state and exact replay for multi-product prices."""

import os
import random
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
from threading import Barrier

from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_cli as cli
from tools import lantern_latch_pulse_files as files
from tools import lantern_latch_pulse_wire as wire

ROOT = Path(__file__).resolve().parents[1]
SERIES = "Demo"
SAMPLES = list(cli.samples())
CAPS = {"COFFEE": 100000, "BOOK": 100000}
RECHECK = {"COFFEE": {"origin": 3, "through": 5, "total": 99000}}


def sheet(n, amounts):
    day = date(2026, 1, 1) + timedelta(days=n)
    rows = ["id,price,shipping,availability,observed_at"]
    for sku, value in amounts.items():
        rows.append(f"{sku},50 KRW,KR:::{value - 50} KRW,in_stock,{day}T00:00Z")
    return ("\n".join(rows) + "\n").encode()


def encoded_changes(doc, dense):
    # Encode independently of wire.pack's compression choice.
    keys = ["BOOK", "COFFEE", "TEA"]
    steps = []
    for n, at, changes, stamp in doc["steps"]:
        body = [0] * len(keys) if dense else []
        for key, old, new in changes:
            if dense:
                body[keys.index(key)] = new - old
            else:
                body.append([keys.index(key), new - old])
        steps.append([n, at, int(dense), body, stamp])
    return doc | {"v": 2, "steps": steps}


class PulseDevice(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.agent = self.root / "private.db"
        self.shop = self.root / "seller.db"
        self.folder = self.root / "public"
        self.folder.mkdir()

    def prepare(self):
        docs = [p.publish(self.shop, SERIES, raw) for raw in SAMPLES]
        p.enroll(self.agent, SERIES, CAPS, docs[0], 1)
        return docs

    def test_interrupt_before_and_after_first_atomic_install(self):
        script = """
import os, sys
from pathlib import Path
from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_cli as cli

path, role, when = sys.argv[1:]
baseline = p.publish(Path(path + ".shop"), "Demo", next(cli.samples()))
install = p.install

def interrupted(src, dst):
    if when == "before":
        os._exit(71)
    install(src, dst)
    os._exit(72)

p.install = interrupted
if role == "publisher":
    p.publish(Path(path), "Demo", next(cli.samples()))
else:
    p.enroll(Path(path), "Demo", cli.DEMO_CAPS, baseline, 1)
"""
        initial = p.publish(self.shop, SERIES, SAMPLES[0])
        second = p.publish(self.shop, SERIES, SAMPLES[1])
        for role in ("publisher", "agent"):
            for when, code in [("before", 71), ("after", 72)]:
                with self.subTest(role=role, when=when):
                    path = self.root / f"{role} {when}.db"
                    child = subprocess.run(
                        [sys.executable, "-B", "-c", script, path, role, when],
                        cwd=ROOT,
                        check=False,
                        capture_output=True,
                        timeout=15,
                    )
                    self.assertEqual(child.returncode, code, child.stderr)
                    self.assertEqual(path.exists(), when == "after")
                    if role == "publisher":
                        self.assertEqual(p.publish(path, SERIES, SAMPLES[0]), initial)
                        self.assertEqual(p.fetch(path, 0), initial)
                    else:
                        if when == "before":
                            p.enroll(path, SERIES, CAPS, initial, 1)
                        self.assertEqual(
                            set(p.sync(path, second, 2)["pending"]), {"BOOK"}
                        )
                    self.assertEqual(path.stat().st_nlink, 1)
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_no_clobber_existing_names_or_follow_links(self):
        baseline = p.publish(self.shop, SERIES, SAMPLES[0])
        old = self.root / "old"
        old.write_bytes(b"existing content")
        hard, soft, dangling = [self.root / k for k in ["hard", "soft", "dangling"]]
        os.link(old, hard)
        soft.symlink_to(old)
        dangling.symlink_to(self.agent)
        for path in (hard, soft, dangling, old, self.shop):
            inode = path.lstat().st_ino
            with (
                self.subTest(path=path.name),
                self.assertRaises((FileExistsError, ValueError)),
            ):
                p.enroll(path, SERIES, CAPS, baseline, 1)
            self.assertEqual(path.lstat().st_ino, inode)
        self.assertEqual(old.read_bytes(), b"existing content")
        self.assertFalse(self.agent.exists())
        self.assertEqual(p.fetch(self.shop, 0), baseline)
        for path in (hard, soft):
            with self.assertRaises(ValueError):
                p.fetch(path, 0)

    def test_full_window_and_reenrollment_beyond_it(self):
        docs = [
            p.publish(self.shop, SERIES, sheet(n, {"a": 101 if n == 1 else 100}))
            for n in range(1, 34)
        ]
        caps = {"a": 100}
        p.enroll(self.agent, SERIES, caps, docs[0], 1)
        full = p.fetch(self.shop, 1)
        self.assertEqual(len(full["steps"]), 32)
        other = self.root / "delayed.db"
        p.enroll(other, SERIES, caps, docs[0], 1)
        self.assertEqual(
            p.sync(self.agent, full, 33)["pending"],
            {"a": {"origin": 2, "through": 33, "total": 100}},
        )
        extra = p.publish(self.shop, SERIES, sheet(34, {"a": 99}))
        with self.assertRaises(ValueError):
            p.fetch(self.shop, 1)
        self.assertEqual(len(p.fetch(self.shop, 2)["steps"]), 32)
        extended = full | {"steps": full["steps"] + extra["steps"]}
        with self.assertRaises(ValueError):
            p.sync(other, extended, 34)
        with self.assertRaises(ValueError):
            files.pull(other, self.folder, 34)
        latest = p.fetch(self.shop, 0)
        with self.assertRaises(FileExistsError):
            p.enroll(other, SERIES, caps, latest, 34)
        self.assertEqual(cli.cursor(other)["through"], 1)
        fresh = self.root / "fresh.db"
        self.assertFalse(p.enroll(fresh, SERIES, caps, latest, 34)["pending"])
        next_doc = p.publish(self.shop, SERIES, sheet(35, {"a": 100}))
        self.assertFalse(p.sync(fresh, next_doc, 35)["pending"])

    def test_seller_retry_identity_scope_and_watch_privacy(self):
        def brand(raw, value):
            header, *rows = raw.decode().splitlines()
            return "\n".join(
                [header + ",brand", *(row + "," + value for row in rows)]
            ).encode()

        initial = brand(SAMPLES[0], "PrivateBrand")
        first = p.publish(self.shop, SERIES, initial)
        self.assertEqual(first, p.publish(self.shop, SERIES, initial))
        for name, raw in [
            ("Other", initial),
            (SERIES, SAMPLES[1]),
            (SERIES, brand(SAMPLES[1], "Changed")),
            (SERIES, initial.replace(b"7000 KRW", b"7001 KRW")),
            (SERIES, brand(SAMPLES[1].replace(b"BOOK", b"book"), "PrivateBrand")),
            (SERIES, brand(SAMPLES[1].replace(b"TEA", b"NOTE"), "PrivateBrand")),
        ]:
            with self.assertRaises(ValueError):
                p.publish(self.shop, name, raw)
            self.assertEqual(p.fetch(self.shop, 0), first)
        for caps in ({"BOOK": True}, {"book": 99000}, {}, {"TEA": 0}, {"OTHER": 1}):
            with self.assertRaises(ValueError):
                p.enroll(self.agent, SERIES, caps, first, 1)
            self.assertFalse(self.agent.exists())
        p.enroll(self.agent, SERIES, {"BOOK": 100567}, first, 1)
        raw = brand(SAMPLES[1], "PrivateBrand")
        step = p.publish(self.shop, SERIES, raw)
        self.assertEqual(p.publish(self.shop, SERIES, raw), step)
        for doc in (
            first,
            step,
            p.fetch(self.shop, 0),
            p.fetch(self.shop, 1, compact=True),
        ):
            for token in (b"PrivateBrand", b"100567", b'"caps"', b'"pending"'):
                self.assertNotIn(token, p.encode(doc))
        with self.assertRaises(ValueError):
            p.publish(self.shop, SERIES, initial)
        with self.assertRaises(ValueError):
            p.fetch(self.agent, 0)
        with self.assertRaises(ValueError):
            p.sync(self.shop, step, 2)
        self.assertEqual(set(p.sync(self.agent, step, 2)["pending"]), {"BOOK"})

    def test_reject_entire_batch_on_late_row_errors_or_wrong_revision(self):
        self.prepare()
        batch = p.fetch(self.shop, 1)
        before = self.agent.read_bytes()
        good = batch["steps"][2]
        n, at, rows, stamp = good
        key, old, new = rows[0]
        for row in (
            [n + 1, at, rows, stamp],
            [n, batch["steps"][1][1], rows, stamp],
            [n, at, rows, "bad"],
            [n, at, [], stamp],
            [n, at, rows * 2, stamp],
            [n, at, [[key, old + 1, new]], stamp],
            [n, at, [[key, old, old]], stamp],
            [n, at, [[key, old, True]], stamp],
        ):
            bad = deepcopy(batch)
            bad["steps"][2] = row
            with self.subTest(row=row), self.assertRaises(ValueError):
                p.sync(self.agent, bad, 5)
            self.assertEqual(self.agent.read_bytes(), before)
        for wrong in (0, 4, 6, 5.0, True):
            with self.assertRaises(ValueError):
                p.sync(self.agent, batch, wrong)
        for bad in ({"series": "Other"}, {"base": []}, {"v": True}, {"extra": 1}):
            with self.assertRaises(ValueError):
                p.sync(self.agent, batch | bad, 5)
        self.assertEqual(self.agent.read_bytes(), before)
        self.assertEqual(p.sync(self.agent, batch, 5)["pending"], RECHECK)

    def test_concurrent_same_batch_preserves_pending_until_whole_batch_ack(self):
        self.prepare()
        batch = p.fetch(self.shop, 1, compact=True)
        ready = Barrier(12)

        def run(_):
            ready.wait(timeout=15)
            return p.sync(self.agent, batch, 5)

        with ThreadPoolExecutor(12) as pool:
            replies = list(pool.map(run, range(12)))
        self.assertCountEqual(
            [r["status"] for r in replies], ["updated"] + ["duplicate"] * 11
        )
        for reply in replies:
            self.assertEqual(reply["pending"], RECHECK)
            self.assertIs(reply["may_display"], False)
        with self.assertRaises(ValueError):
            p.ack(self.agent, 4)
        self.assertEqual(p.sync(self.agent, batch, 5)["pending"], RECHECK)
        self.assertFalse(p.ack(self.agent, 5)["pending"])
        self.assertFalse(p.sync(self.agent, batch, 5)["pending"])
        self.assertFalse(p.sync(self.agent, p.fetch(self.shop, 5), 5)["pending"])
        for response in (
            p.withdraw(self.agent),
            p.sync(self.agent, batch, 5),
            p.ack(self.agent, 5),
            files.pull(self.agent, self.folder, 5),
        ):
            self.assertEqual(
                response,
                {
                    "through": 5,
                    "status": "withdrawn",
                    "pending": {},
                    "may_display": False,
                },
            )
        with p.locked(self.agent, "agent") as state:
            self.assertEqual(state, {"closed": True, "head": [5]})

    def test_signed_representations_and_no_compression_penalty(self):
        docs = self.prepare()
        prior = docs[0]["prices"]
        batch = p.fetch(self.shop, 1)
        sparse = encoded_changes(batch, False)
        dense = encoded_changes(batch, True)
        self.assertEqual(sparse["steps"][0][3], [[0, -3000], [1, 1001]])
        self.assertEqual(dense["steps"][0][3], [-3000, 1001, 0])
        self.assertEqual(dense["steps"][-1][3], [0, 0, 0])
        self.assertEqual(sparse["steps"][-1][3], [])
        chosen = p.fetch(self.shop, 1, compact=True)
        self.assertEqual(chosen, min(batch, sparse, dense, key=wire.cost))
        for i, doc in enumerate([sparse, dense]):
            self.assertEqual(wire.expand(doc, prior), batch)
            device = self.root / f"device-{i}"
            p.enroll(device, SERIES, CAPS, docs[0], 1)
            self.assertEqual(p.sync(device, doc, 5)["pending"], RECHECK)
            self.assertEqual(p.sync(device, doc, 5)["status"], "duplicate")
        self.assertEqual(p.fetch(self.shop, 5, compact=True), p.fetch(self.shop, 5))
        self.assertEqual(p.fetch(self.shop, 0, compact=True), p.fetch(self.shop, 0))

    def test_reject_malformed_offsets_deltas_and_dense_lengths(self):
        self.prepare()
        valid = encoded_changes(p.fetch(self.shop, 1), True)
        before = self.agent.read_bytes()
        for kind, body in (
            (1, [0, 1000]),
            (1, [0, 1000, 0, 0]),
            (1, [False, 1000, 0]),
            (1, [0, 1000.0, 0]),
            (1, [0, -98000, 0]),
            (1, [0, 10**12, 0]),
            (0, [[True, 1000]]),
            (0, [[1, 1000.0]]),
            (0, [[1, 1000], [2, 0]]),
            (0, [[1, 500], [1, 500]]),
            (0, [[-1, 1000]]),
            (0, [[3, 1]]),
            (0, [[1, 1000, 0]]),
            (0, [[1, 1001]]),
            (0, []),
            (True, [0, 1000, 0]),
            (2, [0, 1000, 0]),
        ):
            doc = deepcopy(valid)
            doc["steps"][2][2:4] = [kind, body]
            with self.subTest(kind=kind, body=body), self.assertRaises(ValueError):
                p.sync(self.agent, doc, 5)
            self.assertEqual(self.agent.read_bytes(), before)
        self.assertEqual(p.sync(self.agent, valid, 5)["pending"], RECHECK)

    def test_public_files_missing_late_or_conflicting_never_partially_apply(self):
        docs = self.prepare()
        for i in (0, 1, 2, 4):
            self.assertEqual(
                files.save(self.folder, docs[i]), files.save(self.folder, docs[i])
            )
        before = self.agent.read_bytes()
        with self.assertRaises((ValueError, FileNotFoundError)):
            files.pull(self.agent, self.folder, 5)
        self.assertEqual(self.agent.read_bytes(), before)
        target = files.public_file(self.folder, SERIES, 4)
        wrong = p.encode(docs[4])
        target.write_bytes(wrong)
        with self.assertRaises(ValueError):
            files.save(self.folder, docs[3])
        self.assertEqual(target.read_bytes(), wrong)
        with self.assertRaises(ValueError):
            files.pull(self.agent, self.folder, 5)
        self.assertEqual(self.agent.read_bytes(), before)
        target.unlink()
        files.save(self.folder, docs[3])
        reply = files.pull(self.agent, self.folder, 5)
        self.assertEqual(reply["pending"], RECHECK)
        self.assertEqual(reply["status"], "updated")
        again = files.pull(self.agent, self.folder, 5)
        self.assertEqual(again, reply | {"status": "unchanged"})
        p.ack(self.agent, 5)
        self.assertFalse(files.pull(self.agent, self.folder, 5)["pending"])

    def test_random_contiguous_history_oracle(self):
        rng = random.Random(51333017)
        keys = [f"SKU-{i}" for i in range(12)]
        caps = {k: rng.randrange(99, 102) for k in keys[::2]}
        prices = {k: rng.randrange(96, 104) for k in keys}
        first = p.publish(self.shop, SERIES, sheet(1, prices))
        p.enroll(self.agent, SERIES, caps, first, 1)
        through = 1
        active = {}
        # Compute independent transitions daily. Only the actual device skips visits.
        for n in range(2, 105):
            rng.shuffle(keys)
            latest = {
                k: (rng.randrange(96, 104) if rng.random() < 0.4 else prices[k])
                for k in keys
            }
            for k, cap in caps.items():
                if latest[k] > cap:
                    active.pop(k, None)
                elif prices[k] > cap:
                    active[k] = n
            p.publish(self.shop, SERIES, sheet(n, latest))
            prices = latest
            if n < 104 and n - through < 32 and rng.random() < 0.76:
                continue
            batch = p.fetch(self.shop, through, compact=n % 2 == 0)
            want = {
                k: {"origin": start, "through": n, "total": prices[k]}
                for k, start in active.items()
            }
            self.assertEqual(p.sync(self.agent, batch, n)["pending"], want)
            self.assertEqual(p.sync(self.agent, batch, n)["pending"], want)
            if rng.random() < 0.5:
                p.ack(self.agent, n)
                active.clear()
            through = n
